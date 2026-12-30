"""Current device status and water measurements."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory,
    UnitOfPressure,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolume,
    UnitOfVolumeFlowRate,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .coordinator import WatercrystConfigEntry, WatercrystCoordinator, WatercrystData
from .entity import WatercrystEntity
from .models import EVENT_CATEGORIES, ML_STATES, MODE_IDS, DeviceInfo

# All requests are serialized per device by the shared coordinator client.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class WatercrystSensorDescription(SensorEntityDescription):
    """Describe a capability-dependent value and its individual freshness."""

    value_fn: Callable[[WatercrystData], StateType | datetime]
    supported_fn: Callable[[DeviceInfo], bool] = lambda _: True
    available_fn: Callable[[WatercrystData], bool] = lambda _: True


SENSORS: tuple[WatercrystSensorDescription, ...] = (
    WatercrystSensorDescription(
        key="mode_id",
        translation_key="mode_id",
        device_class=SensorDeviceClass.ENUM,
        options=[*MODE_IDS.values(), "unknown"],
        value_fn=lambda data: data.state.mode.id if data.state.mode else None,
    ),
    WatercrystSensorDescription(
        key="event_id",
        translation_key="event_id",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.state.event.event_id if data.state.event else None,
    ),
    WatercrystSensorDescription(
        key="event_category",
        translation_key="event_category",
        device_class=SensorDeviceClass.ENUM,
        options=list(EVENT_CATEGORIES),
        value_fn=lambda data: data.state.event.category if data.state.event else None,
    ),
    WatercrystSensorDescription(
        key="pause_leakage_protection_until",
        translation_key="pause_leakage_protection_until",
        device_class=SensorDeviceClass.TIMESTAMP,
        supported_fn=lambda device: device.has_leakage_protection_system,
        value_fn=lambda data: (
            data.state.water_protection.pause_leakage_protection_until_utc
            if data.state.water_protection
            else None
        ),
    ),
    WatercrystSensorDescription(
        key="ml_state",
        translation_key="ml_state",
        device_class=SensorDeviceClass.ENUM,
        options=[*ML_STATES, "unknown"],
        supported_fn=lambda device: device.has_leakage_protection_system,
        value_fn=lambda data: data.state.ml_state,
    ),
    WatercrystSensorDescription(
        key="water_temp",
        translation_key="water_temp",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=0,
        supported_fn=lambda device: device.has_temperature_sensor,
        available_fn=lambda data: data.measurements_available,
        value_fn=lambda data: (
            data.measurements.water_temp if data.measurements else None
        ),
    ),
    WatercrystSensorDescription(
        key="pressure",
        device_class=SensorDeviceClass.PRESSURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPressure.BAR,
        suggested_display_precision=2,
        supported_fn=lambda device: device.has_pressure_sensor,
        available_fn=lambda data: data.measurements_available,
        value_fn=lambda data: data.measurements.pressure if data.measurements else None,
    ),
    WatercrystSensorDescription(
        key="flow_rate",
        device_class=SensorDeviceClass.VOLUME_FLOW_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfVolumeFlowRate.LITERS_PER_MINUTE,
        suggested_display_precision=2,
        supported_fn=lambda device: device.has_flow_rate_sensor,
        available_fn=lambda data: data.measurements_available,
        value_fn=lambda data: (
            data.measurements.flow_rate if data.measurements else None
        ),
    ),
    WatercrystSensorDescription(
        key="todays_consumption",
        translation_key="todays_consumption",
        device_class=SensorDeviceClass.WATER,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfVolume.LITERS,
        suggested_display_precision=2,
        supported_fn=lambda device: device.has_flow_rate_sensor,
        available_fn=lambda data: data.daily_available,
        value_fn=lambda data: data.todays_consumption,
    ),
    WatercrystSensorDescription(
        key="total_consumption",
        translation_key="total_consumption",
        device_class=SensorDeviceClass.WATER,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfVolume.LITERS,
        suggested_display_precision=2,
        supported_fn=lambda device: device.has_flow_rate_sensor,
        available_fn=lambda data: data.total_available,
        value_fn=lambda data: data.total_consumption,
    ),
    WatercrystSensorDescription(
        key="last_water_tap_volume",
        translation_key="last_water_tap_volume",
        device_class=SensorDeviceClass.VOLUME,
        native_unit_of_measurement=UnitOfVolume.LITERS,
        suggested_display_precision=2,
        supported_fn=lambda device: device.has_flow_rate_sensor,
        available_fn=lambda data: data.measurements_available,
        value_fn=lambda data: (
            data.measurements.last_water_tap_volume if data.measurements else None
        ),
    ),
    WatercrystSensorDescription(
        key="last_water_tap_duration",
        translation_key="last_water_tap_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_display_precision=0,
        supported_fn=lambda device: device.has_flow_rate_sensor,
        available_fn=lambda data: data.measurements_available,
        value_fn=lambda data: (
            data.measurements.last_water_tap_duration if data.measurements else None
        ),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WatercrystConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create only sensors supported by this device's hardware."""
    coordinator = entry.runtime_data
    async_add_entities(
        WatercrystSensor(coordinator, description)
        for description in SENSORS
        if description.supported_fn(coordinator.data.device)
    )


class WatercrystSensor(WatercrystEntity, SensorEntity):
    """A measured value with stable history and explicit missing-data handling."""

    entity_description: WatercrystSensorDescription

    def __init__(
        self,
        coordinator: WatercrystCoordinator,
        description: WatercrystSensorDescription,
    ) -> None:
        super().__init__(coordinator, description)

    @property
    def available(self) -> bool:
        """Keep a failed endpoint from invalidating unrelated healthy values."""
        return super().available and self.entity_description.available_fn(
            self.coordinator.data
        )

    @property
    def native_value(self) -> StateType | datetime:
        """Return the API value without replacing missing data by zero."""
        return self.entity_description.value_fn(self.coordinator.data)
