"""Rejected credentials and re-authentication."""

from __future__ import annotations

import threading
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from custom_components.rointe.const import CONF_PASSWORD, DOMAIN
from custom_components.rointe.rointesdk import rointe_api
from custom_components.rointe.rointesdk.rointe_api import (
    CREDENTIALS_REJECTED,
    RointeAPI,
)

from .conftest import FakeResponse, async_add_entry
from .helpers import RADIATOR_V2, state

NEXA_REJECTED = FakeResponse({"data": {"message": "Incorrect username or password"}}, 418)
# Nexa also answers 418 when it rate limits.
NEXA_RATE_LIMITED = FakeResponse({"data": {"message": "Too many requests"}}, 418)
FIREBASE_UNKNOWN_EMAIL = FakeResponse({"error": {"code": 400, "message": "EMAIL_NOT_FOUND"}}, 400)


def _reauth_flows(hass, entry):
    return list(entry.async_get_active_flows(hass, {config_entries.SOURCE_REAUTH}))


async def test_rejected_login_asks_for_the_password(hass, cloud):
    cloud.login_error = CREDENTIALS_REJECTED
    entry = await async_add_entry(hass)
    assert entry.state is config_entries.ConfigEntryState.SETUP_ERROR
    [flow] = _reauth_flows(hass, entry)
    assert flow["step_id"] == "reauth_confirm"

    # A password Rointe still rejects keeps the form open.
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_PASSWORD: "still-wrong"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    cloud.login_error = None
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_PASSWORD: "new-secret"}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_PASSWORD] == "new-secret"
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert state(hass, "climate", RADIATOR_V2).state == "auto"


async def test_unreachable_cloud_retries_without_asking(hass, cloud):
    cloud.login_error = "Network error"
    entry = await async_add_entry(hass)
    assert entry.state is config_entries.ConfigEntryState.SETUP_RETRY
    assert not _reauth_flows(hass, entry)


async def test_credentials_rejected_later_ask_for_the_password(hass, integration, cloud):
    coordinator = hass.data[DOMAIN][integration.entry_id]
    coordinator.rointe_api.auth_token = None
    cloud.login_error = CREDENTIALS_REJECTED
    with patch.object(RointeAPI, "_refresh_token", lambda _api: False):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    assert _reauth_flows(hass, integration)


async def test_reauth_of_a_loaded_entry_reloads_it_once(hass, integration, cloud):
    integration.async_start_reauth(hass)
    await hass.async_block_till_done()
    [flow] = _reauth_flows(hass, integration)
    reload = hass.config_entries.async_reload
    with patch.object(
        hass.config_entries, "async_reload", wraps=reload
    ) as reloads:
        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {CONF_PASSWORD: "new-secret"}
        )
        await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert reloads.call_count == 1
    assert integration.state is config_entries.ConfigEntryState.LOADED


async def test_recovered_authentication_clears_a_rejection(hass, integration, cloud):
    # A rejected re-login followed by a working token refresh: a later outage
    # retries instead of asking for the password.
    coordinator = hass.data[DOMAIN][integration.entry_id]
    api = coordinator.rointe_api
    api.auth_token = None
    cloud.login_error = CREDENTIALS_REJECTED
    with patch.object(RointeAPI, "_refresh_token", lambda _api: False):
        assert not await hass.async_add_executor_job(api._ensure_valid_auth)
    assert api.credentials_rejected

    def refresh(_api):
        _api.auth_token = "token"
        return True

    with patch.object(RointeAPI, "_refresh_token", refresh):
        assert await hass.async_add_executor_job(api._ensure_valid_auth)
    cloud.installation = None
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert not _reauth_flows(hass, integration)
    assert integration.state is config_entries.ConfigEntryState.LOADED


def test_concurrent_calls_share_one_login(cloud):
    # Logins clear the shared credentials when they finish, so a second login
    # running alongside the first would send none.
    api = RointeAPI("user@example.com", "secret", api_type="nexa")
    assert api.initialize_authentication().success
    api.auth_token = None
    first_login_started = threading.Event()
    release_login = threading.Event()
    logins = []

    def login(_api):
        logins.append((_api.username, _api.password))
        first_login_started.set()
        release_login.wait(5)
        return cloud.login()

    results = []
    with (
        patch.object(RointeAPI, "_refresh_token", lambda _api: False),
        patch.object(RointeAPI, "_login_user", login),
    ):
        threads = [
            threading.Thread(target=lambda: results.append(api._ensure_valid_auth()))
            for _ in range(2)
        ]
        threads[0].start()
        assert first_login_started.wait(5)
        threads[1].start()
        threads[1].join(0.2)
        release_login.set()
        for thread in threads:
            thread.join(5)
    assert results == [True, True]
    assert logins == [("user@example.com", "secret")]


@pytest.mark.parametrize(
    ("api_type", "legacy", "nexa", "rejected"),
    [
        ("nexa", None, NEXA_REJECTED, True),
        ("nexa", None, NEXA_RATE_LIMITED, False),
        ("rointe", FIREBASE_UNKNOWN_EMAIL, None, True),
        # Auto tries both clouds; neither knowing the account is a rejection.
        ("auto", FIREBASE_UNKNOWN_EMAIL, NEXA_REJECTED, True),
        ("auto", FIREBASE_UNKNOWN_EMAIL, NEXA_RATE_LIMITED, False),
    ],
)
def test_login_tells_rejected_credentials_apart(api_type, legacy, nexa, rejected):
    def post(url, *args, **kwargs):
        return nexa if url == rointe_api.NEXA_LOGIN_URL else legacy

    api = RointeAPI("user@example.com", "secret", api_type=api_type)
    with patch.object(rointe_api.requests, "post", post):
        assert not api.initialize_authentication().success
    assert api.credentials_rejected is rejected
