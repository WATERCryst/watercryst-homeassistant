"""Connectivity, device problems and leakage protection indicators."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from .coordinator import WatercrystConfigEntry, WatercrystCoordinator, WatercrystData
from .entity import WatercrystEntity

# All requests are serialized per device by the shared coordinator client.
PARALLEL_UPDATES = 0


def _problem(data: WatercrystData) -> bool | None:
    """Use explicit problem information, preserving unknown device status."""
    event = data.state.event
    mode = data.state.mode
    if (event and event.category in ("warning", "error")) or (
        mode and mode.id in ("error_mode", "fail_safe")
    ):
        return True
    # An unrecognized event category may be a new fault category. Do not
    # report an all-clear merely because the operating mode is familiar.
    if (event is not None and event.category in (None, "unknown")) or (
        mode is None or mode.id in (None, "unknown")
    ):
        return None
    return False


def _microleakage(data: WatercrystData) -> bool | None:
    """Only mlState supplies the result of the current or last measurement."""
    if data.state.ml_state in ("success", "leakage"):
        return data.state.ml_state == "leakage"
    return None


def _paused(data: WatercrystData) -> bool | None:
    """A future UTC timestamp means leakage protection is temporarily paused."""
    if protection := data.state.water_protection:
        if until := protection.pause_leakage_protection_until_utc:
            return until > dt_util.utcnow()
    return None


@dataclass(frozen=True, kw_only=True)
class WatercrystBinarySensorDescription(BinarySensorEntityDescription):
    """Describe a boolean status with hardware and connectivity requirements."""

    value_fn: Callable[[WatercrystData], bool | None]
    requires_protection: bool = False
    requires_online: bool = True


BINARY_SENSORS = (
    WatercrystBinarySensorDescription(
        key="online",
        translation_key="online",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.state.online,
        requires_online=False,
    ),
    WatercrystBinarySensorDescription(
        key="problem",
        translation_key="problem",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=_problem,
    ),
    WatercrystBinarySensorDescription(
        key="microleakage_detected",
        translation_key="microleakage_detected",
        device_class=BinarySensorDeviceClass.MOISTURE,
        value_fn=_microleakage,
        requires_protection=True,
    ),
    WatercrystBinarySensorDescription(
        key="leakage_protection_paused",
        translation_key="leakage_protection_paused",
        value_fn=_paused,
        requires_protection=True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WatercrystConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up device status indicators."""
    coordinator = entry.runtime_data
    async_add_entities(
        WatercrystBinarySensor(coordinator, description)
        for description in BINARY_SENSORS
        if not description.requires_protection or coordinator.supports_water_protection
    )


class WatercrystBinarySensor(WatercrystEntity, BinarySensorEntity):
    """A current device indicator, including offline connectivity itself."""

    entity_description: WatercrystBinarySensorDescription

    def __init__(
        self,
        coordinator: WatercrystCoordinator,
        description: WatercrystBinarySensorDescription,
    ) -> None:
        super().__init__(coordinator, description)
        self._cancel_expiry: Callable[[], None] | None = None

    @property
    def available(self) -> bool:
        """Offline is a valid connectivity state, not an unavailable sensor."""
        if not self.entity_description.requires_online:
            return self.coordinator.last_update_success
        return super().available

    @property
    def is_on(self) -> bool | None:
        return self.entity_description.value_fn(self.coordinator.data)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self.entity_description.key == "leakage_protection_paused":
            self._schedule_expiry()
            self.async_on_remove(self._cancel_expiry_timer)

    @callback
    def _cancel_expiry_timer(self) -> None:
        if self._cancel_expiry:
            self._cancel_expiry()
            self._cancel_expiry = None

    @callback
    def _schedule_expiry(self) -> None:
        """Update the pause state at expiry even if the status stays unchanged."""
        self._cancel_expiry_timer()
        protection = self.coordinator.data.state.water_protection
        if (
            protection
            and (until := protection.pause_leakage_protection_until_utc)
            and until > dt_util.utcnow()
        ):
            self._cancel_expiry = async_track_point_in_utc_time(
                self.hass, self._pause_expired, until
            )

    @callback
    def _pause_expired(self, _now: object) -> None:
        self._cancel_expiry = None
        self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        if self.entity_description.key == "leakage_protection_paused":
            self._schedule_expiry()
        super()._handle_coordinator_update()
