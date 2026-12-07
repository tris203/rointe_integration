"""Helpers shared by the tests."""

from __future__ import annotations

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from custom_components.rointe.const import DOMAIN

from .conftest import device_id

RADIATOR_V2 = "SERIAL-RADIATOR-V2"
RADIATOR_V3 = "SERIAL-RADIATOR-V3"
TOWEL_V2 = "SERIAL-TOWEL-V2"
THERM_FLOOR = "SERIAL-THERM-FLOOR"
THERM_AIR = "SERIAL-THERM-AIR"
ALL_DEVICES = (RADIATOR_V2, RADIATOR_V3, TOWEL_V2, THERM_FLOOR, THERM_AIR)


def entity_id(hass: HomeAssistant, platform: str, serial: str, key: str | None) -> str | None:
    """Return the entity id of a device's entity, or None if it does not exist."""
    unique_id = device_id(serial) if key is None else f"{device_id(serial)}_{key}"
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)


def state(hass: HomeAssistant, platform: str, serial: str, key: str | None = None) -> State:
    """Return the state of a device's entity."""
    found = entity_id(hass, platform, serial, key)
    assert found, f"no {platform} {key} for {serial}"
    current = hass.states.get(found)
    assert current is not None, f"{found} has no state"
    return current


def entity_keys(hass: HomeAssistant, entry_id: str, serial: str) -> set[tuple[str, str]]:
    """Return (platform, key) for every entity a device has."""
    prefix = device_id(serial)
    keys = set()
    for entry in er.async_entries_for_config_entry(er.async_get(hass), entry_id):
        if entry.unique_id == prefix:
            keys.add((entry.domain, ""))
        elif entry.unique_id.startswith(f"{prefix}_"):
            keys.add((entry.domain, entry.unique_id[len(prefix) + 1 :]))
    return keys
