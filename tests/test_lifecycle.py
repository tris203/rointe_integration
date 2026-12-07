"""Product profiles, failures and devices that appear later."""

from __future__ import annotations

import json

import pytest

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr

from custom_components.rointe.const import CONF_API_TYPE, DOMAIN
from custom_components.rointe.diagnostics import async_get_config_entry_diagnostics

from .conftest import async_setup_integration, device_id
from .helpers import RADIATOR_V2, ALL_DEVICES, entity_keys, state
from .test_entities import COMMON


async def test_unknown_product_gets_only_the_common_entities(hass, cloud):
    # A product the integration has not been checked against offers nothing
    # that depends on firmware maintaining a reading.
    cloud.data(RADIATOR_V2)["product_version"] = "v9"
    entry = await async_setup_integration(hass)
    assert entity_keys(hass, entry.entry_id, RADIATOR_V2) == COMMON
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, device_id(RADIATOR_V2)), entry.entry_id
    )
    assert device.model == "Radiator V9"


async def test_failed_write_raises_and_keeps_state(hass, integration, cloud):
    switch = state(hass, "switch", RADIATOR_V2, "silence_mode")
    cloud.socket.unreachable = True
    with pytest.raises(HomeAssistantError, match="silence_mode"):
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": switch.entity_id}, blocking=True
        )
    assert hass.states.get(switch.entity_id).state == "off"
    assert not cloud.data(RADIATOR_V2).get("silence_mode")


async def test_device_added_later_gets_its_entities(hass, integration, cloud):
    cloud.add_device("SERIAL-RADIATOR-NEW", "radiator_v2", "Study")
    await hass.data[DOMAIN][integration.entry_id].async_refresh()
    await hass.async_block_till_done()
    assert entity_keys(hass, integration.entry_id, "SERIAL-RADIATOR-NEW") == entity_keys(
        hass, integration.entry_id, RADIATOR_V2
    )


async def test_unreadable_installation_marks_entities_unavailable(
    hass, integration, cloud
):
    cloud.installation = None
    await hass.data[DOMAIN][integration.entry_id].async_refresh()
    await hass.async_block_till_done()
    assert state(hass, "climate", RADIATOR_V2).state == "unavailable"


async def test_diagnostics_serialise(hass, integration):
    diagnostics = await async_get_config_entry_diagnostics(hass, integration)
    json.dumps(diagnostics)
    assert len(diagnostics["devices"]) == len(ALL_DEVICES)
    decoded = diagnostics["devices"][device_id(RADIATOR_V2)]
    assert decoded["profile"]["product_name"] == "D-Series Radiator"
    assert decoded["decoded"]["level"] == "eco"


async def test_unload_closes_the_socket_and_removes_services(hass, integration, cloud):
    assert await hass.config_entries.async_unload(integration.entry_id)
    await hass.async_block_till_done()
    assert cloud.socket.closed
    assert DOMAIN not in hass.data
    assert not hass.services.has_service(DOMAIN, "activate_boost")
    assert state(hass, "climate", RADIATOR_V2).state == "unavailable"


async def test_options_change_reloads_the_entry(hass, integration, cloud):
    coordinator = hass.data[DOMAIN][integration.entry_id]
    hass.config_entries.async_update_entry(
        integration, options={CONF_API_TYPE: "nexa"}
    )
    await hass.async_block_till_done()
    assert cloud.socket.closed
    assert hass.data[DOMAIN][integration.entry_id] is not coordinator
    assert hass.services.has_service(DOMAIN, "activate_boost")
    assert state(hass, "climate", RADIATOR_V2).state == "auto"
