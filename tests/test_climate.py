"""Climate entity state and commands."""

from __future__ import annotations

import time

from freezegun import freeze_time
from homeassistant.exceptions import ServiceValidationError
import pytest

from .conftest import async_setup_integration
from .helpers import (
    RADIATOR_V2,
    RADIATOR_V3,
    THERM_AIR,
    THERM_FLOOR,
    TOWEL_V2,
    state,
)


def climate(hass, serial):
    return state(hass, "climate", serial)


@pytest.mark.parametrize(
    ("serial", "mode", "action", "preset", "target", "current"),
    [
        # v2 radiator: status_warming 2 means the element is on.
        (RADIATOR_V2, "auto", "heating", "eco", 15.5, 16.0),
        # Towel rail: status_warming 1 is maintaining, not heating.
        (TOWEL_V2, "auto", "idle", "eco", 17.0, 17.5),
        # Underfloor: reported level and air temperature in automatic mode.
        (THERM_FLOOR, "auto", "idle", "comfort", 21.0, 18.5),
        (THERM_AIR, "auto", "idle", "eco", 17.0, 22.0),
    ],
)
async def test_state(hass, integration, serial, mode, action, preset, target, current):
    entity = climate(hass, serial)
    assert entity.state == mode
    assert entity.attributes["hvac_action"] == action
    assert entity.attributes["preset_mode"] == preset
    assert entity.attributes["temperature"] == target
    assert entity.attributes["current_temperature"] == current
    assert entity.attributes["preset_modes"] == ["eco", "comfort", "ice", "boost"]


@pytest.mark.parametrize(
    ("time", "preset", "target"),
    [
        ("2026-12-07 17:30:00+00:00", "comfort", 20.0),
        ("2026-12-07 10:30:00+00:00", "eco", 15.0),
    ],
)
async def test_v3_follows_its_schedule(hass, cloud, time, preset, target):
    # V3 firmware reports a fixed status, so the level comes from the schedule
    # (Monday: comfort at 17:00, eco at 10:00).
    with freeze_time(time):
        await async_setup_integration(hass)
        entity = climate(hass, RADIATOR_V3)
        assert entity.attributes["preset_mode"] == preset
        assert entity.attributes["temperature"] == target
        # V3 firmware does not report when its element is on.
        assert entity.attributes.get("hvac_action") is None


async def test_floor_probe_is_room_temperature_only_in_manual(hass, integration, cloud):
    # Automatic mode regulates on air even with the floor probe selected.
    assert climate(hass, THERM_FLOOR).attributes["current_temperature"] == 18.5
    cloud.push(THERM_FLOOR, "mode", 0)
    await hass.async_block_till_done()
    entity = climate(hass, THERM_FLOOR)
    assert entity.state == "heat"
    assert entity.attributes["current_temperature"] == 27.5


async def _call(hass, service, serial, **data):
    await hass.services.async_call(
        "climate",
        service,
        {"entity_id": climate(hass, serial).entity_id, **data},
        blocking=True,
    )


async def test_set_temperature_switches_to_manual(hass, integration, cloud):
    await _call(hass, "set_temperature", RADIATOR_V2, temperature=21.3)
    assert cloud.writes[-1] == (
        RADIATOR_V2,
        {"temp": 21.5, "mode": 0, "power": 2, "status": "none"},
    )
    entity = climate(hass, RADIATOR_V2)
    assert entity.state == "heat"
    assert entity.attributes["temperature"] == 21.5


async def test_set_temperature_with_heat_mode(hass, integration, cloud):
    await _call(hass, "set_temperature", RADIATOR_V2, temperature=21, hvac_mode="heat")
    assert cloud.writes[-1] == (
        RADIATOR_V2,
        {"temp": 21.0, "mode": 0, "power": 2, "status": "none"},
    )


@pytest.mark.parametrize("hvac_mode", ["off", "auto"])
async def test_set_temperature_rejects_modes_without_a_setpoint(
    hass, integration, cloud, hvac_mode
):
    writes = len(cloud.writes)
    with pytest.raises(ServiceValidationError):
        await _call(
            hass, "set_temperature", RADIATOR_V2, temperature=21, hvac_mode=hvac_mode
        )
    assert len(cloud.writes) == writes
    assert climate(hass, RADIATOR_V2).state == "auto"


async def test_auto_writes_only_the_mode(hass, integration, cloud):
    await _call(hass, "set_hvac_mode", RADIATOR_V2, hvac_mode="auto")
    assert cloud.writes[-1] == (RADIATOR_V2, {"mode": 1, "power": 2})


async def test_off(hass, integration, cloud):
    await _call(hass, "set_hvac_mode", RADIATOR_V2, hvac_mode="off")
    assert cloud.writes[-1] == (RADIATOR_V2, {"power": 1, "mode": 0, "status": "off"})
    assert climate(hass, RADIATOR_V2).state == "off"


async def test_turn_off_and_on(hass, integration, cloud):
    await _call(hass, "turn_off", RADIATOR_V2)
    assert cloud.writes[-1] == (RADIATOR_V2, {"power": 1, "mode": 0, "status": "off"})
    await _call(hass, "turn_on", RADIATOR_V2)
    assert cloud.writes[-1] == (
        RADIATOR_V2,
        {"temp": 19.0, "mode": 0, "power": 2, "status": "none"},
    )
    assert climate(hass, RADIATOR_V2).state == "heat"


async def test_preset_sets_its_temperature(hass, integration, cloud):
    await _call(hass, "set_preset_mode", RADIATOR_V2, preset_mode="comfort")
    assert cloud.writes[-1] == (
        RADIATOR_V2,
        {"temp": 19.0, "mode": 0, "power": 2, "status": "none"},
    )


async def test_boost_runs_the_timer_and_other_settings_end_it(hass, integration, cloud):
    await _call(hass, "set_preset_mode", TOWEL_V2, preset_mode="boost")
    key, body = cloud.writes[-1]
    assert key == TOWEL_V2
    assert body.pop("timer_time") == pytest.approx(time.time() + 3600, abs=5)
    assert body == {"timer_temp": 30.0, "timer_mode": True}
    entity = climate(hass, TOWEL_V2)
    assert entity.attributes["preset_mode"] == "boost"
    assert entity.attributes["temperature"] == 30
    assert entity.attributes["hvac_action"] == "heating"

    await _call(hass, "set_preset_mode", TOWEL_V2, preset_mode="eco")
    key, body = cloud.writes[-2]
    assert body.pop("timer_time") == pytest.approx(time.time(), abs=5)
    assert (key, body) == (TOWEL_V2, {"timer_mode": False})
    assert climate(hass, TOWEL_V2).attributes["preset_mode"] == "eco"


async def test_manual_preset_survives_a_refresh(hass, integration, cloud):
    # Nexa reports status "none" for manual setpoints; the level is matched
    # from the setpoint.
    await _call(hass, "set_preset_mode", RADIATOR_V2, preset_mode="eco")
    await hass.data["rointe"][integration.entry_id].async_refresh()
    await hass.async_block_till_done()
    entity = climate(hass, RADIATOR_V2)
    assert entity.state == "heat"
    assert entity.attributes["preset_mode"] == "eco"
