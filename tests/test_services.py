"""Integration services."""

from __future__ import annotations

import time

import pytest
import voluptuous as vol

from custom_components.rointe.const import DOMAIN

from .helpers import TOWEL_V2, state


async def test_boost_services_target_the_entity_device(hass, integration, cloud):
    entity_id = state(hass, "climate", TOWEL_V2).entity_id
    await hass.services.async_call(
        DOMAIN,
        "activate_boost",
        {"entity_id": entity_id, "duration": 5, "temperature": 25},
        blocking=True,
    )
    key, body = cloud.writes[-1]
    assert body.pop("timer_time") == pytest.approx(time.time() + 300, abs=5)
    assert (key, body) == (TOWEL_V2, {"timer_temp": 25.0, "timer_mode": True})

    await hass.services.async_call(
        DOMAIN, "deactivate_boost", {"entity_id": entity_id}, blocking=True
    )
    key, body = cloud.writes[-1]
    assert body.pop("timer_time") == pytest.approx(time.time(), abs=5)
    assert (key, body) == (TOWEL_V2, {"timer_mode": False})


async def test_set_schedule(hass, integration, cloud):
    entity_id = state(hass, "climate", TOWEL_V2).entity_id
    week = {str(day): "E" * 7 + "C" * 3 + "E" * 14 for day in range(7)}
    await hass.services.async_call(
        DOMAIN,
        "set_schedule",
        {"entity_id": entity_id, "schedule": week},
        blocking=True,
    )
    assert cloud.writes[-1] == (TOWEL_V2, {"schedule": week})


async def test_set_schedule_rejects_an_invalid_day(hass, integration, cloud):
    entity_id = state(hass, "climate", TOWEL_V2).entity_id
    writes = len(cloud.writes)
    with pytest.raises(vol.Invalid, match="day 0"):
        await hass.services.async_call(
            DOMAIN,
            "set_schedule",
            {"entity_id": entity_id, "schedule": {"0": "CX" + "E" * 22}},
            blocking=True,
        )
    assert len(cloud.writes) == writes


async def test_services_stay_registered_without_an_installation(
    hass, integration, cloud
):
    entity_id = state(hass, "climate", TOWEL_V2).entity_id
    assert await hass.config_entries.async_unload(integration.entry_id)
    await hass.async_block_till_done()
    writes = len(cloud.writes)
    await hass.services.async_call(
        DOMAIN, "deactivate_boost", {"entity_id": entity_id}, blocking=True
    )
    assert len(cloud.writes) == writes
