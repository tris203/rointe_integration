"""Rointe app data model."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import copy
from datetime import datetime
from functools import partial
import time
from typing import Any

from .rointesdk.device import RointeDevice, ScheduleMode
from .rointesdk.dto import EnergyConsumptionData
from .rointesdk.model import RointeProduct
from .rointesdk.rointe_api import ApiResponse, RointeAPI
from .rointesdk.utils import get_product_by_type_version

from homeassistant.components.climate import PRESET_COMFORT, PRESET_ECO, HVACMode
from homeassistant.core import HomeAssistant

from .const import (
    LOGGER,
    PRESET_ROINTE_ICE,
    RADIATOR_DEFAULT_TEMPERATURE,
    ROINTE_SUPPORTED_DEVICES,
    RointeCommand,
    RointeOperationMode,
    RointePreset,
)


def determine_latest_firmware(
    device_data: dict[str, Any], fw_map: dict[RointeProduct, dict[str, str]]
) -> str | None:
    """Determine the latest FW available for a device."""

    if not device_data or "data" not in device_data:
        return None

    product_type = device_data["data"].get("type", None)
    version = device_data["data"].get("product_version", None)
    current_firmware = device_data["firmware"].get("firmware_version_device", None)

    if not any((product_type, version, current_firmware)):
        LOGGER.warning(
            "Unable to determine latest FW for [%s][%s] at v[%s]",
            product_type,
            version,
            current_firmware,
        )
        return None

    if (product := get_product_by_type_version(product_type, version)) is None:
        LOGGER.warning(
            "Product not found: [%s][%s] at v[%s]",
            product_type,
            version,
            current_firmware,
        )
        return None

    if product in fw_map and current_firmware in fw_map[product]:
        return fw_map[product][current_firmware]

    # If no update path available return the current firmware string.
    return current_firmware


def _apply_firebase_change(tree: Any, rel_path: str, value: Any, is_merge: bool) -> Any:
    """Apply a Firebase set ("d") or merge ("m") at rel_path within tree."""
    if is_merge and isinstance(value, dict):
        for key, child in value.items():
            tree = _apply_firebase_change(
                tree, f"{rel_path}/{key}".strip("/"), child, False
            )
        return tree
    if not rel_path:
        return value
    if not isinstance(tree, dict):
        tree = {}
    node = tree
    *parents, leaf = rel_path.split("/")
    for part in parents:
        if not isinstance(node.get(part), dict):
            node[part] = {}
        node = node[part]
    if value is None:
        node.pop(leaf, None)
    else:
        node[leaf] = value
    return tree


class RointeDeviceManager:
    """Device Manager."""

    def __init__(
        self,
        username: str,
        password: str,
        installation_id: str,
        hass: HomeAssistant,
        rointe_api: RointeAPI,
    ) -> None:
        """Initialize the device manager."""
        self.username = username
        self.password = password
        self.installation_id = installation_id
        self.rointe_api = rointe_api

        self.hass = hass
        self.auth_token = None
        self.auth_token_expire_date: datetime | None = None

        self.rointe_devices: dict[str, RointeDevice] = {}
        self._failing_devices: set[str] = set()
        self._subscribed: set[str] = set()
        self._on_push: Callable[[], None] | None = None
        # device_id -> {"count": pushes applied, "last": ISO time}; diagnostics.
        self.push_stats: dict[str, dict[str, Any]] = {}

    async def async_subscribe(self, on_push: Callable[[], None]) -> None:
        """Subscribe to pushed changes for devices not yet subscribed.

        on_push runs on the event loop after a device has been updated.
        """
        if not self.rointe_api.use_nexa_ws:
            return
        self._on_push = on_push
        for device_id, device in list(self.rointe_devices.items()):
            if device_id in self._subscribed:
                continue
            callback = partial(self._handle_push_threadsafe, device_id)
            if await self.hass.async_add_executor_job(
                self.rointe_api.subscribe_device, device, callback
            ):
                self._subscribed.add(device_id)
                LOGGER.debug("Subscribed to pushed updates for %s", device.name)

    def _handle_push_threadsafe(
        self, device_id: str, _path: str, rel_path: str, data: Any, is_merge: bool
    ) -> None:
        """Hand a push from the socket thread to the event loop."""
        self.hass.loop.call_soon_threadsafe(
            self._apply_push, device_id, rel_path, data, is_merge
        )

    def _apply_push(
        self, device_id: str, rel_path: str, data: Any, is_merge: bool
    ) -> None:
        """Apply a pushed change to the device's last payload and notify entities."""
        device = self.rointe_devices.get(device_id)
        if device is None:
            return
        raw = _apply_firebase_change(
            copy.deepcopy(device.raw_data), rel_path, data, is_merge
        )
        if not isinstance(raw, dict) or "type" not in raw:
            return
        device.update_data(
            {
                "data": raw,
                "serialnumber": device.serialnumber,
                "firmware": {
                    "firmware_version_device": device.firmware_version,
                    "hardware_version": device.hardware_version,
                },
            },
            device.energy_data,
            device.latest_firmware_version,
        )
        stats = self.push_stats.setdefault(device_id, {"count": 0})
        stats["count"] += 1
        stats["last"] = datetime.now().isoformat()
        if self._on_push is not None:
            self._on_push()

    def _fail_all_devices(self):
        """Set all devices as unavailable."""

        if self.rointe_devices:
            for device in self.rointe_devices.values():
                device.hass_available = False

    async def update(self) -> dict[str, list[RointeDevice]]:
        """Retrieve the devices from the user's installation.

        Returns a list of newly discovered devices.
        """

        LOGGER.debug("Device manager updating")

        installation_devices_response: ApiResponse = (
            await self.hass.async_add_executor_job(
                self.rointe_api.get_installation_devices, self.installation_id
            )
        )

        if not installation_devices_response.success:
            LOGGER.error(
                "Unable to get zone devices. Error: %s",
                installation_devices_response.error_message,
            )
            self._fail_all_devices()
            return {}

        user_device_ids: list[str] = installation_devices_response.data
        discovered_devices: dict[str, list[RointeDevice]] = {}

        # device_id -> (base data future, energy data future)
        device_data_futures: dict[
            str, tuple[asyncio.Future, asyncio.Future | None]
        ] = {}
        pending_futures: list[asyncio.Future] = []

        # Firmware data.
        firmware_map_future: asyncio.Future = self.hass.async_add_executor_job(
            self.rointe_api.get_latest_firmware
        )

        pending_futures.append(firmware_map_future)

        # Nexa reports energy for the whole installation. It is split between
        # devices once their product types are known.
        use_nexa = self.rointe_api.use_nexa_ws
        nexa_energy_future: asyncio.Future | None = None
        if use_nexa:
            nexa_energy_future = self.hass.async_add_executor_job(
                self.rointe_api.get_nexa_energy_stats, self.installation_id
            )
            pending_futures.append(nexa_energy_future)

        # Dispatch API calls for all devices, in all zones. Each device requires a call
        # to retrieve its base data and, on Rointe Connect, another for energy data.
        for device_id in user_device_ids:
            LOGGER.debug("Found device ID: %s", device_id)
            futures = (
                self.hass.async_add_executor_job(self.rointe_api.get_device, device_id),
                None
                if use_nexa
                else self.hass.async_add_executor_job(
                    self.rointe_api.get_latest_energy_stats, device_id
                ),
            )

            pending_futures.extend(future for future in futures if future)
            device_data_futures[device_id] = futures

        # Gather all futures.
        await asyncio.gather(*pending_futures)

        # Firmware data result.
        firmware_map_response: ApiResponse = firmware_map_future.result()

        if firmware_map_response.success:
            # May be empty for Nexa users (no firmware endpoint)
            firmware_map: dict[RointeProduct, dict[str, str]] | None = (
                firmware_map_response.data or None
            )
        else:
            LOGGER.warning(
                "Unable to fetch firmware map: %s",
                firmware_map_response.error_message,
            )
            firmware_map = None

        # Process all completed device data futures.
        for device_id, device_futures in device_data_futures.items():
            base_data_response: ApiResponse = device_futures[0].result()
            energy_data_response: ApiResponse | None = (
                device_futures[1].result() if device_futures[1] else None
            )

            new_device = await self._process_api_data(
                base_data_response, device_id, energy_data_response, firmware_map
            )

            if new_device:
                self.rointe_devices[device_id] = new_device
                discovered_devices[new_device.id] = new_device

        if nexa_energy_future:
            self._apply_nexa_energy(nexa_energy_future.result())

        return discovered_devices

    def _apply_nexa_energy(self, stats_response: ApiResponse) -> None:
        """Give each device its share of the installation's month-to-date energy."""

        kwh: dict[str, float] = {}
        if stats_response.success:
            kwh = self.rointe_api.nexa_device_energy(
                {
                    device_id: device.raw_data.get("product_type")
                    for device_id, device in self.rointe_devices.items()
                }
            )
        now = datetime.now()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        for device_id, device in self.rointe_devices.items():
            value = kwh.get(device_id)
            device.energy_data = (
                EnergyConsumptionData(
                    created=now,
                    start=month_start,
                    end=now,
                    kwh=value,
                    effective_power=0,
                )
                if value is not None
                else None
            )

    async def _process_api_data(
        self,
        base_data_response: ApiResponse,
        device_id: str,
        energy_data_response: ApiResponse | None,
        firmware_map: dict[RointeProduct, dict[str, str]] | None,
    ) -> RointeDevice | None:
        """Process the data related to a single device."""

        LOGGER.debug("Processing data for device ID: %s", device_id)

        if base_data_response.success:
            base_data = base_data_response.data
            self._failing_devices.discard(device_id)
        else:
            # Log once per outage; a device the account cannot read would
            # otherwise warn on every refresh.
            log = LOGGER.debug if device_id in self._failing_devices else LOGGER.warning
            self._failing_devices.add(device_id)
            room = self.rointe_api.nexa_room(device_id) or {}
            device_name = next(
                (
                    dev.get("name")
                    for dev in room.get("devices") or []
                    if dev.get("id") == device_id
                ),
                device_id,
            )
            log(
                "Cannot read %s (room %s): %s. Remove it in the Rointe app if it "
                "is no longer installed",
                device_name,
                room.get("name", "unknown"),
                base_data_response.error_message,
            )

            # Mark the device as unavailable on our existing devices cache.
            if device_id in self.rointe_devices:
                self.rointe_devices[device_id].hass_available = False

            return None

        if energy_data_response and energy_data_response.success:
            energy_data = energy_data_response.data
        else:
            energy_data = None

        if firmware_map:
            latest_fw = determine_latest_firmware(base_data_response.data, firmware_map)
        else:
            latest_fw = None

        return self._add_or_update_device(base_data, energy_data, device_id, latest_fw)

    def _add_or_update_device(
        self,
        device_data,
        energy_stats: EnergyConsumptionData,
        device_id: str,
        latest_fw: str | None,
    ) -> RointeDevice:
        """Process a device from the API and add or update it.

        Return the device if it's new or None if it's an existing one.
        """

        device_data_data = device_data.get("data", None)

        if not device_data_data:
            LOGGER.error("Device ID %s has no valid data. Ignoring", device_id)
            return None

        # Existing device, update it.
        if device_id in self.rointe_devices:
            target_device = self.rointe_devices[device_id]

            if not target_device.hass_available:
                LOGGER.debug("Restoring device %s", target_device.name)
                target_device.hass_available = True

            target_device.update_data(device_data, energy_stats, latest_fw)

            LOGGER.debug(
                "Updating existing device [%s]",
                device_data_data.get("name", "N/A"),
            )

            return None

        # New device.
        device_type = device_data["data"]["type"]

        if device_type not in ROINTE_SUPPORTED_DEVICES:
            LOGGER.warning("Ignoring Rointe device of type %s", device_type)
            return None

        firmware_data = device_data.get("firmware", None)
        LOGGER.debug(
            "Found new device %s [%s] - %s. FW: %s",
            device_data_data.get("name", "N/A"),
            device_data_data.get("type", "N/A"),
            device_data_data.get("product_version", "N/A"),
            firmware_data.get("firmware_version_device", "N/A")
            if firmware_data
            else "N/A",
        )

        return RointeDevice(
            device_info=device_data,
            device_id=device_id,
            energy_data=energy_stats,
            latest_fw=latest_fw,
        )

    async def send_command(
        self, device: RointeDevice, command: RointeCommand, arg
    ) -> bool:
        """Send command to the device."""

        LOGGER.debug(
            "Sending command [%s] to device ID [%s]. Args: %s",
            command,
            device.name,
            arg,
        )

        if command == RointeCommand.SET_TEMP:
            return await self._set_device_temp(device, arg)

        if command == RointeCommand.SET_PRESET:
            return await self._set_device_preset(device, arg)

        if command == RointeCommand.SET_HVAC_MODE:
            return await self._set_device_mode(device, arg)

        LOGGER.warning("Ignoring unsupported command: %s", command)
        return False

    async def async_start_boost(
        self, device: RointeDevice, minutes: int, temperature: float | None = None
    ) -> bool:
        """Run the device at max power for some minutes."""
        result: ApiResponse = await self.hass.async_add_executor_job(
            self.rointe_api.start_boost, device, minutes, temperature
        )
        if not result.success:
            LOGGER.debug("start_boost failed: %s", result.error_message)
            return False
        device.timer_mode = True
        device.timer_time = int(time.time()) + minutes * 60
        return True

    async def async_cancel_boost(self, device: RointeDevice) -> bool:
        """Stop a running boost."""
        result: ApiResponse = await self.hass.async_add_executor_job(
            self.rointe_api.cancel_boost, device
        )
        if not result.success:
            LOGGER.debug("cancel_boost failed: %s", result.error_message)
            return False
        device.timer_mode = False
        return True

    async def _set_device_temp(self, device: RointeDevice, new_temp: float) -> bool:
        """Set device temperature."""

        result: ApiResponse = await self.hass.async_add_executor_job(
            self.rointe_api.set_device_temp, device, new_temp
        )

        if not result.success:
            LOGGER.debug("_set_device_temp failed: %s", result.error_message)

            # Set the device as unavailable.
            device.hass_available = False

            return False

        # Update the device internal status
        device.temp = new_temp
        device.mode = RointeOperationMode.MANUAL.value
        device.power = True

        if new_temp == device.comfort_temp:
            device.preset = RointePreset.COMFORT
        elif new_temp == device.eco_temp:
            device.preset = RointePreset.ECO
        elif new_temp == device.ice_temp:
            device.preset = RointePreset.ICE
        else:
            device.preset = RointePreset.NONE

        return True

    async def _set_device_mode(self, device: RointeDevice, hvac_mode) -> bool:
        """Set the device hvac mode."""
        # Convert HVACMode enum to string if needed
        hvac_mode_str = hvac_mode.value if hasattr(hvac_mode, 'value') else str(hvac_mode)

        result = await self.hass.async_add_executor_job(
            self.rointe_api.set_device_mode, device, hvac_mode_str
        )

        if not result.success:
            LOGGER.debug("_set_device_mode failed: %s", result.error_message)
            # Set the device as unavailable.
            device.hass_available = False
            return False

        # Update the device's internal status
        if hvac_mode == HVACMode.OFF:
            if device.mode == RointeOperationMode.MANUAL:
                device.temp = RADIATOR_DEFAULT_TEMPERATURE

            device.power = False
            device.preset = HVACMode.OFF

        elif hvac_mode == HVACMode.HEAT:
            device.temp = device.comfort_temp
            device.power = True
            device.mode = RointeOperationMode.MANUAL.value
            device.preset = RointePreset.NONE

        elif hvac_mode == RointeOperationMode.MANUAL:
            current_mode: ScheduleMode = device.get_current_schedule_mode()

            # Set the appropriate temperature and preset according to the schedule.
            if current_mode == ScheduleMode.COMFORT:
                device.temp = device.comfort_temp
                device.preset = RointePreset.COMFORT
            elif current_mode == ScheduleMode.ECO:
                device.temp = device.eco_temp
                device.preset = RointePreset.ECO
            elif device.ice_mode:
                device.temp = device.ice_temp
                device.preset = RointePreset.ICE
            else:
                device.temp = RADIATOR_DEFAULT_TEMPERATURE

            device.power = True
            device.mode = RointeOperationMode.MANUAL.value

        return True

    async def _set_device_preset(self, device: RointeDevice, preset: str) -> bool:
        """Set device preset mode."""

        result = await self.hass.async_add_executor_job(
            self.rointe_api.set_device_preset, device, preset
        )

        if not result.success:
            LOGGER.debug("_set_device_preset failed: %s", result.error_message)

            # Set the device as unavailable.
            device.hass_available = False
            return False

        # Update the device internal status
        if preset == PRESET_COMFORT:
            device.power = True
            device.temp = device.comfort_temp
            device.mode = RointeOperationMode.MANUAL.value
            device.preset = RointePreset.COMFORT
        elif preset == PRESET_ECO:
            device.power = True
            device.temp = device.eco_temp
            device.mode = RointeOperationMode.MANUAL.value
            device.preset = RointePreset.ECO
        elif preset == PRESET_ROINTE_ICE:
            device.power = True
            device.temp = device.ice_temp
            device.mode = RointeOperationMode.MANUAL.value
            device.preset = RointePreset.ICE

        return True
