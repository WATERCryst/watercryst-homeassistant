"""Validated, immutable values from the myBIOCAT API.

The published v1 document has inconsistent example names and omits ``/device``.
The device aliases and existing enum identifiers follow WATERCryst's pyocat
client. Validation is deliberately independent of Home Assistant and never puts
response values into exceptions. Naive API timestamps are documented as UTC.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


class ModelError(ValueError):
    """The API returned data that cannot safely be represented."""


MODE_IDS = {
    "SU": "start_up",
    "RS": "rinse",
    "ST": "self_test",
    "UD": "update",
    "FS": "fail_safe",
    "ER": "error_mode",
    "WO": "water_off",
    "WT": "water_treatment",
    "TD": "thermal_disinfection",
    "MC": "manual_control",
    "LS": "leakage_protection",
}
ML_STATES = (
    "idle",
    "running",
    "success",
    "leakage",
    "cancelled",
    "failure_pressure_drop",
    "failure_water_tap",
    "failure_start_pressure",
    "failure_unknown",
)
EVENT_CATEGORIES = ("error", "warning", "info", "unknown")


def _mapping(value: Any) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise ModelError("Expected an object")
    return value


def _text(value: Any, *, required: bool = False) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise ModelError("Expected text")
    if len(value) > 16384:
        raise ModelError("Text exceeds the supported size")
    if required and not value.strip():
        raise ModelError("Required text is missing")
    return value


def _boolean(value: Any, *, default: bool | None = None) -> bool | None:
    if value is None:
        return default
    if type(value) is not bool:
        raise ModelError("Expected a boolean")
    return value


def parse_number(value: Any, *, nonnegative: bool = True) -> float:
    """Parse an actual finite JSON number, never strings or booleans."""
    if type(value) not in (int, float):
        raise ModelError("Expected a number")
    try:
        number = float(value)
    except ValueError, OverflowError:
        raise ModelError("Number is outside the supported range") from None
    if not math.isfinite(number) or (nonnegative and number < 0):
        raise ModelError("Invalid measurement")
    return number


def _optional_number(value: Any, *, nonnegative: bool = True) -> float | None:
    if value is None:
        return None
    return parse_number(value, nonnegative=nonnegative)


def parse_timestamp(value: Any) -> datetime | None:
    """Normalize ISO-8601 timestamps to UTC, including documented naive UTC."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ModelError("Expected an ISO-8601 timestamp")
    # A date alone is not the documented datetime payload.
    if "T" not in value and "t" not in value and " " not in value:
        raise ModelError("Timestamp has no time component")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError, TypeError, OverflowError:
        raise ModelError("Invalid ISO-8601 timestamp") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    try:
        return parsed.astimezone(UTC)
    except OverflowError, ValueError:
        raise ModelError("Invalid ISO-8601 timestamp") from None


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    """Device identity and explicit hardware capabilities from /device."""

    biocat_serial: str
    electronics_serial: str | None = None
    device_type_number: str | None = None
    line: str | None = None
    series: str | None = None
    has_flow_rate_sensor: bool = False
    has_leakage_protection_system: bool = False
    has_lime_scale_protection: bool = False
    has_pressure_sensor: bool = False
    has_temperature_sensor: bool = False
    has_wireless_sensor_option: bool = False
    name: str | None = None
    current_firmware_version: str | None = None
    current_hardware_version: str | None = None
    latest_firmware_version: str | None = None
    system_mac_address: str | None = None
    ble_mac_address: str | None = None

    @classmethod
    def from_dict(cls, value: Any) -> DeviceInfo:
        """Validate API device information; never derive identity from a key."""
        data = _mapping(value)
        serial = _text(data.get("biocatSerial"), required=True)
        assert serial is not None
        strings = {
            "electronics_serial": "electronicsSerial",
            "device_type_number": "deviceTypeNumber",
            "line": "line",
            "series": "series",
            "name": "name",
            "current_firmware_version": "currentFirmwareVersion",
            "current_hardware_version": "currentHardwareVersion",
            "latest_firmware_version": "latestFirmwareVersion",
            "system_mac_address": "systemMacAddress",
            "ble_mac_address": "bleMacAddress",
        }
        capabilities = {
            "has_flow_rate_sensor": "hasFlowRateSensor",
            "has_leakage_protection_system": "hasLeakageProtectionSystem",
            "has_lime_scale_protection": "hasLimeScaleProtection",
            "has_pressure_sensor": "hasPressureSensor",
            "has_temperature_sensor": "hasTemperatureSensor",
            "has_wireless_sensor_option": "hasWirelessSensorOption",
        }
        return cls(
            biocat_serial=serial,
            **{name: _text(data.get(alias)) for name, alias in strings.items()},
            **{
                name: _boolean(data.get(alias), default=False)
                for name, alias in capabilities.items()
            },
        )

    def get_model_name(self) -> str:
        """Keep the established model naming used by the original integration."""
        return " ".join(part for part in (self.line, self.series) if part) or "BIOCAT"


@dataclass(frozen=True, slots=True)
class Mode:
    """Stable Home Assistant mode identifier plus the vendor's original code."""

    id: str | None = None
    name: str | None = None
    raw_id: str | None = None

    @classmethod
    def from_dict(cls, value: Any) -> Mode:
        data = _mapping(value)
        code = _text(data.get("id"))
        normalized = (
            None
            if code is None
            else MODE_IDS.get(code, code if code in MODE_IDS.values() else "unknown")
        )
        return cls(normalized, _text(data.get("name")), code)


@dataclass(frozen=True, slots=True)
class Event:
    """One current device event as reported by the polling state."""

    event_id: int | None = None
    category: str | None = None
    title: str | None = None
    description: str | None = None
    timestamp: datetime | None = None

    @classmethod
    def from_dict(cls, value: Any) -> Event:
        data = _mapping(value)
        identifier = data.get("eventId")
        if identifier is not None and type(identifier) is not int:
            raise ModelError("Expected an integer event identifier")
        category = _text(data.get("category"))
        if category is not None and category not in EVENT_CATEGORIES:
            category = "unknown"
        return cls(
            event_id=identifier,
            category=category,
            title=_text(data.get("title")),
            description=_text(data.get("description")),
            timestamp=parse_timestamp(data.get("timestamp")),
        )


@dataclass(frozen=True, slots=True)
class WaterProtection:
    """Leakage protection state; also represents a partial PDO notification."""

    absence_mode_enabled: bool | None = None
    pause_leakage_protection_until_utc: datetime | None = None

    @classmethod
    def from_dict(cls, value: Any) -> WaterProtection:
        data = _mapping(value)
        return cls(
            absence_mode_enabled=_boolean(data.get("absenceModeEnabled")),
            pause_leakage_protection_until_utc=parse_timestamp(
                data.get("pauseLeakageProtectionUntilUTC")
            ),
        )


@dataclass(frozen=True, slots=True)
class State:
    """A status snapshot with optional hardware-specific subsystems."""

    online: bool
    mode: Mode | None = None
    event: Event | None = None
    water_protection: WaterProtection | None = None
    ml_state: str | None = None
    raw_ml_state: str | None = None

    @classmethod
    def from_dict(cls, value: Any) -> State:
        data = _mapping(value)
        if type(data.get("online")) is not bool:
            raise ModelError("Device online status is missing or invalid")
        raw_ml_state = _text(data.get("mlState"))
        ml_state = raw_ml_state.replace("-", "_").strip() if raw_ml_state else None
        if ml_state is not None and ml_state not in ML_STATES:
            ml_state = "unknown"
        optional = {}
        for field, alias, model in (
            ("mode", "mode", Mode),
            ("event", "event", Event),
            ("water_protection", "waterProtection", WaterProtection),
        ):
            item = data.get(alias)
            if item is not None:
                _mapping(item)
            optional[field] = model.from_dict(item) if item else None
        return cls(
            online=data["online"],
            ml_state=ml_state,
            raw_ml_state=raw_ml_state,
            **optional,
        )


@dataclass(frozen=True, slots=True)
class Measurements:
    """A measurement response; unsupported fields remain unknown."""

    water_temp: float | None = None
    pressure: float | None = None
    flow_rate: float | None = None
    last_water_tap_volume: float | None = None
    last_water_tap_duration: float | None = None
    todays_consumption: float | None = None
    total_consumption: float | None = None

    @classmethod
    def from_dict(cls, value: Any) -> Measurements:
        data = _mapping(value)
        recognized = {
            "waterTemp",
            "pressure",
            "flowRate",
            "lastWaterTapVolume",
            "lastWaterTapDuration",
            "waterTapVolume",
            "waterTapDuration",
            "todaysConsumption",
            "totalConsumption",
        }
        if not recognized.intersection(data):
            raise ModelError("Measurement response has no recognized fields")
        return cls(
            water_temp=_optional_number(data.get("waterTemp"), nonnegative=False),
            pressure=_optional_number(data.get("pressure")),
            flow_rate=_optional_number(data.get("flowRate")),
            last_water_tap_volume=_optional_number(
                data.get("lastWaterTapVolume", data.get("waterTapVolume"))
            ),
            last_water_tap_duration=_optional_number(
                data.get("lastWaterTapDuration", data.get("waterTapDuration"))
            ),
            todays_consumption=_optional_number(data.get("todaysConsumption")),
            total_consumption=_optional_number(data.get("totalConsumption")),
        )


@dataclass(frozen=True, slots=True)
class StatisticsEntry:
    """One dated consumption value in liters."""

    consumption: float
    date: datetime

    @classmethod
    def from_dict(cls, value: Any) -> StatisticsEntry:
        data = _mapping(value)
        date = parse_timestamp(data.get("date"))
        if date is None:
            raise ModelError("Statistics entry has no date")
        return cls(parse_number(data.get("consumption")), date)


@dataclass(frozen=True, slots=True)
class Statistics:
    """Daily statistics returned directly by the modern endpoint."""

    entries: tuple[StatisticsEntry, ...] = ()

    @classmethod
    def from_dict(cls, value: Any) -> Statistics:
        data = _mapping(value)
        entries = data.get("entries")
        if not isinstance(entries, list) or len(entries) > 3660:
            raise ModelError(
                "Statistics entries are missing or exceed the supported size"
            )
        return cls(tuple(StatisticsEntry.from_dict(entry) for entry in entries))


parse_device = DeviceInfo.from_dict
parse_state = State.from_dict
parse_measurements = Measurements.from_dict
parse_event = Event.from_dict
parse_message = WaterProtection.from_dict
parse_statistics = Statistics.from_dict
