"""The Rointe Heaters integration."""

from __future__ import annotations

from .rointesdk.rointe_api import ApiResponse, RointeAPI

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import (
    API_TYPE_AUTO,
    CONF_API_TYPE,
    CONF_INSTALLATION,
    CONF_PASSWORD,
    CONF_USERNAME,
    DOMAIN,
    LOGGER,
    PLATFORMS,
)
from .coordinator import RointeDataUpdateCoordinator
from .device_manager import RointeDeviceManager
from .services import async_setup_services, async_unload_services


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
        if rointe_api.credentials_rejected:
            raise ConfigEntryAuthFailed("Rointe rejected the email or password")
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
    # Options choose the API, so apply them by setting the entry up again.
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry and close its connection to the cloud."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    coordinator: RointeDataUpdateCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
    await hass.async_add_executor_job(coordinator.rointe_api.close)
    if not hass.data[DOMAIN]:
        hass.data.pop(DOMAIN)
        async_unload_services(hass)
    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry after its options change."""
    await hass.config_entries.async_reload(entry.entry_id)


def _async_remove_stale_entities(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: RointeDataUpdateCoordinator
) -> None:
    """Remove entities this version no longer provides for a reporting device.

    Platform setup has added every provided entity by now, so a registry entry
    without a state is stale. It is only removed when the same device has a
    live entity on the same platform, so a failed platform or a device missing
    from this refresh cannot lose its entities.
    """
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    entries = er.async_entries_for_config_entry(entity_registry, entry.entry_id)
    live = {
        (e.device_id, e.domain)
        for e in entries
        if hass.states.get(e.entity_id) is not None
    }
    for entity_entry in entries:
        # Nexa has no firmware catalogue, so its firmware entities are not
        # created. On Connect a failed catalogue request leaves them alone.
        firmware_orphan = coordinator.rointe_api.use_nexa_ws and (
            entity_entry.unique_id.endswith("-fw_update_available")
        )
        if (
            entity_entry.disabled_by
            or hass.states.get(entity_entry.entity_id) is not None
            or (
                not firmware_orphan
                and (entity_entry.device_id, entity_entry.domain) not in live
            )
        ):
            continue
        device_entry = device_registry.async_get(entity_entry.device_id)
        if device_entry and any(
            domain == DOMAIN and rointe_id in coordinator.device_manager.rointe_devices
            for domain, rointe_id in device_entry.identifiers
        ):
            LOGGER.info("Removing %s, no longer provided", entity_entry.entity_id)
            entity_registry.async_remove(entity_entry.entity_id)
