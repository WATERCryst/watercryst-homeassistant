"""Exercise scheduling, partial outages, command safety and history caching."""

import asyncio
from dataclasses import replace
from unittest.mock import patch

import pytest
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    HomeAssistantError,
)
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.watercryst.api import (
    ApiDisabledError,
    AuthenticationError,
    CommunicationError,
    InvalidResponseError,
    RateLimitError,
    UnsupportedError,
)
from custom_components.watercryst.coordinator import WatercrystCoordinator


@pytest.fixture
async def coordinator(hass, config_entry, mock_client):
    config_entry.add_to_hass(hass)
    instance = WatercrystCoordinator(
        hass, config_entry, mock_client, mock_client.get_device_info.return_value
    )
    await instance.async_initialize()
    instance.async_set_updated_data(await instance._async_update_data())
    yield instance
    instance.async_stop()
    await instance.async_shutdown()


async def test_default_budget_and_endpoint_cadence(coordinator, mock_client):
    """The planned 51 reads/15 minutes are measured, not just documented."""
    mock_client.reset_mock()
    coordinator._last_metadata = 0
    coordinator._last_measurements = coordinator._last_consumption = float("-inf")
    for now in range(0, 900, 30):
        with patch(
            "custom_components.watercryst.coordinator.time.monotonic", return_value=now
        ):
            coordinator.data = await coordinator._async_update_data()
    assert mock_client.get_state.await_count == 30
    assert mock_client.get_measurements.await_count == 15
    assert mock_client.get_todays_consumption.await_count == 3
    assert mock_client.get_total_consumption.await_count == 3
    mock_client.get_device_info.assert_not_awaited()


@pytest.mark.parametrize(
    "error,expected",
    [
        (AuthenticationError(), ConfigEntryAuthFailed),
        (ApiDisabledError(), ConfigEntryError),
        (RateLimitError(321), UpdateFailed),
        (CommunicationError(), UpdateFailed),
        (InvalidResponseError(), UpdateFailed),
    ],
)
async def test_status_errors_map_to_ha(coordinator, mock_client, error, expected):
    mock_client.get_state.side_effect = error
    with pytest.raises(expected) as result:
        await coordinator._async_update_data()
    if isinstance(error, RateLimitError):
        assert result.value.retry_after == 321


@pytest.mark.parametrize(
    "method,flag",
    [
        ("get_measurements", "measurements_available"),
        ("get_todays_consumption", "daily_available"),
        ("get_total_consumption", "total_available"),
    ],
)
async def test_one_endpoint_outage_recovers_without_losing_others(
    coordinator, mock_client, method, flag
):
    coordinator._last_measurements = coordinator._last_consumption = float("-inf")
    getattr(mock_client, method).side_effect = ApiDisabledError()
    data = await coordinator._async_update_data()
    assert getattr(data, flag) is False
    for other in {"measurements_available", "daily_available", "total_available"} - {
        flag
    }:
        assert getattr(data, other) is True
    assert data.state.online
    assert method.removeprefix("get_") not in {"state"}
    getattr(mock_client, method).side_effect = None
    coordinator.data = data
    coordinator._last_measurements = coordinator._last_consumption = float("-inf")
    data = await coordinator._async_update_data()
    assert getattr(data, flag) is True


async def test_optional_auth_failure_starts_entry_reauth(coordinator, mock_client):
    coordinator._last_measurements = float("-inf")
    mock_client.get_measurements.side_effect = AuthenticationError()
    with pytest.raises(ConfigEntryAuthFailed):
        await coordinator._async_update_data()


async def test_offline_skips_reads_and_reconnect_refreshes_immediately(
    coordinator, mock_client
):
    mock_client.reset_mock()
    mock_client.get_state.return_value = replace(
        mock_client.get_state.return_value, online=False
    )
    coordinator.data = await coordinator._async_update_data()
    assert not coordinator.data.measurements_available
    mock_client.get_measurements.assert_not_awaited()
    mock_client.get_todays_consumption.assert_not_awaited()
    mock_client.get_state.return_value = replace(
        mock_client.get_state.return_value, online=True
    )
    coordinator.data = await coordinator._async_update_data()
    mock_client.get_measurements.assert_awaited_once()
    mock_client.get_todays_consumption.assert_awaited_once()


@pytest.mark.parametrize("method", ["get_state", "get_measurements"])
async def test_poll_cancellation_propagates(coordinator, mock_client, method):
    coordinator._last_measurements = float("-inf")
    getattr(mock_client, method).side_effect = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        await coordinator._async_update_data()


async def test_metadata_refresh_refuses_device_reassignment(coordinator, mock_client):
    coordinator._last_metadata = float("-inf")
    mock_client.get_device_info.return_value = replace(
        coordinator.device, biocat_serial="OTHER-DEVICE"
    )
    with pytest.raises(ConfigEntryAuthFailed) as error:
        await coordinator._async_update_data()
    assert error.value.translation_key == "wrong_device"


async def test_metadata_outage_preserves_current_device(coordinator, mock_client):
    coordinator._last_metadata = float("-inf")
    mock_client.get_device_info.side_effect = CommunicationError()
    data = await coordinator._async_update_data()
    assert data.device == coordinator.device
    assert data.measurements_available


@pytest.mark.parametrize(
    "error,key",
    [
        (AuthenticationError(), "invalid_auth"),
        (ApiDisabledError(), "api_disabled"),
        (RateLimitError(), "rate_limited"),
        (UnsupportedError(), "not_supported"),
        (CommunicationError(), "command_uncertain"),
    ],
)
async def test_command_error_never_replays(coordinator, mock_client, error, key):
    mock_client.close_water_supply.side_effect = error
    with patch.object(coordinator.entry, "async_start_reauth") as reauth:
        with pytest.raises(HomeAssistantError) as result:
            await coordinator.async_execute("close_water_supply")
        assert result.value.translation_key == key
        mock_client.close_water_supply.assert_awaited_once()
        assert reauth.called == isinstance(error, AuthenticationError)


async def test_rejects_unsupported_and_offline_commands(coordinator, mock_client):
    with pytest.raises(ValueError):
        await coordinator.async_execute("get_state")
    coordinator.device = replace(
        coordinator.device, has_leakage_protection_system=False
    )
    with pytest.raises(HomeAssistantError) as error:
        await coordinator.async_execute("open_water_supply")
    assert error.value.translation_key == "not_supported"
    coordinator.data = replace(
        coordinator.data, state=replace(coordinator.data.state, online=False)
    )
    with pytest.raises(HomeAssistantError) as error:
        await coordinator.async_execute("acknowledge_event")
    assert error.value.translation_key == "device_offline"
    mock_client.open_water_supply.assert_not_awaited()
    mock_client.acknowledge_event.assert_not_awaited()


async def test_commands_are_serialized_and_refresh_is_cancelled_on_unload(
    coordinator, mock_client
):
    entered = asyncio.Event()
    release = asyncio.Event()

    async def close():
        entered.set()
        await release.wait()

    mock_client.close_water_supply.side_effect = close
    task1 = asyncio.create_task(coordinator.async_execute("close_water_supply"))
    await entered.wait()
    task2 = asyncio.create_task(coordinator.async_execute("open_water_supply"))
    await asyncio.sleep(0)
    mock_client.open_water_supply.assert_not_awaited()
    release.set()
    await asyncio.gather(task1, task2)
    mock_client.open_water_supply.assert_awaited_once()
    assert coordinator.data.state.mode.id == "water_treatment"
    assert coordinator._refresh_cancel is not None
    coordinator.async_stop()
    assert coordinator._refresh_cancel is None


async def test_history_caches_within_the_query_window(coordinator, mock_client):
    first, second = await asyncio.gather(
        coordinator.async_get_daily_statistics(),
        coordinator.async_get_daily_statistics(),
    )
    assert first == second
    mock_client.get_daily_statistics.assert_awaited_once()


@pytest.mark.parametrize(
    "error,key",
    [
        (AuthenticationError(), "invalid_auth"),
        (CommunicationError(), "history_unavailable"),
    ],
)
async def test_history_error_mapping(coordinator, mock_client, error, key):
    mock_client.get_daily_statistics.side_effect = error
    with patch.object(coordinator.entry, "async_start_reauth"):
        with pytest.raises(HomeAssistantError) as caught:
            await coordinator.async_get_daily_statistics()
    assert caught.value.translation_key == key


async def test_history_unsupported_device(coordinator):
    coordinator.device = replace(coordinator.device, has_flow_rate_sensor=False)
    with pytest.raises(HomeAssistantError) as caught:
        await coordinator.async_get_daily_statistics()
    assert caught.value.translation_key == "not_supported"
