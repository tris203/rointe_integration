"""Number platform for Rointe devices."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import RointeDataUpdateCoordinator
from .entity import RointeEntity, RointeEntityDescription, async_add_described_entities
from .rointesdk.device import RointeDevice


@dataclass(frozen=True, kw_only=True)
class RointeNumberEntityDescription(RointeEntityDescription, NumberEntityDescription):
    """Describes a Rointe number entity."""

    value_fn: Callable[[RointeDevice], float | None]
    # The device field the number writes.
    field_name: str
    entity_category: EntityCategory | None = EntityCategory.CONFIG
    # Whether user mode caps the value between its minimum and maximum.
    capped_by_user_mode: bool = False


NUMBER_DESCRIPTIONS: tuple[RointeNumberEntityDescription, ...] = (
    RointeNumberEntityDescription(
        key="comfort_temperature",
        name="Comfort Temperature",
        icon="mdi:sun-thermometer",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_min_value=7,
        native_max_value=30,
        native_step=0.5,
        mode=NumberMode.BOX,
        field_name="comfort",
        value_fn=lambda device: device.comfort_temp,
        capped_by_user_mode=True,
    ),
    RointeNumberEntityDescription(
        key="eco_temperature",
        name="Eco Temperature",
        icon="mdi:leaf",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_min_value=7,
        native_max_value=30,
        native_step=0.5,
        mode=NumberMode.BOX,
        field_name="eco",
        value_fn=lambda device: device.eco_temp,
        capped_by_user_mode=True,
    ),
    RointeNumberEntityDescription(
        key="ice_temperature",
        name="Frost Protection Temperature",
        icon="mdi:snowflake-thermometer",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_min_value=5,
        native_max_value=15,
        native_step=0.5,
        mode=NumberMode.BOX,
        field_name="ice",
        value_fn=lambda device: device.ice_temp,
    ),
    RointeNumberEntityDescription(
        key="max_temperature",
        name="User Mode Maximum Setpoint",
        icon="mdi:thermometer-chevron-up",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_min_value=15,
        native_max_value=35,
        native_step=1,
        mode=NumberMode.BOX,
        field_name="um_max_temp",
        value_fn=lambda device: device.um_max_temp,
        supported_fn=lambda device: device.profile.user_mode,
    ),
    RointeNumberEntityDescription(
        key="min_temperature",
        name="User Mode Minimum Setpoint",
        icon="mdi:thermometer-chevron-down",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_min_value=5,
        native_max_value=20,
        native_step=1,
        mode=NumberMode.BOX,
        field_name="um_min_temp",
        value_fn=lambda device: device.um_min_temp,
        supported_fn=lambda device: device.profile.user_mode,
    ),
    RointeNumberEntityDescription(
        key="floor_temperature_limit",
        name="Floor Temperature Limit",
        icon="mdi:heating-coil",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_min_value=15,
        native_max_value=40,
        native_step=1,
        mode=NumberMode.BOX,
        field_name="tpfl",
        value_fn=lambda device: device.raw_data.get("tpfl"),
        supported_fn=lambda device: device.profile.floor_probe
        and "tpfl" in device.raw_data,
    ),
    RointeNumberEntityDescription(
        key="surface_temperature_limit",
        name="Surface Temperature Limit",
        icon="mdi:thermometer-alert",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_min_value=40,
        native_max_value=90,
        native_step=0.5,
        mode=NumberMode.BOX,
        field_name="tpsf",
        value_fn=lambda device: device.raw_data.get("tpsf"),
        # The limit applies while the Surface Temperature Limit switch is on.
        supported_fn=lambda device: device.profile.surface_probe
        and "tpsf" in device.raw_data,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Rointe number entities from a config entry."""
    coordinator: RointeDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_described_entities(
        coordinator, async_add_entities, RointeNumber, NUMBER_DESCRIPTIONS
    )


class RointeNumber(RointeEntity, NumberEntity):
    """Representation of a Rointe number entity."""

    entity_description: RointeNumberEntityDescription

    @property
    def native_value(self) -> float | None:
        """Return the current value."""
        return self.entity_description.value_fn(self.device)

    @property
    def native_min_value(self) -> float:
        """Return the minimum value."""
        if self.entity_description.capped_by_user_mode and (
            limits := self.device.setpoint_limits
        ):
            return limits[0]
        return super().native_min_value

    @property
    def native_max_value(self) -> float:
        """Return the maximum value."""
        if self.entity_description.capped_by_user_mode and (
            limits := self.device.setpoint_limits
        ):
            return limits[1]
        return super().native_max_value

    async def async_set_native_value(self, value: float) -> None:
        """Write the setting."""
        await self.device_manager.async_write_settings(
            self.device, {self.entity_description.field_name: value}
        )
