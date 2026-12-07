"""Which entities each kind of device gets, and what they report."""

from __future__ import annotations

import pytest

from custom_components.rointe.sensor import SENSOR_DESCRIPTIONS

from .conftest import device_id

from .helpers import (
    RADIATOR_V2,
    RADIATOR_V3,
    THERM_AIR,
    THERM_FLOOR,
    TOWEL_V2,
    entity_keys,
    state,
)

# Every device offers these.
COMMON = {
    ("climate", ""),
    ("binary_sensor", "window_open"),
    ("binary_sensor", "timer_active"),
    ("binary_sensor", "connected"),
    ("binary_sensor", "local_lock"),
    ("binary_sensor", "remote_lock"),
    ("binary_sensor", "pilot_wire"),
    ("number", "comfort_temperature"),
    ("number", "eco_temperature"),
    ("number", "ice_temperature"),
    ("sensor", "current_temperature"),
    ("sensor", "target_temperature"),
    ("sensor", "energy"),
    ("sensor", "nominal_power"),
    ("sensor", "schedule_status"),
    ("sensor", "wifi_signal"),
    ("sensor", "boost_end"),
    ("sensor", "firmware_version"),
    ("switch", "window_detection"),
    ("switch", "local_lock"),
    ("switch", "remote_lock"),
    ("switch", "presence_detection"),
    ("switch", "do_not_disturb"),
    ("switch", "ice_mode"),
}
# Devices that report when their element is on.
HEATING = {
    ("binary_sensor", "heating"),
    ("sensor", "heating_status"),
    ("sensor", "power"),
}
USER_MODE = {
    ("number", "max_temperature"),
    ("number", "min_temperature"),
    ("switch", "user_mode"),
}
FLOOR = {
    ("sensor", "floor_temperature"),
    ("number", "floor_temperature_limit"),
}


@pytest.mark.parametrize(
    ("serial", "expected"),
    [
        (RADIATOR_V2, COMMON | HEATING | USER_MODE),
        (TOWEL_V2, COMMON | HEATING | USER_MODE),
        (
            RADIATOR_V3,
            COMMON
            | {
                ("sensor", "surface_temperature"),
                ("switch", "silence_mode"),
                ("switch", "surface_temperature_limit"),
                ("number", "surface_temperature_limit"),
            },
        ),
        (THERM_FLOOR, COMMON | HEATING | USER_MODE | FLOOR),
        (THERM_AIR, COMMON | HEATING | USER_MODE | FLOOR),
    ],
)
async def test_entities_per_device(hass, integration, serial, expected) -> None:
    assert entity_keys(hass, integration.entry_id, serial) == expected


async def test_energy_is_split_by_zone_and_type(hass, integration) -> None:
    # 100 kWh for 20 cost units: 5 kWh per unit. The Bathroom zone (5) holds the
    # towel rail and an underfloor thermostat; type 4 (8) less the Kitchen (7)
    # leaves 1 for the Bathroom thermostat and 4 for the towel rail.
    energy = {
        serial: float(state(hass, "sensor", serial, "energy").state)
        for serial in (RADIATOR_V2, RADIATOR_V3, TOWEL_V2, THERM_FLOOR, THERM_AIR)
    }
    assert energy == {
        RADIATOR_V2: 10.0,
        RADIATOR_V3: 30.0,
        TOWEL_V2: 20.0,
        THERM_FLOOR: 5.0,
        THERM_AIR: 35.0,
    }


async def test_floor_temperature_and_limit(hass, integration) -> None:
    assert state(hass, "sensor", THERM_FLOOR, "floor_temperature").state == "27.5"
    assert state(hass, "number", THERM_FLOOR, "floor_temperature_limit").state == "25"


async def test_surface_temperature(hass, integration) -> None:
    assert state(hass, "sensor", RADIATOR_V3, "surface_temperature").state == "38.0"


async def test_pushed_change_updates_state(hass, integration, cloud) -> None:
    assert state(hass, "binary_sensor", RADIATOR_V2, "window_open").state == "off"
    cloud.push(RADIATOR_V2, "windows_open_mode", True)
    cloud.push(RADIATOR_V2, "windows_open_status", True)
    await hass.async_block_till_done()
    assert state(hass, "binary_sensor", RADIATOR_V2, "window_open").state == "on"


async def test_switch_writes_its_field(hass, integration, cloud) -> None:
    switch = state(hass, "switch", RADIATOR_V2, "do_not_disturb")
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch.entity_id}, blocking=True
    )
    assert cloud.writes[-1] == (RADIATOR_V2, {"dont_disturb_mode": True})
    assert hass.states.get(switch.entity_id).state == "on"


async def test_floor_limit_writes_whole_degrees(hass, integration, cloud) -> None:
    number = state(hass, "number", THERM_FLOOR, "floor_temperature_limit")
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": number.entity_id, "value": 24},
        blocking=True,
    )
    assert cloud.writes[-1] == (THERM_FLOOR, {"tpfl": 24})
    assert hass.states.get(number.entity_id).state == "24"


async def test_surface_limit_writes_half_degrees(hass, integration, cloud) -> None:
    number = state(hass, "number", RADIATOR_V3, "surface_temperature_limit")
    assert number.state == "43"
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": number.entity_id, "value": 42.5},
        blocking=True,
    )
    assert cloud.writes[-1] == (RADIATOR_V3, {"tpsf": 42.5})
    switch = state(hass, "switch", RADIATOR_V3, "surface_temperature_limit")
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch.entity_id}, blocking=True
    )
    assert cloud.writes[-1] == (RADIATOR_V3, {"surface_probe_enabled": True})
    assert hass.states.get(switch.entity_id).state == "on"


async def test_schedule_status_is_an_enum(hass, integration) -> None:
    sensor = state(hass, "sensor", RADIATOR_V2, "schedule_status")
    assert sensor.state == "eco"
    assert sensor.attributes["device_class"] == "enum"
    assert sensor.attributes["options"] == ["comfort", "eco", "off"]


async def test_status_sensors_report_only_their_options(hass, integration, cloud) -> None:
    # An enum sensor fails to write a state outside its options.
    enums = [d for d in SENSOR_DESCRIPTIONS if d.options]
    assert {d.key for d in enums} == {"heating_status", "schedule_status"}
    for power in (2, 1):
        for serial in (RADIATOR_V2, RADIATOR_V3, TOWEL_V2, THERM_FLOOR, THERM_AIR):
            cloud.push(serial, "power", power)
            await hass.async_block_till_done()
            device = integration.runtime_data.devices[device_id(serial)]
            for description in enums:
                if description.supported_fn(device):
                    assert description.value_fn(device) in [*description.options, None]
