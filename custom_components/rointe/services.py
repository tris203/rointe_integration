"""Services for Rointe integration."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.components.climate import DOMAIN as CLIMATE_DOMAIN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import service

from .const import DOMAIN

ATTR_DURATION = "duration"
ATTR_TEMPERATURE = "temperature"
ATTR_SCHEDULE = "schedule"

SERVICE_ACTIVATE_BOOST = "activate_boost"
SERVICE_DEACTIVATE_BOOST = "deactivate_boost"
SERVICE_SET_SCHEDULE = "set_schedule"


def _validated_schedule(schedule: dict) -> dict[str, str]:
    """Return the schedule with day keys as strings and levels upper case.

    Each day is 24 hourly levels: C (comfort), E (eco) or O (frost protection).
    """
    validated: dict[str, str] = {}
    for day, hours in schedule.items():
        if not isinstance(hours, str) or len(hours) != 24:
            raise vol.Invalid(f"Schedule for day {day} must be a 24-character string")
        if invalid := set(hours.upper()) - {"C", "E", "O"}:
            raise vol.Invalid(
                f"Invalid schedule characters for day {day}: {''.join(sorted(invalid))}"
            )
        validated[str(day)] = hours.upper()
    return validated


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the services, which act on Rointe climate entities."""
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_ACTIVATE_BOOST,
        entity_domain=CLIMATE_DOMAIN,
        schema={
            vol.Required(ATTR_DURATION, default=60): vol.All(
                vol.Coerce(int), vol.Range(min=5, max=240)
            ),
            vol.Optional(ATTR_TEMPERATURE): vol.All(
                vol.Coerce(float), vol.Range(min=15, max=30)
            ),
        },
        func="async_activate_boost",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_DEACTIVATE_BOOST,
        entity_domain=CLIMATE_DOMAIN,
        schema=None,
        func="async_deactivate_boost",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SET_SCHEDULE,
        entity_domain=CLIMATE_DOMAIN,
        schema={vol.Required(ATTR_SCHEDULE): vol.All(dict, _validated_schedule)},
        func="async_set_schedule",
    )
