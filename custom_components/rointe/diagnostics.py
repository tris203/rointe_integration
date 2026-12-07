"""Diagnostics for Rointe Heaters."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry

from .const import (
    API_TYPE_NEXA,
    API_TYPE_ROINTE,
    CONF_INSTALLATION,
    CONF_PASSWORD,
    CONF_USERNAME,
    DOMAIN,
)
from .coordinator import RointeDataUpdateCoordinator
from .rointesdk.device import RointeDevice

TO_REDACT = {
    CONF_INSTALLATION,
    "address",
    "city",
    "lat",
    "latitude",
    "lng",
    "location",
    "longitude",
    "owner",
    "phone",
    "postcode",
    "users",
    "zip",
    CONF_PASSWORD,
    CONF_USERNAME,
    "email",
    "installation",
    "debug_server_path",
    "ip",
    "mac",
    "serialNumber",
    "serialnumber",
    "ssid",
    "token",
    "um_password",
    "user",
    "userid",
    "wifissid",
}


def _device_diagnostics(device: RointeDevice) -> dict[str, Any]:
    """Return the raw API payload alongside the values entities derive from it."""
    energy = device.energy_data
    return {
        "type": device.type,
        "product_version": device.product_version,
        "firmware_version": device.firmware_version,
        "available": device.hass_available,
        "raw_data": async_redact_data(device.raw_data, TO_REDACT),
        "energy": {
            "kwh": energy.kwh,
            "effective_power": energy.effective_power,
            "start": energy.start.isoformat(),
            "end": energy.end.isoformat(),
        }
        if energy
        else None,
        "profile": asdict(device.profile),
        "decoded": {
            "power": device.power,
            "mode": device.mode,
            "status": device.status,
            "status_warming": device.status_warming,
            "heating": device.heating,
            "level": device.level.value if device.level else None,
            "active_schedule_slot": device.get_current_schedule_mode().value,
            "target_temperature": device.target_temperature,
            "room_temperature": device.room_temperature,
        },
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for the installation."""
    coordinator: RointeDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    return {
        "entry": async_redact_data(
            {"data": dict(entry.data), "options": dict(entry.options)}, TO_REDACT
        ),
        "api": API_TYPE_NEXA if coordinator.rointe_api.use_nexa_ws else API_TYPE_ROINTE,
        "installation": async_redact_data(
            coordinator.rointe_api.nexa_installation or {}, TO_REDACT
        ),
        "subscribed": sorted(coordinator.device_manager._subscribed),
        "push_stats": coordinator.device_manager.push_stats,
        # Per-device energy is estimated from this installation snapshot.
        "energy_statistics": async_redact_data(
            coordinator.rointe_api._nexa_installation_energy or {}, TO_REDACT
        ),
        # The manager retains the latest readings for existing and unavailable devices.
        "devices": {
            device_id: _device_diagnostics(device)
            for device_id, device in coordinator.device_manager.rointe_devices.items()
        },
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
