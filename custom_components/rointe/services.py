"""Services for Rointe integration."""

from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)

from .const import DOMAIN
from .coordinator import RointeDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

ATTR_DURATION = "duration"
ATTR_TEMPERATURE = "temperature"
ATTR_SCHEDULE = "schedule"

SERVICE_ACTIVATE_BOOST = "activate_boost"
SERVICE_DEACTIVATE_BOOST = "deactivate_boost"
SERVICE_SET_SCHEDULE = "set_schedule"

SERVICE_ACTIVATE_BOOST_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_ids,
        vol.Required(ATTR_DURATION, default=60): vol.All(
            vol.Coerce(int), vol.Range(min=5, max=240)
        ),
        vol.Optional(ATTR_TEMPERATURE): vol.All(
            vol.Coerce(float), vol.Range(min=15, max=30)
        ),
    }
)

SERVICE_DEACTIVATE_BOOST_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_ids,
    }
)

SERVICE_SET_SCHEDULE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_ids,
        vol.Required(ATTR_SCHEDULE): dict,
    }
)


def _resolve_targets(hass: HomeAssistant, entity_ids: list[str]):
    """Yield (coordinator, device) for each targeted Rointe entity."""
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    for entity_id in entity_ids:
        entry = entity_registry.async_get(entity_id)
        if not entry or entry.platform != DOMAIN or not entry.device_id:
            _LOGGER.warning("%s is not a Rointe entity", entity_id)
            continue
        device_entry = device_registry.async_get(entry.device_id)
        coordinator = hass.data.get(DOMAIN, {}).get(entry.config_entry_id)
        if device_entry is None or not isinstance(
            coordinator, RointeDataUpdateCoordinator
        ):
            continue
        for domain, rointe_id in device_entry.identifiers:
            if domain == DOMAIN and (
                device := coordinator.device_manager.rointe_devices.get(rointe_id)
            ):
                yield coordinator, device
                break


async def async_setup_services(hass: HomeAssistant) -> None:
    """Set up services for Rointe integration."""

    async def async_activate_boost(call: ServiceCall) -> None:
        """Activate boost mode."""
        entity_ids = call.data[ATTR_ENTITY_ID]
        duration = call.data[ATTR_DURATION]
        temperature = call.data.get(ATTR_TEMPERATURE)

        for coordinator, device in _resolve_targets(hass, entity_ids):
            _LOGGER.info(
                "Activating boost for %s: %d minutes, temp=%s",
                device.name,
                duration,
                temperature,
            )

            await coordinator.device_manager.async_start_boost(
                device, duration, temperature
            )

    async def async_deactivate_boost(call: ServiceCall) -> None:
        """Deactivate boost mode."""
        entity_ids = call.data[ATTR_ENTITY_ID]

        for coordinator, device in _resolve_targets(hass, entity_ids):
            _LOGGER.info("Deactivating boost for %s", device.name)

            await coordinator.device_manager.async_cancel_boost(device)

    async def async_set_schedule(call: ServiceCall) -> None:
        """Set the schedule."""
        entity_ids = call.data[ATTR_ENTITY_ID]
        schedule = _validated_schedule(call.data[ATTR_SCHEDULE])

        for coordinator, device in _resolve_targets(hass, entity_ids):
            _LOGGER.info("Setting schedule for %s", device.name)
            await coordinator.device_manager.async_write_settings(
                device, {"schedule": schedule}
            )

    hass.services.async_register(
        DOMAIN,
        SERVICE_ACTIVATE_BOOST,
        async_activate_boost,
        schema=SERVICE_ACTIVATE_BOOST_SCHEMA,
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_DEACTIVATE_BOOST,
        async_deactivate_boost,
        schema=SERVICE_DEACTIVATE_BOOST_SCHEMA,
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_SCHEDULE,
        async_set_schedule,
        schema=SERVICE_SET_SCHEDULE_SCHEMA,
    )


@callback
def async_unload_services(hass: HomeAssistant) -> None:
    """Remove the services once no installation is set up."""
    for service in (
        SERVICE_ACTIVATE_BOOST,
        SERVICE_DEACTIVATE_BOOST,
        SERVICE_SET_SCHEDULE,
    ):
        hass.services.async_remove(DOMAIN, service)


def _validated_schedule(schedule: dict) -> dict[str, str]:
    """Return the schedule with day keys as strings and levels upper case.

    Each day is 24 hourly levels: C (comfort), E (eco) or O (frost protection).
    """
    validated: dict[str, str] = {}
    for day, hours in schedule.items():
        if not isinstance(hours, str) or len(hours) != 24:
            raise ServiceValidationError(
                f"Schedule for day {day} must be a 24-character string"
            )
        if invalid := set(hours.upper()) - {"C", "E", "O"}:
            raise ServiceValidationError(
                f"Invalid schedule characters for day {day}: {''.join(sorted(invalid))}"
            )
        validated[str(day)] = hours.upper()
    return validated
