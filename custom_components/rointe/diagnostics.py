"""Diagnostics for Rointe Heaters."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry

from .const import API_TYPE_NEXA, API_TYPE_ROINTE, DOMAIN
from .coordinator import RointeDataUpdateCoordinator
from .rointesdk.device import RointeDevice

_DEVICE_FIELDS = (
    "block_local",
    "block_remote",
    "boost_active",
    "comfort",
    "dont_disturb_mode",
    "eco",
    "has_floor_probe",
    "ice",
    "ice_mode",
    "is_alive",
    "last_sync_datetime_device",
    "mode",
    "nominal_effective_power",
    "nominal_power",
    "pilot_mode",
    "pir_mode",
    "power",
    "schedule_day",
    "schedule_hour",
    "silence_mode",
    "status",
    "status_warming",
    "temp",
    "temp_calc",
    "temp_probe",
    "temp_surface",
    "timer_mode",
    "um_max_temp",
    "um_min_temp",
    "use_floor_probe",
    "user_mode",
    "windows_open_mode",
    "windows_open_status",
)


def _device_diagnostics(device: RointeDevice) -> dict[str, Any]:
    """Compare the API fields with the values used by entities."""
    return {
        "type": device.type,
        "product_version": device.product_version,
        "firmware_version": device.firmware_version,
        "available": device.hass_available,
        # Missing fields stay absent so they can be distinguished from false/zero.
        "api_fields": {
            field: value
            for field in _DEVICE_FIELDS
            if field in device.raw_data
            and isinstance(
                value := device.raw_data[field], (bool, int, float, str, type(None))
            )
        },
        "decoded": {
            "power": device.power,
            "mode": device.mode,
            "heating_demand": device.heating_demand,
            "active_schedule_slot": device.get_current_schedule_mode().value,
            "effective_target_temperature": device.get_effective_target_temperature(),
            "pir_mode": device.pir_mode,
            "pilot_mode": device.pilot_mode,
        },
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for the installation."""
    coordinator: RointeDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    return {
        "api": API_TYPE_NEXA if coordinator.rointe_api.use_nexa_ws else API_TYPE_ROINTE,
        # The manager retains the latest readings for existing and unavailable devices.
        "devices": [
            _device_diagnostics(device)
            for device in coordinator.device_manager.rointe_devices.values()
        ],
    }


async def async_get_device_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry, device: DeviceEntry
) -> dict[str, Any]:
    """Return diagnostics for one radiator."""
    coordinator: RointeDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    api = API_TYPE_NEXA if coordinator.rointe_api.use_nexa_ws else API_TYPE_ROINTE
    for domain, device_id in device.identifiers:
        if domain == DOMAIN and (
            radiator := coordinator.device_manager.rointe_devices.get(device_id)
        ) is not None:
            return {"api": api, "device": _device_diagnostics(radiator)}
    return {"api": api, "device": None}
