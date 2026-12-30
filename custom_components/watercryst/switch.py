"""The device's absence mode."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import WatercrystConfigEntry
from .entity import WatercrystEntity

# All requests are serialized per device by the shared coordinator client.
PARALLEL_UPDATES = 0

DESCRIPTION = SwitchEntityDescription(
    key="absence_mode", translation_key="absence_mode"
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WatercrystConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up absence mode only on leakage-protection devices."""
    if entry.runtime_data.supports_water_protection:
        async_add_entities([WatercrystAbsenceSwitch(entry.runtime_data, DESCRIPTION)])


class WatercrystAbsenceSwitch(WatercrystEntity, SwitchEntity):
    """Request absence changes and wait for device-reported state."""

    @property
    def is_on(self) -> bool | None:
        protection = self.coordinator.data.state.water_protection
        return protection.absence_mode_enabled if protection else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_execute("enable_absence")

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_execute("disable_absence")
