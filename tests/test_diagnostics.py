"""Unit tests for custom_components.duux.diagnostics."""

from unittest.mock import MagicMock

import pytest

from custom_components.duux import const, diagnostics
from homeassistant.helpers.update_coordinator import UpdateFailed


async def test_diagnostics_redacts_sensitive_fields(fake_hass, devices_fixture):
    entry = MagicMock()
    entry.entry_id = "entry_1"
    api = MagicMock()
    api.get_devices.return_value = devices_fixture
    fake_hass.data[const.DOMAIN] = {"entry_1": {"api": api}}

    result = await diagnostics.async_get_config_entry_diagnostics(fake_hass, entry)

    assert len(result) == len(devices_fixture)
    for original, device in zip(devices_fixture, result):
        assert device["sensorTypeId"] == original["sensorTypeId"]
        assert device["online"] == original["online"]
        assert "deviceId" not in device
        assert "id" not in device
        assert "displayName" not in device
        assert "name" not in device
        assert "connectionUpdateDate" not in device


async def test_diagnostics_wraps_api_errors(fake_hass):
    entry = MagicMock()
    entry.entry_id = "entry_1"
    api = MagicMock()
    api.get_devices.side_effect = RuntimeError("boom")
    fake_hass.data[const.DOMAIN] = {"entry_1": {"api": api}}

    with pytest.raises(UpdateFailed):
        await diagnostics.async_get_config_entry_diagnostics(fake_hass, entry)


async def test_diagnostics_omit_unknown_and_nested_sensitive_fields(fake_hass):
    entry = MagicMock(entry_id="entry_1")
    api = MagicMock()
    api.get_devices.return_value = [{
        "sensorTypeId": 50,
        "online": True,
        "connectionType": "mqtt",
        "deviceId": "fixture-identifier",
        "email": "fixture@example.invalid",
        "sensorType": {"type": 51, "name": "private name", "token": "fixture"},
        "latestData": {"fullData": {
            "power": 1, "temp": 19, "sp": 21,
            "mode": {"token": "fixture"},
            "unknownFutureField": "fixture secret",
        }},
    }]
    fake_hass.data[const.DOMAIN] = {"entry_1": {"api": api}}

    assert await diagnostics.async_get_config_entry_diagnostics(fake_hass, entry) == [{
        "sensorTypeId": 50, "online": True, "connectionType": "mqtt",
        "sensorType": {"type": 51},
        "latestData": {"fullData": {"power": 1, "temp": 19, "sp": 21}},
    }]
