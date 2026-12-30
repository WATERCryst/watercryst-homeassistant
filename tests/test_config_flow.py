"""Exercise the real Home Assistant setup, reauthentication, and options flows."""

from dataclasses import replace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.const import CONF_API_KEY
from homeassistant.data_entry_flow import FlowResultType, InvalidData

from custom_components.watercryst.api import (
    ApiDisabledError,
    AuthenticationError,
    CommunicationError,
    InvalidResponseError,
    RateLimitError,
)
from custom_components.watercryst.config_flow import supports_current_api
from custom_components.watercryst.const import (
    CONF_CONSUMPTION_INTERVAL,
    CONF_MEASUREMENT_INTERVAL,
    CONF_STATE_INTERVAL,
    DOMAIN,
)
from custom_components.watercryst.models import DeviceInfo

DEFAULT_OPTIONS = {
    CONF_STATE_INTERVAL: 30,
    CONF_MEASUREMENT_INTERVAL: 60,
    CONF_CONSUMPTION_INTERVAL: 300,
}


async def test_user_flow_creates_stable_identity(hass, mock_client) -> None:
    """The serial remains the identity; a key is never used as entity identity."""
    with patch(
        "custom_components.watercryst.async_setup_entry", new_callable=AsyncMock
    ) as setup:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "user"
        assert result["errors"] == {}
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: "  a-new-key  "}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "HA Device"
    assert result["data"] == {CONF_API_KEY: "a-new-key"}
    assert result["result"].unique_id == "2026123456789123"
    assert result["result"].version == 1
    mock_client.get_device_info.assert_awaited_once()
    setup.assert_awaited_once()
    mock_client.open_water_supply.assert_not_awaited()
    mock_client.enable_absence.assert_not_awaited()


async def test_user_flow_name_falls_back_to_serial(hass, mock_client) -> None:
    mock_client.get_device_info.return_value = replace(
        mock_client.get_device_info.return_value, name=None
    )
    with patch(
        "custom_components.watercryst.async_setup_entry", new_callable=AsyncMock
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data={CONF_API_KEY: "key"}
        )
        await hass.async_block_till_done()
    assert result["title"] == "2026123456789123"


async def test_duplicate_serial_does_not_create_entry(
    hass, mock_client, config_entry
) -> None:
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={CONF_API_KEY: "second-key-same-device"},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    assert config_entry.data[CONF_API_KEY] == "test-api-key"


async def test_setup_validation_does_not_require_device_online(
    hass, mock_client
) -> None:
    """Metadata can identify a sleeping/offline device without commanding it."""
    mock_client.get_state.side_effect = AssertionError(
        "Flow must not require live device data"
    )
    with patch(
        "custom_components.watercryst.async_setup_entry", new_callable=AsyncMock
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data={CONF_API_KEY: "key"}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    mock_client.get_state.assert_not_awaited()


@pytest.mark.parametrize(
    ("exception", "error"),
    [
        (AuthenticationError("safe"), "invalid_auth"),
        (ApiDisabledError("safe"), "api_disabled"),
        (RateLimitError(60), "rate_limited"),
        (CommunicationError("safe"), "cannot_connect"),
        (InvalidResponseError("safe"), "cannot_connect"),
    ],
)
async def test_validation_errors_can_be_corrected(
    hass, mock_client, exception, error
) -> None:
    mock_client.get_device_info.side_effect = exception
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data={CONF_API_KEY: "bad-key"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    assert not hass.config_entries.async_entries(DOMAIN)
    mock_client.get_device_info.side_effect = None
    with patch(
        "custom_components.watercryst.async_setup_entry", new_callable=AsyncMock
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: "corrected-key"}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize("key", ["", " ", "\t\n"])
async def test_blank_key_is_rejected_without_cloud_call(hass, mock_client, key) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data={CONF_API_KEY: key}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    mock_client.get_device_info.assert_not_awaited()


@pytest.mark.parametrize(
    ("series", "firmware", "supported"),
    [
        ("KLS-C", "v01.03.00", False),
        ("KLS 3000-C", "v01.03.01", True),
        ("KS-C", "v01.03.00", False),
        ("KS 3000-C", "V01.03.01", True),
        ("LS-C", "v01.00.07", False),
        ("LS 3000-C", "V01.00.08", True),
        ("KLS-C", "v02.00.00", True),
        ("LS-C", "v01.01.00", True),
        ("future product", "0.1.0", True),
        ("KLS-C", None, True),
        ("KLS-C", "unavailable", True),
    ],
)
def test_firmware_boundaries(series, firmware, supported) -> None:
    device = DeviceInfo("BSN", series=series, current_firmware_version=firmware)
    assert supports_current_api(device) is supported


@pytest.mark.parametrize(
    ("series", "firmware"),
    [("KLS-C", "v01.03.00"), ("KS-C", "v01.02.99"), ("LS-C", "v01.00.07")],
)
async def test_legacy_firmware_is_explained_in_setup(
    hass, mock_client, series, firmware
) -> None:
    mock_client.get_device_info.return_value = replace(
        mock_client.get_device_info.return_value,
        series=series,
        current_firmware_version=firmware,
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data={CONF_API_KEY: "key"}
    )
    assert result["errors"] == {"base": "unsupported_firmware"}
    assert not hass.config_entries.async_entries(DOMAIN)


@pytest.mark.parametrize(
    ("source", "step", "reason"),
    [
        (SOURCE_REAUTH, "reauth_confirm", "reauth_successful"),
        (SOURCE_RECONFIGURE, "reconfigure", "reconfigure_successful"),
    ],
)
async def test_key_rotation_keeps_entry_identity(
    hass, mock_client, config_entry, source, step, reason
) -> None:
    config_entry.add_to_hass(hass)
    entry_id = config_entry.entry_id
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": source, "entry_id": entry_id},
            data=config_entry.data if source == SOURCE_REAUTH else None,
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == step
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: "  replacement-key  "}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason
    assert config_entry.entry_id == entry_id
    assert config_entry.unique_id == "2026123456789123"
    assert config_entry.data[CONF_API_KEY] == "replacement-key"
    reload.assert_called_once_with(entry_id)


@pytest.mark.parametrize("source", [SOURCE_REAUTH, SOURCE_RECONFIGURE])
async def test_rotating_key_to_another_device_is_refused(
    hass, mock_client, config_entry, source
) -> None:
    config_entry.add_to_hass(hass)
    mock_client.get_device_info.return_value = replace(
        mock_client.get_device_info.return_value, biocat_serial="DIFFERENT-BSN"
    )
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": source, "entry_id": config_entry.entry_id},
            data=config_entry.data if source == SOURCE_REAUTH else None,
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: "other-device-key"}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_device"
    assert config_entry.data[CONF_API_KEY] == "test-api-key"
    reload.assert_not_called()


async def test_reauth_failure_keeps_original_key(
    hass, mock_client, config_entry
) -> None:
    config_entry.add_to_hass(hass)
    mock_client.get_device_info.side_effect = AuthenticationError("safe")
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_REAUTH, "entry_id": config_entry.entry_id},
        data=config_entry.data,
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "bad"}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    assert config_entry.data[CONF_API_KEY] == "test-api-key"


async def test_options_change_intervals_without_device_commands(
    hass, mock_client, config_entry
) -> None:
    config_entry.add_to_hass(hass)
    values = {
        **DEFAULT_OPTIONS,
        CONF_STATE_INTERVAL: 45,
        CONF_MEASUREMENT_INTERVAL: 120,
        CONF_CONSUMPTION_INTERVAL: 600,
    }
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        result = await hass.config_entries.options.async_init(config_entry.entry_id)
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], values
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options == values
    assert config_entry.data[CONF_API_KEY] == "test-api-key"
    assert mock_client.mock_calls == []
    reload.assert_called_once_with(config_entry.entry_id)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        (CONF_STATE_INTERVAL, 29),
        (CONF_STATE_INTERVAL, 301),
        (CONF_MEASUREMENT_INTERVAL, 59),
        (CONF_MEASUREMENT_INTERVAL, 901),
        (CONF_CONSUMPTION_INTERVAL, 299),
        (CONF_CONSUMPTION_INTERVAL, 3601),
    ],
)
async def test_options_reject_intervals_outside_limits(
    hass, config_entry, key, value
) -> None:
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"], {**DEFAULT_OPTIONS, key: value}
        )
    assert config_entry.options == {}


@pytest.mark.parametrize("value", [float("nan"), 30.5])
async def test_options_reject_nonfinite_and_fractional_intervals(
    hass, config_entry, value
) -> None:
    """The NumberSelector alone accepts both; storing NaN breaks int() on reload."""
    config_entry.add_to_hass(hass)
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        result = await hass.config_entries.options.async_init(config_entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {**DEFAULT_OPTIONS, CONF_STATE_INTERVAL: value}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.FORM
    assert result["errors"]
    assert config_entry.options == {}
    reload.assert_not_called()


@pytest.mark.parametrize("value", [float("inf"), -float("inf")])
async def test_options_reject_infinite_intervals(hass, config_entry, value) -> None:
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"], {**DEFAULT_OPTIONS, CONF_STATE_INTERVAL: value}
        )
    assert config_entry.options == {}
