"""Base entity and platform setup for Rointe devices."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity, EntityDescription
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, ROINTE_MANUFACTURER
from .coordinator import RointeDataUpdateCoordinator
from .device_manager import RointeDeviceManager
from .rointesdk.device import RointeDevice


@dataclass(frozen=True, kw_only=True)
class RointeEntityDescription(EntityDescription):
    """Describes a Rointe entity: which devices have it and when it reads."""

    # Whether a device gets the entity at all.
    supported_fn: Callable[[RointeDevice], bool] = lambda _: True
    # Whether the entity currently has a meaningful state.
    available_fn: Callable[[RointeDevice], bool] = lambda _: True


class RointeEntity(CoordinatorEntity[RointeDataUpdateCoordinator]):
    """An entity of one Rointe device.

    The unique id is the device id and the description key, unless a
    subclass keeps an older scheme.
    """

    _attr_has_entity_name = True
    entity_description: RointeEntityDescription

    def __init__(
        self,
        coordinator: RointeDataUpdateCoordinator,
        device: RointeDevice,
        description: RointeEntityDescription,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.entity_description = description
        self.device = device
        self._attr_unique_id = f"{device.id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.id)},
            manufacturer=ROINTE_MANUFACTURER,
            name=device.name,
            model=device.profile.product_name,
            sw_version=device.firmware_version,
            hw_version=device.hardware_version,
            # Only applied when the device is first registered.
            suggested_area=(coordinator.rointe_api.nexa_room(device.id) or {}).get(
                "name"
            ),
        )

    @property
    def device_manager(self) -> RointeDeviceManager:
        """Return the device manager."""
        return self.coordinator.device_manager

    @property
    def available(self) -> bool:
        """Return True if the device is reachable and the reading meaningful."""
        return (
            super().available
            and self.device.hass_available
            and self.entity_description.available_fn(self.device)
        )


def async_add_device_entities(
    coordinator: RointeDataUpdateCoordinator,
    async_add_entities: AddEntitiesCallback,
    entities_for: Callable[[RointeDevice], Iterable[Entity]],
) -> None:
    """Add the entities of each device, including devices found later.

    A device without entities is asked again on later refreshes, so an entity
    that depends on data fetched with the devices appears once it arrives.
    """
    added: set[str] = set()

    @callback
    def add_new_devices() -> None:
        entities: list[Entity] = []
        for device in coordinator.devices.values():
            if device.id in added:
                continue
            if device_entities := list(entities_for(device)):
                added.add(device.id)
                entities.extend(device_entities)
        if entities:
            async_add_entities(entities)

    add_new_devices()
    coordinator.config_entry.async_on_unload(
        coordinator.async_add_listener(add_new_devices)
    )


def async_add_described_entities(
    coordinator: RointeDataUpdateCoordinator,
    async_add_entities: AddEntitiesCallback,
    entity_class: Callable[
        [RointeDataUpdateCoordinator, RointeDevice, RointeEntityDescription], Entity
    ],
    descriptions: Sequence[RointeEntityDescription],
) -> None:
    """Add an entity for each description a device supports."""
    async_add_device_entities(
        coordinator,
        async_add_entities,
        lambda device: [
            entity_class(coordinator, device, description)
            for description in descriptions
            if description.supported_fn(device)
        ],
    )
