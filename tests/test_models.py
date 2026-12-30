"""Validate API data independently of Home Assistant and the real cloud."""

import math
from datetime import UTC, datetime

import pytest

from custom_components.watercryst.models import (
    DeviceInfo,
    Event,
    Measurements,
    Mode,
    ModelError,
    State,
    Statistics,
    WaterProtection,
    parse_number,
    parse_timestamp,
)


def test_device_metadata_and_explicit_capabilities() -> None:
    """Identity/capabilities follow the /device contract used by the existing PR."""
    info = DeviceInfo.from_dict(
        {
            "biocatSerial": "BSN-42",
            "electronicsSerial": "ESN-42",
            "deviceTypeNumber": "100001",
            "line": "BIOCAT",
            "series": "KLS-C",
            "name": "Basement",
            "hasFlowRateSensor": True,
            "hasLeakageProtectionSystem": True,
            "hasLimeScaleProtection": True,
            "hasPressureSensor": True,
            "hasTemperatureSensor": True,
            "hasWirelessSensorOption": True,
            "currentFirmwareVersion": "v01.03.01",
            "currentHardwareVersion": "01",
            "latestFirmwareVersion": "v01.03.02",
            "systemMacAddress": "112233445566",
            "bleMacAddress": "112233445577",
            "futureField": "ignored",
        }
    )
    assert info.biocat_serial == "BSN-42"
    assert info.get_model_name() == "BIOCAT KLS-C"
    assert info.name == "Basement"
    assert info.electronics_serial == "ESN-42"
    assert info.has_flow_rate_sensor and info.has_leakage_protection_system
    assert info.has_lime_scale_protection and info.has_pressure_sensor
    assert info.has_temperature_sensor and info.has_wireless_sensor_option
    assert info.current_firmware_version == "v01.03.01"
    assert info.current_hardware_version == "01"
    assert info.latest_firmware_version == "v01.03.02"
    assert info.device_type_number == "100001"
    assert info.system_mac_address == "112233445566"
    assert info.ble_mac_address == "112233445577"


def test_minimal_device_has_no_assumed_capabilities() -> None:
    info = DeviceInfo.from_dict({"biocatSerial": "BSN-42"})
    assert not info.has_flow_rate_sensor
    assert not info.has_leakage_protection_system
    assert info.get_model_name() == "BIOCAT"


@pytest.mark.parametrize(
    "value", [{}, [], None, {"biocatSerial": ""}, {"biocatSerial": 123}]
)
def test_device_rejects_missing_identity(value) -> None:
    with pytest.raises(ModelError):
        DeviceInfo.from_dict(value)


@pytest.mark.parametrize("value", ["yes", 1, [], {}])
def test_device_rejects_truthy_non_boolean_capability(value) -> None:
    with pytest.raises(ModelError):
        DeviceInfo.from_dict({"biocatSerial": "B1", "hasPressureSensor": value})


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("WT", "water_treatment"),
        ("WO", "water_off"),
        ("water_treatment", "water_treatment"),
        ("SU", "start_up"),
        ("LS", "leakage_protection"),
        ("FW_FUTURE", "unknown"),
        (None, None),
    ],
)
def test_modes_preserve_identity_and_allow_future_firmware(raw, expected) -> None:
    mode = Mode.from_dict({"id": raw, "name": "Mode name"})
    assert mode.id == expected
    assert mode.raw_id == raw
    assert mode.name == "Mode name"


def test_empty_optional_subsystems_are_absent() -> None:
    state = State.from_dict(
        {"online": False, "mode": {}, "event": {}, "waterProtection": {}}
    )
    assert state.online is False
    assert state.mode is state.event is state.water_protection is None


@pytest.mark.parametrize(
    "value", [{}, {"online": None}, {"online": "false"}, {"online": 1}, []]
)
def test_online_is_a_required_boolean(value) -> None:
    with pytest.raises(ModelError):
        State.from_dict(value)


@pytest.mark.parametrize("field", ["mode", "event", "waterProtection"])
def test_subsystems_cannot_be_arrays(field) -> None:
    with pytest.raises(ModelError):
        State.from_dict({"online": True, field: []})


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("failure-pressure-drop", "failure_pressure_drop"),
        ("failure_water_tap", "failure_water_tap"),
        ("future-failure", "unknown"),
        ("success", "success"),
        (None, None),
    ],
)
def test_microleakage_normalization(raw, expected) -> None:
    state = State.from_dict({"online": True, "mlState": raw})
    assert state.ml_state == expected
    assert state.raw_ml_state == raw


def test_state_complete_and_empty_event() -> None:
    state = State.from_dict(
        {
            "online": True,
            "mode": {"id": "ER", "name": "Error mode"},
            "event": {
                "eventId": 42,
                "category": "error",
                "timestamp": "2026-12-10T12:00:00",
            },
            "waterProtection": {
                "absenceModeEnabled": False,
                "pauseLeakageProtectionUntilUTC": "2026-12-11T12:00:00Z",
            },
        }
    )
    assert state.mode.id == "error_mode"
    assert state.event.event_id == 42
    assert state.event.timestamp.tzinfo is UTC
    assert state.water_protection.absence_mode_enabled is False


@pytest.mark.parametrize(
    "timestamp",
    ["2026-12-10T12:00:00Z", "2026-12-10T12:00:00", "2026-12-10T14:00:00+02:00"],
)
def test_timestamp_normalization(timestamp) -> None:
    assert parse_timestamp(timestamp) == datetime(2026, 12, 10, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    "timestamp", ["2026-12-10", "yesterday", 1796912400, "99999-01-01T00:00:00", {}]
)
def test_bad_timestamp(timestamp) -> None:
    with pytest.raises(ModelError):
        parse_timestamp(timestamp)


def test_null_timestamp_is_unknown() -> None:
    assert parse_timestamp(None) is None


def test_event_future_category_does_not_break_other_entities() -> None:
    event = Event.from_dict(
        {
            "eventId": 10,
            "category": "future",
            "title": "Title",
            "description": "Details",
        }
    )
    assert event.category == "unknown"
    assert event.title == "Title"
    assert event.description == "Details"


@pytest.mark.parametrize("identifier", ["10", True, 10.1])
def test_event_id_is_integer(identifier) -> None:
    with pytest.raises(ModelError):
        Event.from_dict({"eventId": identifier})


def test_measurements_zero_is_data_and_missing_is_unknown() -> None:
    values = Measurements.from_dict({"waterTemp": 0, "flowRate": 0})
    assert values.water_temp == values.flow_rate == 0
    assert values.pressure is None


def test_measurements_support_spec_example_aliases() -> None:
    values = Measurements.from_dict({"waterTapVolume": 6.03, "waterTapDuration": 114})
    assert values.last_water_tap_volume == 6.03
    assert values.last_water_tap_duration == 114
    values = Measurements.from_dict(
        {
            "waterTapVolume": 100,
            "lastWaterTapVolume": 6.03,
            "waterTapDuration": 200,
            "lastWaterTapDuration": 114,
        }
    )
    assert values.last_water_tap_volume == 6.03
    assert values.last_water_tap_duration == 114


def test_measurements_include_optional_modern_totals() -> None:
    values = Measurements.from_dict(
        {
            "todaysConsumption": 23.5,
            "totalConsumption": 1001.1,
            "pressure": 4.2,
            "waterTemp": -1,
        }
    )
    assert values.todays_consumption == 23.5
    assert values.total_consumption == 1001.1
    assert values.pressure == 4.2
    assert values.water_temp == -1


@pytest.mark.parametrize(
    "value", [True, False, "1.2", [], {}, math.nan, math.inf, -math.inf, -0.01, 10**400]
)
def test_invalid_cumulative_numbers(value) -> None:
    with pytest.raises(ModelError):
        parse_number(value)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"error": "timeout"},
        [],
        {"pressure": True},
        {"flowRate": -1},
        {"waterTemp": "24"},
    ],
)
def test_bad_measurements(payload) -> None:
    with pytest.raises(ModelError):
        Measurements.from_dict(payload)


def test_partial_pdo_does_not_invent_values() -> None:
    message = WaterProtection.from_dict({"absenceModeEnabled": True})
    assert message.absence_mode_enabled is True
    assert message.pause_leakage_protection_until_utc is None


def test_statistics_are_validated_and_immutable() -> None:
    statistics = Statistics.from_dict(
        {
            "entries": [
                {"consumption": 113.45, "date": "2026-12-09T00:00:00"},
                {"consumption": 0, "date": "2026-12-10T00:00:00Z"},
            ]
        }
    )
    assert isinstance(statistics.entries, tuple)
    assert statistics.entries[0].consumption == 113.45
    assert statistics.entries[1].consumption == 0
    assert statistics.entries[0].date.tzinfo is UTC
    assert Statistics.from_dict({"entries": []}).entries == ()


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"entries": None},
        {"entries": {}},
        {"entries": [{"consumption": 1}]},
        {"entries": [{"date": "2026-12-10T00:00:00Z", "consumption": -1}]},
        {"entries": [{}] * 3661},
    ],
)
def test_invalid_statistics(payload) -> None:
    with pytest.raises(ModelError):
        Statistics.from_dict(payload)


def test_errors_never_embed_untrusted_response_values() -> None:
    sentinel = "potential-secret-from-response"
    with pytest.raises(ModelError) as error:
        DeviceInfo.from_dict({"biocatSerial": "B1", "hasPressureSensor": sentinel})
    assert sentinel not in str(error.value)
    with pytest.raises(ModelError):
        DeviceInfo.from_dict({"biocatSerial": "B1", "name": "x" * 16385})
    with pytest.raises(ModelError):
        State.from_dict({"online": True, 1: "bad"})
