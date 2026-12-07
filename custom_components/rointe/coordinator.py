"""Provides the Rointe DataUpdateCoordinator."""

from __future__ import annotations

from datetime import timedelta

from .rointesdk.device import RointeDevice

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, LOGGER
from .device_manager import RointeDeviceManager

ROINTE_API_REFRESH_INTERVAL = timedelta(seconds=15)
# With pushed updates, polling only refreshes energy and catches missed pushes.
ROINTE_PUSH_REFRESH_INTERVAL = timedelta(seconds=60)


class RointeDataUpdateCoordinator(DataUpdateCoordinator[dict[str, RointeDevice]]):
    """Rointe data coordinator. Its data holds every readable device by id."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: RointeConfigEntry,
        device_manager: RointeDeviceManager,
    ) -> None:
        """Initialize Rointe data updater."""
        self.device_manager = device_manager
        device_manager.on_change = self.async_update_listeners

        super().__init__(
            hass,
            LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=ROINTE_PUSH_REFRESH_INTERVAL
            if device_manager.rointe_api.use_nexa_ws
            else ROINTE_API_REFRESH_INTERVAL,
        )

    @property
    def devices(self) -> dict[str, RointeDevice]:
        """Return the current devices by id."""
        return self.data or {}

    @property
    def rointe_api(self):
        """Return the Rointe API instance."""
        return self.device_manager.rointe_api

    async def _async_update_data(self) -> dict[str, RointeDevice]:
        """Fetch data from API."""

        devices = await self.device_manager.update()
        if devices is None:
            if self.rointe_api.credentials_rejected:
                raise ConfigEntryAuthFailed("Rointe rejected the email or password")
            raise UpdateFailed("Unable to read the installation's devices")

        for device in devices.values():
            device_update_info(self.hass, self.config_entry.entry_id, device)

        await self.device_manager.async_subscribe()

        return devices


type RointeConfigEntry = ConfigEntry[RointeDataUpdateCoordinator]


@callback
def device_update_info(
    hass: HomeAssistant, config_entry_id: str, rointe_device: RointeDevice
) -> None:
    """Update device registry info."""

    dev_registry = dr.async_get(hass)

    if device := dev_registry.async_get_device_by_identifier(
        (DOMAIN, rointe_device.id), config_entry_id
    ):
        dev_registry.async_update_device(
            device.id, sw_version=rointe_device.firmware_version
        )
