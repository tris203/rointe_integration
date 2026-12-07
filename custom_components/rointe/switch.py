"""Switch platform for Rointe devices."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import RointeDataUpdateCoordinator
from .entity import RointeEntity, RointeEntityDescription, async_add_described_entities
from .rointesdk.device import RointeDevice


@dataclass(frozen=True, kw_only=True)
class RointeSwitchEntityDescription(RointeEntityDescription, SwitchEntityDescription):
    """Describes a Rointe switch entity."""

    value_fn: Callable[[RointeDevice], bool]
    # The device field the switch writes.
    field_name: str
    entity_category: EntityCategory | None = EntityCategory.CONFIG


SWITCH_DESCRIPTIONS: tuple[RointeSwitchEntityDescription, ...] = (
    RointeSwitchEntityDescription(
        key="window_detection",
        name="Window Detection",
        icon="mdi:window-open-variant",
        field_name="windows_open_mode",
        value_fn=lambda device: device.windows_open_mode,
    ),
    RointeSwitchEntityDescription(
        key="silence_mode",
        name="Silence Mode",
        icon="mdi:volume-off",
        field_name="silence_mode",
        value_fn=lambda device: device.silence_mode,
        # Only V3 firmware has silence mode.
        supported_fn=lambda device: "silence_mode" in device.raw_data,
    ),
    RointeSwitchEntityDescription(
        key="surface_temperature_limit",
        name="Surface Temperature Limit",
        icon="mdi:thermometer-alert",
        field_name="surface_probe_enabled",
        value_fn=lambda device: bool(device.raw_data.get("surface_probe_enabled")),
        supported_fn=lambda device: device.profile.surface_probe
        and "surface_probe_enabled" in device.raw_data,
    ),
    RointeSwitchEntityDescription(
        key="local_lock",
        name="Lock Local Controls",
        icon="mdi:lock",
        field_name="block_local",
        value_fn=lambda device: device.block_local,
    ),
    RointeSwitchEntityDescription(
        key="remote_lock",
        name="Lock Remote Controls",
        icon="mdi:lock-outline",
        field_name="block_remote",
        value_fn=lambda device: device.block_remote,
    ),
    RointeSwitchEntityDescription(
        key="presence_detection",
        name="Presence Detection",
        icon="mdi:motion-sensor",
        field_name="pir_mode",
        value_fn=lambda device: device.pir_mode,
        supported_fn=lambda device: device.raw_data.get("pir_mode") is not None,
    ),
    RointeSwitchEntityDescription(
        key="do_not_disturb",
        name="Do Not Disturb",
        icon="mdi:minus-circle",
        field_name="dont_disturb_mode",
        value_fn=lambda device: device.dont_disturb_mode,
    ),
    RointeSwitchEntityDescription(
        key="ice_mode",
        name="Frost Protection",
        icon="mdi:snowflake",
        field_name="ice_mode",
        value_fn=lambda device: device.ice_mode,
    ),
    RointeSwitchEntityDescription(
        key="user_mode",
        name="User Mode",
        icon="mdi:account-cog",
        field_name="user_mode",
        value_fn=lambda device: device.user_mode,
        supported_fn=lambda device: device.profile.user_mode,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Rointe switches from a config entry."""
    coordinator: RointeDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_described_entities(
        coordinator, async_add_entities, RointeSwitch, SWITCH_DESCRIPTIONS
    )


class RointeSwitch(RointeEntity, SwitchEntity):
    """Representation of a Rointe switch."""

    entity_description: RointeSwitchEntityDescription

    @property
    def is_on(self) -> bool | None:
        """Return true if the switch is on."""
        return self.entity_description.value_fn(self.device)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the switch on."""
        await self.device_manager.async_write_settings(
            self.device, {self.entity_description.field_name: True}
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the switch off."""
        await self.device_manager.async_write_settings(
            self.device, {self.entity_description.field_name: False}
        )
