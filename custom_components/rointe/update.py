"""Update entity platform for Rointe devices."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.update import (
    UpdateDeviceClass,
    UpdateEntity,
    UpdateEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import RointeDataUpdateCoordinator
from .entity import RointeEntity, RointeEntityDescription, async_add_device_entities
from .rointesdk.device import RointeDevice


@dataclass(frozen=True, kw_only=True)
class RointeUpdateEntityDescription(RointeEntityDescription, UpdateEntityDescription):
    """Describes the firmware update entity."""


UPDATE_DESCRIPTION = RointeUpdateEntityDescription(
    key="update_available",
    name="Update Available",
    device_class=UpdateDeviceClass.FIRMWARE,
    entity_category=EntityCategory.DIAGNOSTIC,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the firmware update entities from the config entry."""
    coordinator: RointeDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    # Nexa accounts have no firmware catalogue, so the entity would stay unknown.
    async_add_device_entities(
        coordinator,
        async_add_entities,
        lambda device: [RointeUpdateEntity(coordinator, device)]
        if device.latest_firmware_version is not None
        else [],
    )


class RointeUpdateEntity(RointeEntity, UpdateEntity):
    """Firmware update entity."""

    def __init__(
        self, coordinator: RointeDataUpdateCoordinator, device: RointeDevice
    ) -> None:
        """Init the update entity."""
        super().__init__(coordinator, device, UPDATE_DESCRIPTION)
        self._attr_unique_id = f"{device.id}-fw_update_available"

    @property
    def installed_version(self) -> str | None:
        """Version installed and in use."""
        return self.device.firmware_version

    @property
    def latest_version(self) -> str | None:
        """Latest version available for install."""
        return self.device.latest_firmware_version
