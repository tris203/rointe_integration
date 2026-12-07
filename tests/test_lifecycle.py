"""Product profiles, failures and devices that appear later."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from unittest.mock import patch

import pytest

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.rointe import _async_remove_stale_entities
from custom_components.rointe.const import CONF_API_TYPE, DOMAIN
from custom_components.rointe.diagnostics import async_get_config_entry_diagnostics
from custom_components.rointe.rointesdk.dto import StoredFields
from custom_components.rointe.rointesdk.rointe_api import ApiResponse

from .conftest import async_setup_integration, device_id
from .helpers import ALL_DEVICES, RADIATOR_V2, TOWEL_V2, entity_keys, state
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


async def test_unknown_product_follows_its_schedule(hass, cloud):
    # An unknown product's status may be a fixed placeholder, as on v3.
    data = cloud.data(RADIATOR_V2)
    data.update(
        product_version="v9",
        status="comfort",
        schedule={str(day): "E" * 24 for day in range(7)},
    )
    await async_setup_integration(hass)
    climate = state(hass, "climate", RADIATOR_V2)
    assert climate.attributes["preset_mode"] == "eco"
    assert climate.attributes["temperature"] == data["eco"]


def _on_store(cloud, serial: str, field: str, then) -> None:
    """Run then() once the cloud has stored and confirmed a device field."""
    store = cloud.socket._on_set

    def on_set(path: str, value) -> None:
        store(path, value)
        if path.endswith(f"{serial}/data/{field}"):
            then()

    cloud.socket._on_set = on_set


async def _set_temperature(hass, serial: str, temperature: float) -> None:
    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": state(hass, "climate", serial).entity_id, "temperature": temperature},
        blocking=True,
    )


async def test_a_push_after_a_field_is_written_wins(hass, integration, cloud):
    # Another app sets 23 after the cloud confirmed our 21.
    _on_store(cloud, RADIATOR_V2, "mode", lambda: cloud.push(RADIATOR_V2, "temp", 23.0))
    await _set_temperature(hass, RADIATOR_V2, 21)
    climate = state(hass, "climate", RADIATOR_V2)
    assert climate.attributes["temperature"] == 23.0
    assert climate.state == "heat"


async def test_a_push_before_a_field_is_written_loses(hass, integration, cloud):
    # Fields are written one at a time: a push of the old mode between the
    # temperature and the mode is older than the mode written after it.
    _on_store(cloud, RADIATOR_V2, "temp", lambda: cloud.push(RADIATOR_V2, "mode", 1))
    await _set_temperature(hass, RADIATOR_V2, 21)
    assert cloud.data(RADIATOR_V2)["mode"] == 0
    climate = state(hass, "climate", RADIATOR_V2)
    assert climate.state == "heat"
    assert climate.attributes["temperature"] == 21


async def test_a_nested_merge_push_after_a_write_wins(hass, integration, cloud):
    frost = "O" * 24
    _on_store(
        cloud,
        TOWEL_V2,
        "last_sync_datetime_app",
        lambda: cloud.push_merge(TOWEL_V2, {"schedule/0": frost}),
    )
    week = {str(day): "C" * 24 for day in range(7)}
    await hass.services.async_call(
        DOMAIN,
        "set_schedule",
        {"entity_id": state(hass, "climate", TOWEL_V2).entity_id, "schedule": week},
        blocking=True,
    )
    await hass.async_block_till_done()
    # The push changed part of the written schedule, so the device is read again.
    device = hass.data[DOMAIN][integration.entry_id].devices[device_id(TOWEL_V2)]
    assert device.schedule == cloud.data(TOWEL_V2)["schedule"]
    assert device.schedule["0"] == frost
    assert device.schedule["1"] == "C" * 24


async def test_writes_to_a_device_apply_in_order(hass, integration):
    manager = hass.data[DOMAIN][integration.entry_id].device_manager
    device = manager.rointe_devices[device_id(RADIATOR_V2)]
    first_may_finish = threading.Event()

    def write_settings(_device, fields):
        if fields["silence_mode"] is False:
            first_may_finish.wait(5)
        stored = StoredFields()
        for name, value in fields.items():
            stored.add(name, value, time.monotonic())
        return ApiResponse(True, stored, None)

    with patch.object(manager.rointe_api, "write_settings", write_settings):
        first = hass.async_create_task(
            manager.async_write_settings(device, {"silence_mode": False})
        )
        await asyncio.sleep(0.05)
        second = hass.async_create_task(
            manager.async_write_settings(device, {"silence_mode": True})
        )
        await asyncio.sleep(0.05)
        first_may_finish.set()
        await asyncio.gather(first, second)
    assert device.silence_mode is True


async def test_firmware_entity_appears_once_the_catalogue_arrives(
    hass, integration
):
    coordinator = hass.data[DOMAIN][integration.entry_id]
    device = coordinator.devices[device_id(RADIATOR_V2)]
    registry = er.async_get(hass)
    unique_id = f"{device.id}-fw_update_available"
    assert not registry.async_get_entity_id("update", DOMAIN, unique_id)
    device.latest_firmware_version = "9.0"
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert registry.async_get_entity_id("update", DOMAIN, unique_id)


async def test_a_poll_read_before_a_write_keeps_the_write(hass, integration, cloud):
    # The poll reads the device, then waits on the statistics while the write
    # lands; its older reading must not replace the written state.
    cloud.statistics_gate = threading.Event()
    coordinator = hass.data[DOMAIN][integration.entry_id]
    poll = hass.async_create_task(coordinator.async_refresh())
    await asyncio.sleep(0.1)
    await _set_temperature(hass, RADIATOR_V2, 21)
    cloud.statistics_gate.set()
    await poll
    climate = state(hass, "climate", RADIATOR_V2)
    assert climate.state == "heat"
    assert climate.attributes["temperature"] == 21


async def test_a_setting_queued_behind_boost_still_ends_it(hass, integration, cloud):
    boost_may_finish = threading.Event()
    _on_store(cloud, TOWEL_V2, "timer_mode", lambda: boost_may_finish.wait(5))
    entity_id = state(hass, "climate", TOWEL_V2).entity_id
    boost = hass.async_create_task(
        hass.services.async_call(
            "climate",
            "set_preset_mode",
            {"entity_id": entity_id, "preset_mode": "boost"},
            blocking=True,
        )
    )
    await asyncio.sleep(0.05)
    setpoint = hass.async_create_task(_set_temperature(hass, TOWEL_V2, 21))
    await asyncio.sleep(0.05)
    boost_may_finish.set()
    await asyncio.gather(boost, setpoint)
    assert cloud.data(TOWEL_V2)["timer_mode"] is False
    climate = state(hass, "climate", TOWEL_V2)
    assert climate.attributes["preset_mode"] != "boost"
    assert climate.attributes["temperature"] == 21


async def test_a_partly_failed_write_shows_what_the_cloud_stored(
    hass, integration, cloud
):
    # The temperature is stored, then the cloud stops answering.
    _on_store(cloud, RADIATOR_V2, "temp", lambda: setattr(cloud.socket, "unreachable", True))
    with pytest.raises(HomeAssistantError):
        await _set_temperature(hass, RADIATOR_V2, 21)
    await hass.async_block_till_done()
    device = hass.data[DOMAIN][integration.entry_id].devices[device_id(RADIATOR_V2)]
    assert device.temp == cloud.data(RADIATOR_V2)["temp"] == 21


@pytest.mark.parametrize(("nexa", "kept"), [(True, False), (False, True)])
async def test_firmware_entities_are_orphans_only_without_a_catalogue(
    hass, integration, nexa, kept
):
    # Nexa has no firmware catalogue; on Connect the catalogue request may
    # just have failed.
    coordinator = hass.data[DOMAIN][integration.entry_id]
    device = coordinator.devices[device_id(RADIATOR_V2)]
    registry = er.async_get(hass)
    entry = registry.async_get_or_create(
        "update",
        DOMAIN,
        f"{device.id}-fw_update_available",
        config_entry=integration,
        device_id=dr.async_get(hass)
        .async_get_device_by_identifier((DOMAIN, device.id), integration.entry_id)
        .id,
    )
    coordinator.rointe_api.use_nexa_ws = nexa
    _async_remove_stale_entities(hass, integration, coordinator)
    assert (registry.async_get(entry.entity_id) is not None) is kept
