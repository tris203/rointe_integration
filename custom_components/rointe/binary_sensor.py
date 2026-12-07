"""Binary sensor platform for Rointe devices."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import RointeDataUpdateCoordinator
from .entity import RointeEntity, RointeEntityDescription, async_add_described_entities
from .rointesdk.device import RointeDevice


@dataclass(frozen=True, kw_only=True)
class RointeBinarySensorEntityDescription(
    RointeEntityDescription, BinarySensorEntityDescription
):
    """Describes a Rointe binary sensor entity."""

    value_fn: Callable[[RointeDevice], bool | None]


BINARY_SENSOR_DESCRIPTIONS: tuple[RointeBinarySensorEntityDescription, ...] = (
    RointeBinarySensorEntityDescription(
        key="window_open",
        name="Window Open",
        device_class=BinarySensorDeviceClass.WINDOW,
        # Closed while detection is off; the status field can be stale then.
        value_fn=lambda device: device.windows_open_mode
        and device.windows_open_status,
        supported_fn=lambda device: "windows_open_mode" in device.raw_data,
    ),
    RointeBinarySensorEntityDescription(
        key="timer_active",
        name="Boost",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda device: device.timer_mode,
    ),
    RointeBinarySensorEntityDescription(
        key="heating",
        name="Heating",
        device_class=BinarySensorDeviceClass.HEAT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda device: device.heating,
        supported_fn=lambda device: device.profile.reports_heating,
    ),
    RointeBinarySensorEntityDescription(
        key="connected",
        name="Connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda device: device.is_alive,
    ),
    RointeBinarySensorEntityDescription(
        key="local_lock",
        name="Local Controls Locked",
        device_class=BinarySensorDeviceClass.LOCK,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda device: device.block_local,
    ),
    RointeBinarySensorEntityDescription(
        key="remote_lock",
        name="Remote Controls Locked",
        device_class=BinarySensorDeviceClass.LOCK,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda device: device.block_remote,
    ),
    RointeBinarySensorEntityDescription(
        key="pilot_wire",
        name="Pilot Wire Mode",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda device: device.pilot_mode,
        supported_fn=lambda device: device.raw_data.get("pilot_mode") is not None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Rointe binary sensors from a config entry."""
    coordinator: RointeDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_described_entities(
        coordinator, async_add_entities, RointeBinarySensor, BINARY_SENSOR_DESCRIPTIONS
    )


class RointeBinarySensor(RointeEntity, BinarySensorEntity):
    """Representation of a Rointe binary sensor."""

    entity_description: RointeBinarySensorEntityDescription

    @property
    def is_on(self) -> bool | None:
        """Return true if the binary sensor is on."""
        return self.entity_description.value_fn(self.device)
