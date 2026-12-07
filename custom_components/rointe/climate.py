"""Support for Rointe Climate."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    PRESET_BOOST,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import RointeDataUpdateCoordinator
from .entity import RointeEntity, RointeEntityDescription, async_add_device_entities
from .rointesdk.device import RointeDevice
from .rointesdk.model import Level

AVAILABLE_HVAC_MODES: list[HVACMode] = [HVACMode.OFF, HVACMode.HEAT, HVACMode.AUTO]
# Home Assistant's eco and comfort presets share the device level names.
LEVEL_PRESETS: list[str] = [Level.ECO.value, Level.COMFORT.value, Level.ICE.value]

# The Rointe app runs max power mode for an hour.
BOOST_MINUTES = 60

RADIATOR_TEMP_STEP = 0.5
RADIATOR_TEMP_MIN = 7.0
RADIATOR_TEMP_MAX = 40.0

CLIMATE_DESCRIPTION = RointeEntityDescription(key="climate", name=None)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up the radiator climate entity from the config entry."""
    coordinator: RointeDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_device_entities(
        coordinator,
        async_add_entities,
        lambda device: [RointeHaClimate(coordinator, device)],
    )


class RointeHaClimate(RointeEntity, ClimateEntity):
    """Climate entity."""

    _attr_icon = "mdi:radiator"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    # Turning on uses Home Assistant's default: heat (manual) at the comfort
    # temperature. Off forgets the schedule mode, so there is none to restore.
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_target_temperature_step = RADIATOR_TEMP_STEP
    _attr_hvac_modes = AVAILABLE_HVAC_MODES

    def __init__(
        self, coordinator: RointeDataUpdateCoordinator, device: RointeDevice
    ) -> None:
        """Init the Climate entity."""
        super().__init__(coordinator, device, CLIMATE_DESCRIPTION)
        self._attr_unique_id = device.id
        self._attr_preset_modes = list(LEVEL_PRESETS)
        if "timer_mode" in device.raw_data:
            self._attr_preset_modes.append(PRESET_BOOST)

    @property
    def native_target_temperature(self) -> float | None:
        """Return the temperature the device heats to, or None while off."""
        return self.device.target_temperature

    @property
    def native_current_temperature(self) -> float:
        """Return the reading the device regulates on (air or floor probe)."""
        return self.device.room_temperature

    @property
    def min_temp(self) -> float:
        """Minimum selectable temperature."""
        limits = self.device.setpoint_limits
        return limits[0] if limits else RADIATOR_TEMP_MIN

    @property
    def max_temp(self) -> float:
        """Max selectable temperature."""
        limits = self.device.setpoint_limits
        return limits[1] if limits else RADIATOR_TEMP_MAX

    @property
    def hvac_mode(self) -> HVACMode:
        """Return the current HVAC mode."""
        if not self.device.power:
            return HVACMode.OFF
        if self.device.mode == "auto":
            return HVACMode.AUTO
        return HVACMode.HEAT

    @property
    def hvac_action(self) -> HVACAction | None:
        """Return the current HVAC action, or None if the device cannot tell."""
        if not self.device.power:
            return HVACAction.OFF
        if (heating := self.device.heating) is None:
            return None
        return HVACAction.HEATING if heating else HVACAction.IDLE

    @property
    def preset_mode(self) -> str | None:
        """Return boost while the timer runs, otherwise the device level."""
        if self.device.timer_mode:
            return PRESET_BOOST
        level = self.device.level
        return level.value if level is not None else None

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Hold a temperature in manual mode."""
        if kwargs.get(ATTR_HVAC_MODE, HVACMode.HEAT) != HVACMode.HEAT:
            # Off ignores the setpoint and the schedule sets its own.
            raise ServiceValidationError(
                "A Rointe device holds a temperature only in heat mode"
            )
        await self.device_manager.async_set_temperature(
            self.device, kwargs[ATTR_TEMPERATURE]
        )

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set new target hvac mode."""
        await self.device_manager.async_set_hvac_mode(self.device, hvac_mode.value)

    async def async_activate_boost(
        self, duration: int, temperature: float | None = None
    ) -> None:
        """Run the max power timer (the activate_boost service)."""
        await self.device_manager.async_start_boost(self.device, duration, temperature)

    async def async_deactivate_boost(self) -> None:
        """Stop the max power timer (the deactivate_boost service)."""
        await self.device_manager.async_cancel_boost(self.device)

    async def async_set_schedule(self, schedule: dict[str, str]) -> None:
        """Write the weekly schedule (the set_schedule service)."""
        await self.device_manager.async_write_settings(
            self.device, {"schedule": schedule}
        )

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Run boost, or hold a level's temperature in manual mode."""
        if preset_mode == PRESET_BOOST:
            await self.device_manager.async_start_boost(self.device, BOOST_MINUTES)
        else:
            await self.device_manager.async_set_level(self.device, Level(preset_mode))
