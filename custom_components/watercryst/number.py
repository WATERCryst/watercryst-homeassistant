"""Persistent local duration for the explicit pause-leakage-protection button."""

from __future__ import annotations

import math

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import WatercrystConfigEntry
from .entity import WatercrystEntity

# All requests are serialized per device by the shared coordinator client.
PARALLEL_UPDATES = 0

DESCRIPTION = NumberEntityDescription(
    key="leakage_pause_duration",
    translation_key="leakage_pause_duration",
    device_class=NumberDeviceClass.DURATION,
    native_unit_of_measurement=UnitOfTime.MINUTES,
    native_min_value=1,
    native_max_value=4320,
    native_step=1,
    mode=NumberMode.BOX,
    entity_category=EntityCategory.CONFIG,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WatercrystConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the per-device local setting on leakage-protection devices."""
    if entry.runtime_data.supports_water_protection:
        async_add_entities([WatercrystPauseDuration(entry.runtime_data, DESCRIPTION)])


class WatercrystPauseDuration(WatercrystEntity, NumberEntity):
    """Changing this setting alone never pauses the device's protection."""

    @property
    def available(self) -> bool:
        """A local configuration value can be edited while the cloud is offline."""
        return True

    @property
    def native_value(self) -> float:
        return self.coordinator.pause_duration

    async def async_set_native_value(self, value: float) -> None:
        """Store a whole-minute duration within the documented API bounds."""
        if (
            isinstance(value, bool)
            or not math.isfinite(value)
            or not 1 <= value <= 4320
            or not float(value).is_integer()
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_pause_duration",
            )
        await self.coordinator.async_set_pause_duration(int(value))
        self.async_write_ha_state()
