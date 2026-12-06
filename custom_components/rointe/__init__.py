"""The Rointe Heaters integration."""

from __future__ import annotations

from .rointesdk.rointe_api import ApiResponse, RointeAPI

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import (
    API_TYPE_AUTO,
    CONF_API_TYPE,
    CONF_INSTALLATION,
    CONF_PASSWORD,
    CONF_USERNAME,
    DOMAIN,
    PLATFORMS,
)
from .coordinator import RointeDataUpdateCoordinator
from .device_manager import RointeDeviceManager
from .services import async_setup_services


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Rointe Heaters from a config entry."""

    api_type = entry.options.get(CONF_API_TYPE, entry.data.get(CONF_API_TYPE))
    if not api_type:
        api_type = API_TYPE_AUTO
    rointe_api = RointeAPI(
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        api_type=api_type,
    )

    # Login to the Rointe API.
    login_result: ApiResponse = await hass.async_add_executor_job(
        rointe_api.initialize_authentication
    )

    if not login_result.success:
        raise ConfigEntryNotReady("Unable to connect to the Rointe API")

    rointe_device_manager = RointeDeviceManager(
        username=entry.data[CONF_USERNAME],
        password=entry.data[CONF_PASSWORD],
        installation_id=entry.data[CONF_INSTALLATION],
        hass=hass,
        rointe_api=rointe_api,
    )

    rointe_coordinator = RointeDataUpdateCoordinator(hass, entry, rointe_device_manager)

    await rointe_coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = rointe_coordinator

    # Set up services (only once)
    if not hass.services.has_service(DOMAIN, "activate_boost"):
        await async_setup_services(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _async_remove_stale_entities(hass, entry, rointe_coordinator)
    return True


def _async_remove_stale_entities(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: RointeDataUpdateCoordinator
) -> None:
    """Remove entities this version no longer provides for a reporting device.

    Entities of devices missing from this refresh are kept, so a cloud outage
    at startup cannot delete them.
    """
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    for entity_entry in er.async_entries_for_config_entry(
        entity_registry, entry.entry_id
    ):
        if entity_entry.disabled_by or not entity_entry.device_id:
            continue
        state = hass.states.get(entity_entry.entity_id)
        if state is None or not state.attributes.get("restored"):
            continue
        device_entry = device_registry.async_get(entity_entry.device_id)
        if device_entry and any(
            domain == DOMAIN and rointe_id in coordinator.device_manager.rointe_devices
            for domain, rointe_id in device_entry.identifiers
        ):
            entity_registry.async_remove(entity_entry.entity_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry and removes event handlers."""

    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        coordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await hass.async_add_executor_job(coordinator.device_manager.rointe_api.close)

    return unload_ok
