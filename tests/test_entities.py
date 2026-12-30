"""Exercise the complete entity setup and public Home Assistant services."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.watercryst.api import CommunicationError
from custom_components.watercryst.const import DOMAIN
from custom_components.watercryst.models import Event, Measurements, Mode, State


async def setup(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Set up the real integration and its real entity platforms."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()


def entity_id(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    platform: str,
    key: str,
) -> str:
    """Resolve identity independently of translated/user-edited entity names."""
    found = er.async_get(hass).async_get_entity_id(
        platform, DOMAIN, f"{config_entry.unique_id}_{key}"
    )
    assert found is not None, (platform, key)
    return found


def state(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    platform: str,
    key: str,
):
    found = hass.states.get(entity_id(hass, config_entry, platform, key))
    assert found is not None
    return found


async def test_setup_preserves_serial_identity_and_consumption_statistics(
    hass: HomeAssistant, mock_client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    """The core PR's entity IDs and long-term statistics remain compatible."""
    mock_client.get_todays_consumption.return_value = 31.11
    mock_client.get_total_consumption.return_value = 532.34
    await setup(hass, config_entry)

    existing_keys = {
        "mode_id",
        "event_id",
        "event_category",
        "pause_leakage_protection_until",
        "ml_state",
        "water_temp",
        "pressure",
        "flow_rate",
        "todays_consumption",
        "total_consumption",
        "last_water_tap_volume",
        "last_water_tap_duration",
    }
    registry = er.async_get(hass)
    for key in existing_keys:
        registered = registry.async_get(entity_id(hass, config_entry, "sensor", key))
        assert registered.unique_id == f"{config_entry.unique_id}_{key}"

    device = dr.async_get(hass).async_get_device_by_identifier(
        identifier=(DOMAIN, config_entry.unique_id),
        config_entry_id=config_entry.entry_id,
    )
    assert device is not None
    assert device.manufacturer == "WATERCryst"
    assert device.serial_number == config_entry.unique_id
    assert device.model == mock_client.get_device_info.return_value.get_model_name()

    total = state(hass, config_entry, "sensor", "total_consumption")
    assert total.state == "532.34"
    assert total.attributes["state_class"] == "total_increasing"
    assert total.attributes["device_class"] == "water"
    assert total.attributes["unit_of_measurement"] == "L"
    assert state(hass, config_entry, "sensor", "todays_consumption").state == "31.11"
    assert state(hass, config_entry, "sensor", "mode_id").state == "water_treatment"
    assert state(hass, config_entry, "binary_sensor", "online").state == "on"
    assert len(er.async_entries_for_config_entry(registry, config_entry.entry_id)) == 25


@pytest.mark.parametrize(
    ("capability", "omitted"),
    [
        ("has_temperature_sensor", {("sensor", "water_temp")}),
        ("has_pressure_sensor", {("sensor", "pressure")}),
        (
            "has_flow_rate_sensor",
            {
                ("sensor", key)
                for key in (
                    "flow_rate",
                    "todays_consumption",
                    "total_consumption",
                    "last_water_tap_volume",
                    "last_water_tap_duration",
                )
            },
        ),
        (
            "has_leakage_protection_system",
            {
                ("sensor", "pause_leakage_protection_until"),
                ("sensor", "ml_state"),
                ("binary_sensor", "microleakage_detected"),
                ("binary_sensor", "leakage_protection_paused"),
                ("switch", "absence_mode"),
                ("valve", "water_supply"),
                ("number", "leakage_pause_duration"),
                ("button", "start_microleakage_measurement"),
                ("button", "resume_leakage_protection"),
                ("button", "pause_leakage_protection"),
            },
        ),
    ],
)
async def test_hardware_capabilities_hide_unsupported_entities(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
    capability: str,
    omitted: set[tuple[str, str]],
) -> None:
    """A model with fewer sensors or no shutoff never gets inoperable controls."""
    mock_client.get_device_info.return_value = replace(
        mock_client.get_device_info.return_value, **{capability: False}
    )
    await setup(hass, config_entry)
    registry = er.async_get(hass)
    for platform, key in omitted:
        assert (
            registry.async_get_entity_id(
                platform, DOMAIN, f"{config_entry.unique_id}_{key}"
            )
            is None
        )
    assert state(hass, config_entry, "sensor", "mode_id").state == "water_treatment"


@pytest.mark.parametrize(
    ("platform", "service", "key", "command"),
    [
        ("switch", "turn_on", "absence_mode", "enable_absence"),
        ("switch", "turn_off", "absence_mode", "disable_absence"),
        ("valve", "open_valve", "water_supply", "open_water_supply"),
        ("valve", "close_valve", "water_supply", "close_water_supply"),
        ("button", "press", "acknowledge_event", "acknowledge_event"),
        ("button", "press", "self_test", "start_self_test"),
        (
            "button",
            "press",
            "start_microleakage_measurement",
            "start_micro_leakage_measurement",
        ),
        ("button", "press", "resume_leakage_protection", "unpause_leakage_protection"),
    ],
)
async def test_commands_sent_once_without_optimistic_device_state(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
    platform: str,
    service: str,
    key: str,
    command: str,
) -> None:
    """Successful HTTP submission does not claim the valve or mode has changed."""
    await setup(hass, config_entry)
    before_valve = state(hass, config_entry, "valve", "water_supply").state
    before_absence = state(hass, config_entry, "switch", "absence_mode").state
    await hass.services.async_call(
        platform,
        service,
        {"entity_id": entity_id(hass, config_entry, platform, key)},
        blocking=True,
    )
    getattr(mock_client, command).assert_awaited_once_with()
    assert state(hass, config_entry, "valve", "water_supply").state == before_valve
    assert state(hass, config_entry, "switch", "absence_mode").state == before_absence


async def test_pause_duration_local_persisted_and_used_by_explicit_button(
    hass: HomeAssistant, mock_client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    """Adjusting the duration is harmless until the user presses Pause."""
    await setup(hass, config_entry)
    await hass.services.async_call(
        "number",
        "set_value",
        {
            "entity_id": entity_id(
                hass, config_entry, "number", "leakage_pause_duration"
            ),
            "value": 123,
        },
        blocking=True,
    )
    mock_client.pause_leakage_protection.assert_not_awaited()
    assert state(hass, config_entry, "number", "leakage_pause_duration").state == "123"
    await hass.services.async_call(
        "button",
        "press",
        {
            "entity_id": entity_id(
                hass, config_entry, "button", "pause_leakage_protection"
            )
        },
        blocking=True,
    )
    mock_client.pause_leakage_protection.assert_awaited_once_with(minutes=123)
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert state(hass, config_entry, "number", "leakage_pause_duration").state == "123"
    mock_client.pause_leakage_protection.assert_awaited_once_with(minutes=123)


@pytest.mark.parametrize("value", [0, 4321, 1.5])
async def test_pause_duration_rejects_out_of_range_and_fractional_minutes(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
    value: float,
) -> None:
    await setup(hass, config_entry)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "number",
            "set_value",
            {
                "entity_id": entity_id(
                    hass, config_entry, "number", "leakage_pause_duration"
                ),
                "value": value,
            },
            blocking=True,
        )
    mock_client.pause_leakage_protection.assert_not_awaited()


async def test_offline_device_loads_and_exposes_offline_instead_of_stale_values(
    hass: HomeAssistant, mock_client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    mock_client.get_state.return_value = replace(
        mock_client.get_state.return_value, online=False
    )
    await setup(hass, config_entry)
    assert state(hass, config_entry, "binary_sensor", "online").state == "off"
    for key in ("water_temp", "mode_id", "total_consumption"):
        assert state(hass, config_entry, "sensor", key).state == STATE_UNAVAILABLE
    assert state(hass, config_entry, "valve", "water_supply").state == STATE_UNAVAILABLE
    assert state(hass, config_entry, "number", "leakage_pause_duration").state == "60"
    mock_client.get_measurements.assert_not_awaited()
    # Home Assistant filters unavailable targets before invoking entity methods.
    await hass.services.async_call(
        "valve",
        "open_valve",
        {"entity_id": entity_id(hass, config_entry, "valve", "water_supply")},
        blocking=True,
    )
    mock_client.open_water_supply.assert_not_awaited()


async def test_unknown_mode_is_not_reported_as_open_water_supply(
    hass: HomeAssistant, mock_client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    mock_client.get_state.return_value = State.from_dict(
        {
            "online": True,
            "mode": {"id": "NEW_FIRMWARE_MODE"},
            "mlState": "new-ml-state",
            "event": {"category": "new-category"},
        }
    )
    await setup(hass, config_entry)
    assert state(hass, config_entry, "valve", "water_supply").state == STATE_UNKNOWN
    assert state(hass, config_entry, "sensor", "mode_id").state == STATE_UNKNOWN
    assert state(hass, config_entry, "sensor", "ml_state").state == STATE_UNKNOWN
    assert state(hass, config_entry, "binary_sensor", "problem").state == STATE_UNKNOWN
    assert (
        state(hass, config_entry, "binary_sensor", "microleakage_detected").state
        == STATE_UNKNOWN
    )
    assert state(hass, config_entry, "switch", "absence_mode").state == STATE_UNKNOWN


@pytest.mark.parametrize(
    ("mode", "category", "ml_state", "problem", "leak", "closed"),
    [
        ("WO", "info", "idle", "off", STATE_UNKNOWN, "closed"),
        ("ER", "info", "success", "on", "off", "open"),
        ("FS", "info", "leakage", "on", "on", "open"),
        ("WT", "warning", "running", "on", STATE_UNKNOWN, "open"),
        ("WT", "error", "cancelled", "on", STATE_UNKNOWN, "open"),
        ("WT", "info", "success", "off", "off", "open"),
        ("ST", "info", "failure_pressure_drop", "off", STATE_UNKNOWN, "open"),
    ],
)
async def test_device_modes_and_problem_states(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
    mode: str,
    category: str,
    ml_state: str,
    problem: str,
    leak: str,
    closed: str,
) -> None:
    mock_client.get_state.return_value = replace(
        mock_client.get_state.return_value,
        mode=Mode.from_dict({"id": mode}),
        event=Event(category=category),
        ml_state=ml_state,
    )
    await setup(hass, config_entry)
    assert state(hass, config_entry, "binary_sensor", "problem").state == problem
    assert (
        state(hass, config_entry, "binary_sensor", "microleakage_detected").state
        == leak
    )
    assert state(hass, config_entry, "valve", "water_supply").state == closed


async def test_measurement_failure_keeps_status_and_consumption_available(
    hass: HomeAssistant, mock_client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    mock_client.get_measurements.side_effect = CommunicationError()
    mock_client.get_total_consumption.return_value = 532.34
    await setup(hass, config_entry)
    assert state(hass, config_entry, "sensor", "pressure").state == STATE_UNAVAILABLE
    assert state(hass, config_entry, "sensor", "mode_id").state == "water_treatment"
    assert state(hass, config_entry, "sensor", "total_consumption").state == "532.34"
    assert state(hass, config_entry, "binary_sensor", "online").state == "on"


async def test_missing_measurements_are_unknown_not_zero(
    hass: HomeAssistant, mock_client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    mock_client.get_measurements.return_value = Measurements()
    await setup(hass, config_entry)
    for key in (
        "water_temp",
        "pressure",
        "flow_rate",
        "last_water_tap_volume",
        "last_water_tap_duration",
    ):
        assert state(hass, config_entry, "sensor", key).state == STATE_UNKNOWN


async def test_pause_expiry_updates_without_waiting_for_changed_api_snapshot(
    hass: HomeAssistant,
    mock_client: AsyncMock,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to("2026-12-10T12:00:00+00:00")
    protection = mock_client.get_state.return_value.water_protection
    mock_client.get_state.return_value = replace(
        mock_client.get_state.return_value,
        water_protection=replace(
            protection,
            pause_leakage_protection_until_utc=dt_util.utcnow() + timedelta(seconds=20),
        ),
    )
    await setup(hass, config_entry)
    assert (
        state(hass, config_entry, "binary_sensor", "leakage_protection_paused").state
        == "on"
    )
    calls = mock_client.get_state.await_count
    freezer.tick(timedelta(seconds=21))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert (
        state(hass, config_entry, "binary_sensor", "leakage_protection_paused").state
        == "off"
    )
    assert mock_client.get_state.await_count == calls
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()


async def test_event_entity_has_deduplicated_text_and_timestamp(
    hass: HomeAssistant, mock_client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    await setup(hass, config_entry)
    coordinator = config_entry.runtime_data
    event = Event.from_dict(
        {
            "eventId": 10,
            "category": "warning",
            "title": "Granulate change due",
            "description": "Replace the granulate.",
            "timestamp": "2026-12-10T12:10:00Z",
        }
    )
    coordinator.async_receive_event(event)
    first = state(hass, config_entry, "event", "device_event")
    assert first.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
    assert first.attributes["event_type"] == "warning"
    assert first.attributes["event_id"] == 10
    assert first.attributes["title"] == "Granulate change due"
    assert first.attributes["device_timestamp"] == "2026-12-10T12:10:00+00:00"
    coordinator.async_receive_event(event)
    assert state(hass, config_entry, "event", "device_event").state == first.state
    assert (
        "description" not in state(hass, config_entry, "sensor", "event_id").attributes
    )
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    # Unloading unsubscribes; later delivery must not write an orphan entity.
    coordinator.async_receive_event(replace(event, event_id=11))


@pytest.mark.parametrize(
    "mode,category,expected",
    [
        ("WT", "new_fault_category", STATE_UNKNOWN),
        ("NEW_MODE", "info", STATE_UNKNOWN),
        ("NEW_MODE", "warning", "on"),
        ("ER", "new_fault_category", "on"),
    ],
)
async def test_unknown_firmware_values_do_not_report_an_all_clear(
    hass, mock_client, config_entry, mode, category, expected
):
    mock_client.get_state.return_value = State.from_dict(
        {
            "online": True,
            "mode": {"id": mode},
            "event": {"eventId": 10, "category": category},
        }
    )
    await setup(hass, config_entry)
    assert state(hass, config_entry, "binary_sensor", "problem").state == expected


@pytest.mark.parametrize(
    ("event_id", "category", "ml_state", "problem", "detected"),
    [
        (72, "warning", "running", "on", STATE_UNKNOWN),
        (72, "error", "success", "on", "off"),
        (72, "info", "running", "off", STATE_UNKNOWN),
        (73, "warning", "running", "on", STATE_UNKNOWN),
        (0, None, "running", STATE_UNKNOWN, STATE_UNKNOWN),
        (0, None, "success", STATE_UNKNOWN, "off"),
        (0, None, "leakage", STATE_UNKNOWN, "on"),
    ],
)
async def test_active_microleak_warning_and_measurement_are_independent(
    hass, mock_client, config_entry, event_id, category, ml_state, problem, detected
):
    """Cover warning 72 during measurement and the state after acknowledgement."""
    mock_client.get_state.return_value = State.from_dict(
        {
            "online": True,
            "mode": {"id": "WT"},
            "event": {"eventId": event_id, "category": category},
            "mlState": ml_state,
        }
    )
    await setup(hass, config_entry)
    assert state(hass, config_entry, "binary_sensor", "problem").state == problem
    assert (
        state(hass, config_entry, "binary_sensor", "microleakage_detected").state
        == detected
    )
    assert state(hass, config_entry, "sensor", "ml_state").state == ml_state


@pytest.mark.parametrize(
    "mode",
    ["SU", "RS", "ST", "UD", "FS", "ER", "WT", "TD", "MC", "LS", "WO", None, "ZX"],
)
async def test_supply_mode_independent_of_running_measurement(
    hass, mock_client, config_entry, mode
):
    mock_client.get_state.return_value = State.from_dict(
        {"online": True, "mode": {"id": mode}, "mlState": "running"}
    )
    await setup(hass, config_entry)
    expected = (
        STATE_UNKNOWN if mode in (None, "ZX") else "closed" if mode == "WO" else "open"
    )
    assert state(hass, config_entry, "valve", "water_supply").state == expected


async def test_self_test_follows_reported_mode(hass, mock_client, config_entry):
    await setup(hass, config_entry)
    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": entity_id(hass, config_entry, "button", "self_test")},
        blocking=True,
    )
    mock_client.start_self_test.assert_awaited_once_with()
    for code, expected in (
        ("WT", "water_treatment"),
        ("ST", "self_test"),
        ("ST", "self_test"),
        ("WT", "water_treatment"),
    ):
        mock_client.get_state.return_value = State.from_dict(
            {"online": True, "mode": {"id": code}}
        )
        await config_entry.runtime_data.async_refresh()
        assert state(hass, config_entry, "sensor", "mode_id").state == expected
    mock_client.start_self_test.assert_awaited_once_with()
