"""Fixtures use typed API data and the real Home Assistant test runtime."""

import json
from collections.abc import Generator
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.const import CONF_API_KEY
from pytest_homeassistant.common import MockConfigEntry

from custom_components.watercryst.api import WatercrystClient
from custom_components.watercryst.const import DOMAIN
from custom_components.watercryst.models import (
    DeviceInfo,
    Measurements,
    State,
    Statistics,
)


@pytest.fixture
def mock_client() -> Generator[AsyncMock]:
    """The transport is mocked; setup and entity behavior are real HA code."""
    fixture_path = Path(__file__).parent / "fixtures"
    client = AsyncMock(spec=WatercrystClient)
    client.get_device_info.return_value = DeviceInfo.from_dict(
        json.loads((fixture_path / "device_info.json").read_text())
    )
    client.get_state.return_value = State.from_dict(
        json.loads((fixture_path / "state.json").read_text())
    )
    client.get_measurements.return_value = Measurements.from_dict(
        json.loads((fixture_path / "measurements.json").read_text())
    )
    client.get_todays_consumption.return_value = 31.11
    client.get_total_consumption.return_value = 532.34
    client.get_daily_statistics.return_value = Statistics.from_dict(
        {
            "type": "statistics",
            "entries": [{"consumption": 113.45, "date": "2026-12-09T00:00:00Z"}],
        }
    )
    client.requests_in_window = 0
    client.retry_after = 0.0
    with (
        patch("custom_components.watercryst.get_async_client"),
        patch("custom_components.watercryst.config_flow.get_async_client"),
        patch("custom_components.watercryst.WatercrystClient", return_value=client),
        patch(
            "custom_components.watercryst.config_flow.WatercrystClient",
            return_value=client,
        ),
    ):
        yield client


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """Keep the pre-Marketplace entry version and identity."""
    return MockConfigEntry(
        domain=DOMAIN,
        version=1,
        unique_id="2026123456789123",
        title="HA Device",
        data={CONF_API_KEY: "test-api-key"},
    )
