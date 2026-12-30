"""Validated per-entry actions and response data for automations."""

from typing import cast

import probatio as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import CONF_CONFIG_ENTRY_ID, DOMAIN
from .coordinator import WatercrystConfigEntry, WatercrystCoordinator


@callback
def async_register_services(hass: HomeAssistant) -> None:
    """Register once for all entries, including when a device is offline."""

    def resolve(call: ServiceCall) -> WatercrystCoordinator:
        entry = hass.config_entries.async_get_entry(call.data[CONF_CONFIG_ENTRY_ID])
        if (
            entry is None
            or entry.domain != DOMAIN
            or entry.state is not ConfigEntryState.LOADED
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="entry_unavailable"
            )
        return cast(WatercrystConfigEntry, entry).runtime_data

    async def pause(call: ServiceCall) -> None:
        await resolve(call).async_execute(
            "pause_leakage_protection", minutes=call.data["minutes"]
        )

    async def history(call: ServiceCall) -> ServiceResponse:
        result = await resolve(call).async_get_daily_statistics()
        return {
            "entries": [
                {"date": item.date.isoformat(), "consumption": item.consumption}
                for item in result.entries
            ],
            "unit_of_measurement": "L",
        }

    def minutes(value: object) -> int:
        if type(value) is not int or not 1 <= value <= 4320:
            raise vol.Invalid("Expected an integer between 1 and 4320")
        return value

    schema = {vol.Required(CONF_CONFIG_ENTRY_ID): cv.string}
    hass.services.async_register(
        DOMAIN,
        "pause_leakage_protection",
        pause,
        schema=vol.Schema({**schema, vol.Required("minutes"): minutes}),
    )
    hass.services.async_register(
        DOMAIN,
        "get_daily_statistics",
        history,
        schema=vol.Schema(schema),
        supports_response=SupportsResponse.ONLY,
    )
