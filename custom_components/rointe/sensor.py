"""Sensor platform for Rointe devices."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType

from .coordinator import RointeConfigEntry
from .entity import RointeEntity, RointeEntityDescription, async_add_described_entities
from .rointesdk.device import RointeDevice
from .rointesdk.model import Level


@dataclass(frozen=True, kw_only=True)
class RointeSensorEntityDescription(RointeEntityDescription, SensorEntityDescription):
    """Describes a Rointe sensor entity."""

    value_fn: Callable[[RointeDevice], StateType | datetime]
    attributes_fn: Callable[[RointeDevice], dict[str, Any] | None] | None = None


def _get_heating_status(device: RointeDevice) -> str:
    """Map the device heating state to a readable state."""
    if not device.power:
        return "off"
    if device.heating:
        return "heating"
    # device.heating covers status_warming 2.
    return "maintaining" if device.status_warming == 1 else "idle"


def _get_effective_power(device: RointeDevice) -> float:
    """Estimate power from the device-reported heating state.

    This is the rated power while the element is on, not a measurement.
    """
    if device.energy_data and device.energy_data.effective_power > 0:
        return device.energy_data.effective_power
    return device.nominal_effective_power if device.heating else 0


def _get_schedule_status(device: RointeDevice) -> str | None:
    """Return the level the schedule runs at; frost protection reads "off"."""
    level = device.level
    if level is None:
        return None
    return "off" if level is Level.ICE else level.value


SENSOR_DESCRIPTIONS: tuple[RointeSensorEntityDescription, ...] = (
    # Current room temperature sensor (probe value).
    RointeSensorEntityDescription(
        key="current_temperature",
        name="Current Temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda radiator: radiator.temp_probe,
    ),
    # Surface temperature
    RointeSensorEntityDescription(
        key="surface_temperature",
        name="Surface Temperature",
        icon="mdi:radiator",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda radiator: radiator.temp_surface if radiator.temp_surface > 0 else None,
        supported_fn=lambda radiator: radiator.profile.surface_probe,
    ),
    # Floor temperature (if floor probe available)
    RointeSensorEntityDescription(
        key="floor_temperature",
        name="Floor Temperature",
        icon="mdi:floor-plan",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda radiator: radiator.temp_floor,
        supported_fn=lambda radiator: radiator.profile.floor_probe
        or radiator.has_floor_probe,
    ),
    # Target temperature
    RointeSensorEntityDescription(
        key="target_temperature",
        name="Target Temperature",
        icon="mdi:thermometer-check",
        device_class=SensorDeviceClass.TEMPERATURE,
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda radiator: radiator.target_temperature,
    ),
    # Energy usage in kWh (for Energy Dashboard)
    RointeSensorEntityDescription(
        key="energy",
        name="Energy",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda radiator: radiator.energy_data.kwh
        if radiator.energy_data
        else None,
    ),
    # Effective power usage in W
    RointeSensorEntityDescription(
        key="power",
        name="Effective Power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda radiator: _get_effective_power(radiator),
        supported_fn=lambda radiator: radiator.profile.reports_heating,
    ),
    # Nominal power
    RointeSensorEntityDescription(
        key="nominal_power",
        name="Nominal Power",
        icon="mdi:flash",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda radiator: radiator.nominal_power,
    ),
    # Heating status (idle/maintaining/heating)
    RointeSensorEntityDescription(
        key="heating_status",
        name="Heating Status",
        icon="mdi:fire",
        device_class=SensorDeviceClass.ENUM,
        options=["off", "idle", "maintaining", "heating"],
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda radiator: _get_heating_status(radiator),
        supported_fn=lambda radiator: radiator.profile.reports_heating,
    ),
    # Schedule status (comfort/eco/off)
    RointeSensorEntityDescription(
        key="schedule_status",
        name="Schedule Status",
        icon="mdi:calendar-clock",
        device_class=SensorDeviceClass.ENUM,
        options=["comfort", "eco", "off"],
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda radiator: _get_schedule_status(radiator),
        available_fn=lambda radiator: radiator.mode == "auto",
    ),
    # WiFi signal strength
    RointeSensorEntityDescription(
        key="wifi_signal",
        name="WiFi Signal",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda radiator: radiator.wifi_signal if radiator.wifi_signal != 0 else None,
        attributes_fn=lambda radiator: {"ssid": radiator.wifi_ssid} if radiator.wifi_ssid else None,
    ),
    # Max power timer, shown as the climate boost preset
    RointeSensorEntityDescription(
        key="boost_end",
        name="Boost End",
        icon="mdi:timer-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda radiator: datetime.fromtimestamp(radiator.timer_time, UTC)
        if radiator.timer_mode and radiator.timer_time
        else None,
        supported_fn=lambda radiator: "timer_mode" in radiator.raw_data,
    ),
    # Firmware version
    RointeSensorEntityDescription(
        key="firmware_version",
        name="Firmware Version",
        icon="mdi:chip",
        entity_category=EntityCategory.DIAGNOSTIC,
        # Already shown on the device page.
        entity_registry_enabled_default=False,
        value_fn=lambda radiator: radiator.firmware_version,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RointeConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Rointe sensors from a config entry."""
    coordinator = entry.runtime_data
    async_add_described_entities(
        coordinator, async_add_entities, RointeSensor, SENSOR_DESCRIPTIONS
    )


class RointeSensor(RointeEntity, SensorEntity):
    """Representation of a Rointe sensor."""

    entity_description: RointeSensorEntityDescription

    @property
    def native_value(self) -> StateType | datetime:
        """Return the sensor value."""
        return self.entity_description.value_fn(self.device)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra state attributes."""
        if self.entity_description.attributes_fn is None:
            return None
        return self.entity_description.attributes_fn(self.device)
