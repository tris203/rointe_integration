"""Rointe Connect writes, which patch the device data over REST."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from custom_components.rointe.rointesdk import rointe_api
from custom_components.rointe.rointesdk.device import RointeDevice
from custom_components.rointe.rointesdk.rointe_api import RointeAPI

from .conftest import load_payload


def _api_and_device() -> tuple[RointeAPI, RointeDevice]:
    api = RointeAPI("user", "secret", api_type="rointe")
    payload = load_payload("radiator_v2")
    payload["serialnumber"] = "SERIAL"
    payload["data"].update(mode="manual", power=True, status="none", temp=15)
    return api, RointeDevice("device-1", payload, None, None)


def test_heat_reports_the_fields_of_both_patches():
    api, device = _api_and_device()
    sent = []

    def patch_request(url, params=None, json=None):
        sent.append(dict(json))
        return MagicMock(status_code=200)

    with (
        patch.object(RointeAPI, "_ensure_valid_auth", lambda _api: True),
        patch.object(rointe_api.requests, "patch", patch_request),
    ):
        result = api.set_device_mode(device, "heat")

    assert result.success
    sent = [
        {key: value for key, value in body.items() if key != "last_sync_datetime_app"}
        for body in sent
    ]
    assert sent == [
        {"temp": device.comfort_temp},
        {"mode": "manual", "power": True, "status": "none"},
    ]
    assert result.data.values["temp"] == device.comfort_temp
    assert result.data.values["mode"] == "manual"


def test_a_failed_first_patch_stops_the_change():
    api, device = _api_and_device()
    with (
        patch.object(RointeAPI, "_ensure_valid_auth", lambda _api: True),
        patch.object(
            rointe_api.requests, "patch", lambda *a, **k: MagicMock(status_code=500)
        ),
    ):
        assert not api.set_device_mode(device, "heat").success
