"""Explicit, non-repeating maintenance and leakage-protection actions."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import WatercrystConfigEntry
from .entity import WatercrystEntity

# All requests are serialized per device by the shared coordinator client.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class WatercrystButtonDescription(ButtonEntityDescription):
    """A named command with explicit hardware requirements."""

    command: str
    requires_protection: bool = False
    uses_pause_duration: bool = False


BUTTONS = (
    WatercrystButtonDescription(
        key="acknowledge_event",
        translation_key="acknowledge_event",
        command="acknowledge_event",
    ),
    WatercrystButtonDescription(
        key="self_test",
        translation_key="self_test",
        command="start_self_test",
        entity_category=EntityCategory.CONFIG,
    ),
    WatercrystButtonDescription(
        key="start_microleakage_measurement",
        translation_key="start_microleakage_measurement",
        command="start_micro_leakage_measurement",
        requires_protection=True,
    ),
    WatercrystButtonDescription(
        key="resume_leakage_protection",
        translation_key="resume_leakage_protection",
        command="unpause_leakage_protection",
        requires_protection=True,
    ),
    WatercrystButtonDescription(
        key="pause_leakage_protection",
        translation_key="pause_leakage_protection",
        command="pause_leakage_protection",
        requires_protection=True,
        uses_pause_duration=True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WatercrystConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create buttons, leaving consequential actions explicitly user-triggered."""
    coordinator = entry.runtime_data
    async_add_entities(
        WatercrystButton(coordinator, description)
        for description in BUTTONS
        if not description.requires_protection or coordinator.supports_water_protection
    )


class WatercrystButton(WatercrystEntity, ButtonEntity):
    """A single API command; retries are never added at the entity layer."""

    entity_description: WatercrystButtonDescription

    async def async_press(self) -> None:
        if self.entity_description.uses_pause_duration:
            await self.coordinator.async_execute(
                self.entity_description.command,
                minutes=self.coordinator.pause_duration,
            )
        else:
            await self.coordinator.async_execute(self.entity_description.command)
