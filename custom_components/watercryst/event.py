"""Deduplicated device events from polling."""

from __future__ import annotations

from homeassistant.components.event import EventEntity, EventEntityDescription
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import WatercrystConfigEntry
from .entity import WatercrystEntity
from .models import EVENT_CATEGORIES, Event

# All requests are serialized per device by the shared coordinator client.
PARALLEL_UPDATES = 0

DESCRIPTION = EventEntityDescription(
    key="device_event",
    translation_key="device_event",
    event_types=list(EVENT_CATEGORIES),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WatercrystConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up one automation-friendly event entity for this device."""
    async_add_entities([WatercrystDeviceEvent(entry.runtime_data, DESCRIPTION)])


class WatercrystDeviceEvent(WatercrystEntity, EventEntity):
    """Keep full event text out of numeric sensor states and the polling loop."""

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.async_add_event_listener(self._handle_device_event)
        )

    @callback
    def _handle_device_event(self, event: Event) -> None:
        """The coordinator deduplicates events between polling cycles."""
        self._trigger_event(
            event.category or "unknown",
            {
                "event_id": event.event_id,
                "title": event.title,
                "description": event.description,
                "device_timestamp": (
                    event.timestamp.isoformat() if event.timestamp else None
                ),
            },
        )
        self.async_write_ha_state()
