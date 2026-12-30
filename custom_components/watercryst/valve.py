"""Water-supply shutoff, represented by Home Assistant's valve platform."""

from __future__ import annotations

from typing import Any

from homeassistant.components.valve import (
    ValveDeviceClass,
    ValveEntity,
    ValveEntityDescription,
    ValveEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import WatercrystConfigEntry
from .entity import WatercrystEntity

# All requests are serialized per device by the shared coordinator client.
PARALLEL_UPDATES = 0

DESCRIPTION = ValveEntityDescription(
    key="water_supply",
    translation_key="water_supply",
    device_class=ValveDeviceClass.WATER,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WatercrystConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up water shutoff for supported devices."""
    if entry.runtime_data.supports_water_protection:
        async_add_entities([WatercrystValve(entry.runtime_data, DESCRIPTION)])


class WatercrystValve(WatercrystEntity, ValveEntity):
    """A remotely commanded valve with no guessed position or optimistic state."""

    _attr_supported_features = ValveEntityFeature.OPEN | ValveEntityFeature.CLOSE
    _attr_reports_position = False

    @property
    def is_closed(self) -> bool | None:
        """Use the documented mode result; unknown firmware modes stay unknown."""
        mode = self.coordinator.data.state.mode
        if mode is None or mode.id in (None, "unknown"):
            return None
        return mode.id == "water_off"

    async def async_open_valve(self, **kwargs: Any) -> None:
        """Opening also acknowledges device warnings, as defined by the API."""
        await self.coordinator.async_execute("open_water_supply")

    async def async_close_valve(self, **kwargs: Any) -> None:
        await self.coordinator.async_execute("close_water_supply")
