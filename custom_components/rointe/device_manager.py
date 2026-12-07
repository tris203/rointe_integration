"""Rointe app data model."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import copy
from datetime import datetime
from functools import partial
import time
from typing import Any

from .rointesdk.device import RointeDevice
from .rointesdk.dto import EnergyConsumptionData, StoredFields
from .rointesdk.model import PRODUCTS, DeviceProfile, Level, product_profile
from .rointesdk.rointe_api import ApiResponse, RointeAPI

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import LOGGER, ROINTE_SUPPORTED_DEVICES


def determine_latest_firmware(
    device_data: dict[str, Any], fw_map: dict[DeviceProfile, dict[str, str] | None]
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

    if (product := product_profile(product_type, version)) not in PRODUCTS:
        LOGGER.warning(
            "Product not found: [%s][%s] at v[%s]",
            product_type,
            version,
            current_firmware,
        )
        return None

    if current_firmware in (upgrades := fw_map.get(product) or {}):
        return upgrades[current_firmware]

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
        # Runs on the event loop after a pushed or written change.
        self.on_change: Callable[[], None] | None = None
        # Reads every device again, when a write and a push conflict.
        self.request_refresh: Callable[[], Awaitable[None]] | None = None
        # device_id -> top-level field ("*" for the whole payload) -> when
        # its latest push arrived, as time.monotonic().
        self._pushed_at: dict[str, dict[str, float]] = {}
        # Writes to one device run one at a time, so results apply in order.
        self._write_locks: dict[str, asyncio.Lock] = {}
        # device_id -> when a push or write last changed it, as time.monotonic().
        # A refresh that read the device before then keeps the newer state.
        self._changed_at: dict[str, float] = {}
        # device_id -> {"count": pushes applied, "last": ISO time}; diagnostics.
        self.push_stats: dict[str, dict[str, Any]] = {}

    async def async_subscribe(self) -> None:
        """Subscribe to pushed changes for devices not yet subscribed."""
        if not self.rointe_api.use_nexa_ws:
            return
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
            self._apply_push, device_id, rel_path, data, is_merge, time.monotonic()
        )

    def _apply_push(
        self,
        device_id: str,
        rel_path: str,
        data: Any,
        is_merge: bool,
        arrived: float,
    ) -> None:
        """Apply a pushed change to the device's last payload."""
        device = self.rointe_devices.get(device_id)
        if device is None or not self._apply_change(device, rel_path, data, is_merge):
            return
        pushed = self._pushed_at.setdefault(device_id, {})
        if rel_path:
            fields = {rel_path.split("/")[0]}
        elif is_merge and isinstance(data, dict):
            fields = {key.strip("/").split("/")[0] for key in data}
        else:
            # The whole payload was replaced.
            fields = {"*"}
        pushed.update(dict.fromkeys(fields, arrived))
        stats = self.push_stats.setdefault(device_id, {"count": 0})
        stats["count"] += 1
        stats["last"] = datetime.now().isoformat()

    def _apply_change(
        self, device: RointeDevice, rel_path: str, data: Any, is_merge: bool
    ) -> bool:
        """Apply a change to the device's last payload and notify entities."""
        raw = _apply_firebase_change(
            copy.deepcopy(device.raw_data), rel_path, data, is_merge
        )
        if not isinstance(raw, dict) or "type" not in raw:
            return False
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
        self._changed_at[device.id] = time.monotonic()
        if self.on_change is not None:
            self.on_change()
        return True

    def _fail_all_devices(self):
        """Set all devices as unavailable."""

        if self.rointe_devices:
            for device in self.rointe_devices.values():
                device.hass_available = False

    async def update(self) -> dict[str, RointeDevice] | None:
        """Refresh the devices of the user's installation.

        Returns every readable device, or None if the installation could not
        be read.
        """

        LOGGER.debug("Device manager updating")
        read_started = time.monotonic()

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
            return None

        user_device_ids: list[str] = installation_devices_response.data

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
            firmware_map: dict[DeviceProfile, dict[str, str] | None] | None = (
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
                base_data_response,
                device_id,
                energy_data_response,
                firmware_map,
                read_started,
            )

            if new_device:
                self.rointe_devices[device_id] = new_device

        if nexa_energy_future:
            self._apply_nexa_energy(nexa_energy_future.result())

        return dict(self.rointe_devices)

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
        firmware_map: dict[DeviceProfile, dict[str, str] | None] | None,
        read_started: float,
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

        return self._add_or_update_device(
            base_data, energy_data, device_id, latest_fw, read_started
        )

    def _add_or_update_device(
        self,
        device_data,
        energy_stats: EnergyConsumptionData,
        device_id: str,
        latest_fw: str | None,
        read_started: float,
    ) -> RointeDevice:
        """Process a device from the API and add or update it.

        An existing device changed by a push or write after the read began
        keeps that newer state. Return the device if it's new or None if it's
        an existing one.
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

            if self._changed_at.get(device_id, float("-inf")) > read_started:
                target_device.energy_data = energy_stats
                target_device.latest_firmware_version = latest_fw
            else:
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

    async def async_set_temperature(
        self, device: RointeDevice, temperature: float
    ) -> None:
        """Hold a temperature in manual mode, to the nearest half degree."""
        await self._async_write(
            device,
            "set the temperature",
            self.rointe_api.set_device_temp,
            round(temperature * 2) / 2,
            end_boost=True,
        )

    async def async_set_hvac_mode(self, device: RointeDevice, mode: str) -> None:
        """Turn the device off, or run it manually (heat) or on its schedule (auto)."""
        await self._async_write(
            device,
            f"set the mode to {mode}",
            self.rointe_api.set_device_mode,
            mode,
            end_boost=True,
        )

    async def async_set_level(self, device: RointeDevice, level: Level) -> None:
        """Hold a level's temperature in manual mode."""
        await self._async_write(
            device,
            f"set the level to {level.value}",
            self.rointe_api.set_device_preset,
            level.value,
            end_boost=True,
        )

    async def async_start_boost(
        self, device: RointeDevice, minutes: int, temperature: float | None = None
    ) -> None:
        """Run the device at max power for some minutes."""
        await self._async_write(
            device, "start boost", self.rointe_api.start_boost, minutes, temperature
        )

    async def async_cancel_boost(self, device: RointeDevice) -> None:
        """Stop a running boost."""
        await self._async_write(device, "stop boost", self.rointe_api.cancel_boost)

    async def async_write_settings(
        self, device: RointeDevice, fields: dict[str, Any]
    ) -> None:
        """Write device settings, keeping the type each field is stored as."""
        await self._async_write(
            device,
            f"set {', '.join(fields)}",
            self.rointe_api.write_settings,
            {field: _as_stored(device, field, value) for field, value in fields.items()},
        )

    async def _async_write(
        self,
        device: RointeDevice,
        action: str,
        write: Callable[..., ApiResponse],
        *args: Any,
        end_boost: bool = False,
    ) -> None:
        """Run a write and apply the fields it stored to the device.

        With end_boost, a running boost is stopped first, as any other
        setting does in the Rointe app. A field pushed after the cloud
        confirmed it keeps the pushed value, which is newer, and the devices
        are read again because the push may have changed only part of it.
        Raises HomeAssistantError if a write fails, after reading the devices
        again, since the cloud may have stored part of the change.
        """
        lock = self._write_locks.setdefault(device.id, asyncio.Lock())
        failure: HomeAssistantError | None = None
        conflicted = False
        async with lock:
            try:
                if end_boost and device.timer_mode:
                    conflicted = await self._async_write_locked(
                        device, "stop boost", self.rointe_api.cancel_boost
                    )
                conflicted |= await self._async_write_locked(
                    device, action, write, *args
                )
            except HomeAssistantError as err:
                failure = err
        if (failure or conflicted) and self.request_refresh is not None:
            await self.request_refresh()
        if failure is not None:
            raise failure

    async def _async_write_locked(
        self,
        device: RointeDevice,
        action: str,
        write: Callable[..., ApiResponse],
        *args: Any,
    ) -> bool:
        """Run one write while holding the device's lock.

        Returns True if a later push changed a written field.
        """
        result: ApiResponse = await self.hass.async_add_executor_job(
            write, device, *args
        )
        if not result.success:
            raise HomeAssistantError(
                f"Failed to {action} on {device.name}: "
                f"{result.error_message or 'no response'}"
            )
        return self._apply_stored(device, result.data)

    def _apply_stored(self, device: RointeDevice, stored: StoredFields) -> bool:
        """Apply written fields that no later push has changed.

        Returns True if a later push changed a written field.
        """
        pushed = self._pushed_at.get(device.id, {})
        never = float("-inf")
        newer = {
            field: value
            for field, value in stored.values.items()
            if max(pushed.get(field, never), pushed.get("*", never))
            <= stored.confirmed_at[field]
        }
        if newer:
            self._apply_change(device, "", newer, is_merge=True)
        return len(newer) < len(stored.values)


def _as_stored(device: RointeDevice, field: str, value: Any) -> Any:
    """Return a value in the type the device stores the field as.

    Some firmware stores flags and whole-degree limits as integers.
    """
    current = device.raw_data.get(field)
    if (
        isinstance(current, int)
        and not isinstance(current, bool)
        and value == int(value)
    ):
        return int(value)
    return value
