"""Test fixtures: a fake Nexa cloud behind the integration's transport calls."""

from __future__ import annotations

import copy
from datetime import datetime, timedelta
import json
import threading
from pathlib import Path
from typing import Any
from unittest.mock import patch

from types import MappingProxyType

import pytest
from homeassistant import bootstrap, config_entries, loader
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    category_registry as cr,
    device_registry as dr,
    entity,
    entity_registry as er,
    frame,
    floor_registry as fr,
    issue_registry as ir,
    label_registry as lr,
    translation,
)
from homeassistant.util.unit_system import METRIC_SYSTEM

from custom_components.rointe.const import (
    CONF_API_TYPE,
    CONF_INSTALLATION,
    CONF_PASSWORD,
    CONF_USERNAME,
    DOMAIN,
)
from custom_components.rointe.rointesdk import rointe_api
from custom_components.rointe.rointesdk.rointe_api import ApiResponse, RointeAPI

FIXTURES = Path(__file__).parent / "fixtures"
INSTALLATION_ID = "installation-1"

# serial -> (fixture, zone name, product type id used by the statistics)
DEVICES = {
    "SERIAL-RADIATOR-V2": ("radiator_v2", "Bedroom"),
    "SERIAL-RADIATOR-V3": ("radiator_v3", "Lounge"),
    "SERIAL-TOWEL-V2": ("towel_v2", "Bathroom"),
    "SERIAL-THERM-FLOOR": ("therm_v2_floor", "Bathroom"),
    "SERIAL-THERM-AIR": ("therm_v2_air", "Kitchen"),
}


def device_id(serial: str) -> str:
    """Return the cloud device id the fake installation uses for a serial."""
    return f"id-{serial.lower()}"


def load_payload(name: str) -> dict[str, Any]:
    """Return a device payload fixture: {"data": ..., "firmware": ...}."""
    return json.loads((FIXTURES / f"{name}.json").read_text())


class FakeResponse:
    """Minimal requests.Response stand-in."""

    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload)

    def json(self) -> Any:
        return self._payload


class FakeSocket:
    """Stands in for the Nexa WebSocket: field writes and subscriptions."""

    def __init__(self, on_set) -> None:
        self.callbacks: dict[str, Any] = {}
        self._on_set = on_set
        # Set to drop every write, as an unreachable cloud does.
        self.unreachable = False
        self.closed = False

    def request(self, action: str, body: dict[str, Any]) -> dict[str, Any] | None:
        if self.unreachable:
            return None
        if action == "p":
            self._on_set(body["p"], body["d"])
            return {"s": "ok"}
        return None

    def subscribe(self, path: str, callback) -> bool:
        self.callbacks[path] = callback
        return True

    def close(self) -> None:
        self.closed = True

    def invalidate_auth(self) -> None:
        pass


class FakeNexaCloud:
    """In-memory Nexa cloud: installation, device payloads and statistics."""

    def __init__(self) -> None:
        self.devices: dict[str, dict[str, Any]] = {}
        self.installation: dict[str, Any] = {
            "id": INSTALLATION_ID,
            "name": "Home",
            "zones": [],
        }
        for serial, (fixture, zone) in DEVICES.items():
            self.add_device(serial, fixture, zone)
        # Month-to-date statistics. Bathroom holds a towel rail (type 2) and an
        # underfloor thermostat (type 4); the type totals separate them.
        self.statistics: dict[str, Any] = {
            "energy": 100.0,
            "cost": 20.0,
            "zones": [
                {"id": "zone-bedroom", "cost": 2.0},
                {"id": "zone-lounge", "cost": 6.0},
                {"id": "zone-bathroom", "cost": 5.0},
                {"id": "zone-kitchen", "cost": 7.0},
            ],
            "types": [
                {"id": 1, "cost": 8.0},
                {"id": 2, "cost": 4.0},
                {"id": 4, "cost": 8.0},
            ],
        }
        # (serial, fields) for each write, as stored.
        self.writes: list[tuple[str, dict[str, Any]]] = []
        # Set to an Event to hold statistics responses until it is set.
        self.statistics_gate: threading.Event | None = None
        self._pending: dict[str, dict[str, Any]] = {}
        self.socket = FakeSocket(self._set)

    def add_device(self, serial: str, fixture: str, zone: str) -> None:
        """Install a device from a payload fixture in a zone."""
        payload = load_payload(fixture)
        self.devices[serial] = payload
        zones = self.installation["zones"]
        zone_id = f"zone-{zone.lower()}"
        if not any(z["id"] == zone_id for z in zones):
            zones.append({"id": zone_id, "name": zone, "devices": []})
        next(z for z in zones if z["id"] == zone_id)["devices"].append(
            {
                "id": device_id(serial),
                "name": payload["data"]["name"],
                "serialNumber": serial,
            }
        )

    def data(self, serial: str) -> dict[str, Any]:
        """Return the stored data block of a device."""
        return self.devices[serial]["data"]

    # Transport calls the integration makes.

    def login(self) -> ApiResponse:
        return ApiResponse(
            True,
            {
                "auth_token": "token",
                "refresh_token": "refresh",
                "expires": datetime.now() + timedelta(days=1),
                "local_id": "user-1",
                "nexa_token": "nexa-token",
                "use_nexa_ws": True,
                "firebase_ws_url": "wss://fake",
            },
            None,
        )

    def authenticated_get(self, url: str, *args, **kwargs):
        if url == rointe_api.NEXA_INSTALLATIONS_URL and self.installation is not None:
            return FakeResponse({"data": [copy.deepcopy(self.installation)]}), None
        return FakeResponse({"message": "Not Found"}, 418), None

    def http_get(self, url: str, *args, **kwargs) -> FakeResponse:
        if url == rointe_api.NEXA_STATISTICS_URL:
            if self.statistics_gate is not None:
                self.statistics_gate.wait(5)
            return FakeResponse({"data": copy.deepcopy(self.statistics)})
        return FakeResponse({}, 404)

    def read(self, path: str, _retry: bool = True) -> Any:
        parts = path.strip("/").split("/")
        if len(parts) >= 2 and parts[0] == "devices" and parts[1] in self.devices:
            payload = self.devices[parts[1]]
            if len(parts) == 2:
                return copy.deepcopy(payload)
            if parts[2] in payload:
                return copy.deepcopy(payload[parts[2]])
        return None

    def _set(self, path: str, value: Any) -> None:
        """Store one field. The integration ends each write with a sync time."""
        _, serial, _, field = path.strip("/").split("/")
        if field == "last_sync_datetime_app":
            self.writes.append((serial, self._pending.pop(serial, {})))
            return
        # Store a copy, as the cloud does: later changes there do not reach
        # the caller's value.
        self._pending.setdefault(serial, {})[field] = copy.deepcopy(value)
        self.data(serial)[field] = copy.deepcopy(value)

    def push_merge(self, serial: str, changes: dict[str, Any]) -> None:
        """Simulate a root merge push, whose keys may be nested paths."""
        for path, value in changes.items():
            node = self.data(serial)
            *parents, leaf = path.split("/")
            for part in parents:
                node = node.setdefault(part, {})
            node[leaf] = value
        callback = self.socket.callbacks[f"/devices/{serial}/data"]
        callback(f"/devices/{serial}/data", "", changes, True)

    def push(self, serial: str, rel_path: str, value: Any) -> None:
        """Simulate the device pushing a change to one field."""
        if rel_path:
            self.data(serial)[rel_path] = value
        callback = self.socket.callbacks[f"/devices/{serial}/data"]
        callback(f"/devices/{serial}/data", rel_path, value, False)


REPO = Path(__file__).parent.parent


@pytest.fixture
async def hass(tmp_path: Path):
    """Run a Home Assistant core with the integration as a custom component."""
    (tmp_path / "custom_components").mkdir()
    (tmp_path / "custom_components" / DOMAIN).symlink_to(
        REPO / "custom_components" / DOMAIN
    )
    hass = HomeAssistant(str(tmp_path))
    frame.async_setup(hass)
    hass.config.skip_pip = True
    hass.config.units = METRIC_SYSTEM
    await hass.config.async_set_time_zone("UTC")
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    hass.config_entries._initialized.set()
    entity.async_setup(hass)
    loader.async_setup(hass)
    hass.data[translation.TRANSLATION_FLATTEN_CACHE] = translation._TranslationCache(
        hass
    )
    dr.async_setup(hass)
    for registry in (ar, cr, dr, er, fr, ir, lr):
        await registry.async_load(hass)
    hass.data[bootstrap.DATA_REGISTRIES_LOADED] = None
    hass.set_state(CoreState.running)
    yield hass
    await hass.async_stop(force=True)


@pytest.fixture
def cloud() -> FakeNexaCloud:
    """Return the fake cloud the integration talks to."""
    fake = FakeNexaCloud()
    with (
        patch.object(RointeAPI, "_login_user", lambda _api: fake.login()),
        patch.object(
            RointeAPI,
            "_nexa_authenticated_get",
            lambda _api, *args, **kwargs: fake.authenticated_get(*args, **kwargs),
        ),
        patch.object(
            RointeAPI, "_read_via_websocket", lambda _api, *args: fake.read(*args)
        ),
        patch.object(rointe_api, "NexaWebSocket", lambda *_args: fake.socket),
        patch.object(rointe_api.requests, "get", fake.http_get),
    ):
        yield fake


async def async_setup_integration(hass: HomeAssistant) -> config_entries.ConfigEntry:
    """Add a config entry for the fake installation and set it up."""
    entry = config_entries.ConfigEntry(
        domain=DOMAIN,
        title="Home",
        data={
            CONF_USERNAME: "user@example.com",
            CONF_PASSWORD: "secret",
            CONF_INSTALLATION: INSTALLATION_ID,
            CONF_API_TYPE: "nexa",
        },
        options={},
        source=config_entries.SOURCE_USER,
        version=1,
        minor_version=1,
        unique_id=INSTALLATION_ID,
        discovery_keys=MappingProxyType({}),
        subentries_data=None,
    )
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    return entry


@pytest.fixture
async def integration(hass, cloud: FakeNexaCloud) -> config_entries.ConfigEntry:
    """Set up the integration against the fake cloud."""
    return await async_setup_integration(hass)
