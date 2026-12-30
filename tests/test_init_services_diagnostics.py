"""Runtime initialization, user actions, privacy, and cleanup tests."""

import json
from dataclasses import replace

import probatio as vol
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
    ServiceValidationError,
)
from homeassistant.helpers.storage import Store
from pytest_homeassistant.common import MockConfigEntry

from custom_components.watercryst import async_setup_entry
from custom_components.watercryst.api import (
    ApiDisabledError,
    AuthenticationError,
    CommunicationError,
    RateLimitError,
)
from custom_components.watercryst.const import DOMAIN
from custom_components.watercryst.coordinator import store_key
from custom_components.watercryst.diagnostics import async_get_config_entry_diagnostics


@pytest.mark.parametrize(
    "error,expected",
    [
        (AuthenticationError(), ConfigEntryAuthFailed),
        (ApiDisabledError(), ConfigEntryError),
        (CommunicationError(), ConfigEntryNotReady),
        (RateLimitError(987), ConfigEntryNotReady),
    ],
)
async def test_initial_metadata_failure(
    hass, mock_client, config_entry, error, expected
):
    config_entry.add_to_hass(hass)
    mock_client.get_device_info.side_effect = error
    with pytest.raises(expected) as caught:
        await async_setup_entry(hass, config_entry)
    if isinstance(error, RateLimitError):
        assert caught.value.retry_after == 987
    mock_client.get_state.assert_not_awaited()


async def test_initial_metadata_wrong_device(hass, mock_client, config_entry):
    config_entry.add_to_hass(hass)
    mock_client.get_device_info.return_value = replace(
        mock_client.get_device_info.return_value, biocat_serial="OTHER"
    )
    with pytest.raises(ConfigEntryAuthFailed):
        await async_setup_entry(hass, config_entry)


async def test_existing_entry_with_unsupported_firmware(
    hass, mock_client, config_entry
):
    config_entry.add_to_hass(hass)
    mock_client.get_device_info.return_value = replace(
        mock_client.get_device_info.return_value, current_firmware_version="V01.02.99"
    )
    with pytest.raises(ConfigEntryError):
        await async_setup_entry(hass, config_entry)


async def setup(hass, entry):
    if hass.config_entries.async_get_entry(entry.entry_id) is None:
        entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_pause_and_statistics_services(hass, mock_client, config_entry):
    await setup(hass, config_entry)
    await hass.services.async_call(
        DOMAIN,
        "pause_leakage_protection",
        {"config_entry_id": config_entry.entry_id, "minutes": 4320},
        blocking=True,
    )
    mock_client.pause_leakage_protection.assert_awaited_once_with(minutes=4320)
    result = await hass.services.async_call(
        DOMAIN,
        "get_daily_statistics",
        {"config_entry_id": config_entry.entry_id},
        blocking=True,
        return_response=True,
    )
    assert result == {
        "entries": [{"date": "2026-12-09T00:00:00+00:00", "consumption": 113.45}],
        "unit_of_measurement": "L",
    }


@pytest.mark.parametrize("duration", [0, -1, 4321, True, 1.5, "60"])
async def test_pause_service_rejects_bad_durations(
    hass, mock_client, config_entry, duration
):
    await setup(hass, config_entry)
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            DOMAIN,
            "pause_leakage_protection",
            {"config_entry_id": config_entry.entry_id, "minutes": duration},
            blocking=True,
        )
    mock_client.pause_leakage_protection.assert_not_awaited()


async def test_services_reject_missing_foreign_and_unloaded_entries(
    hass, mock_client, config_entry
):
    await setup(hass, config_entry)
    foreign = MockConfigEntry(domain="unrelated")
    foreign.add_to_hass(hass)
    for entry_id in ["missing", foreign.entry_id]:
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                DOMAIN,
                "get_daily_statistics",
                {"config_entry_id": entry_id},
                blocking=True,
                return_response=True,
            )
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.NOT_LOADED
    assert hass.services.has_service(DOMAIN, "get_daily_statistics")
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "get_daily_statistics",
            {"config_entry_id": config_entry.entry_id},
            blocking=True,
            return_response=True,
        )


async def test_diagnostics_redacts_credentials_and_excludes_household_data(
    hass, mock_client, config_entry
):
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry,
        options={
            "api_key": "second-secret",
            "state_interval": 60,
        },
    )
    await setup(hass, config_entry)
    result = await async_get_config_entry_diagnostics(hass, config_entry)
    dumped = json.dumps(result)
    for secret in [
        "test-api-key",
        "second-secret",
        "2026123456789123",
        "00:A2:AA:BB:CC:DD",
        "Unknown Event",
        "113.45",
        "532.34",
    ]:
        assert secret not in dumped
    assert result["options"]["state_interval"] == 60
    assert result["online"] is True


async def test_stored_duration_restores_and_remove_deletes_it(
    hass, mock_client, config_entry
):
    store = Store(hass, 1, store_key(config_entry.entry_id))
    await store.async_save({"pause_duration": 123})
    await setup(hass, config_entry)
    assert config_entry.runtime_data.pause_duration == 123
    mock_client.pause_leakage_protection.assert_not_awaited()
    assert await hass.config_entries.async_remove(config_entry.entry_id)
    assert await store.async_load() is None


@pytest.mark.parametrize("duration", [0, 5000, True, "30", None])
async def test_invalid_stored_duration_defaults_without_command(
    hass, mock_client, config_entry, duration
):
    await Store(hass, 1, store_key(config_entry.entry_id)).async_save(
        {"pause_duration": duration}
    )
    await setup(hass, config_entry)
    assert config_entry.runtime_data.pause_duration == 60
    mock_client.pause_leakage_protection.assert_not_awaited()
