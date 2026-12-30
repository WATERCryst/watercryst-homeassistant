"""Load the BIOCAT strategy for Home Assistant's native dashboard dialog."""

import logging
from pathlib import Path

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.singleton import singleton

from .coordinator import WatercrystConfigEntry

_URL = "/watercryst-assets/strategy.js"
MODULE_URL = _URL + "?v=1.0.0"
_LOGGER = logging.getLogger(__name__)


@singleton("watercryst_dashboard_assets")
async def _assets(hass: HomeAssistant) -> set[str]:
    """Serve the file once, including across entry reloads."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(_URL, str(Path(__file__).with_name("strategy.js")), False)]
    )
    return set()


async def async_attach_dashboard(
    hass: HomeAssistant, entry: WatercrystConfigEntry
) -> None:
    """Share one frontend module across all loaded WATERCryst entries."""
    if "frontend" not in hass.config.components:
        return
    try:
        entries = await _assets(hass)
        if not entries:
            frontend.add_extra_js_url(hass, MODULE_URL)
    except OSError, ValueError, RuntimeError:
        _LOGGER.exception("Cannot register the optional dashboard strategy")
        return

    entries.add(entry.entry_id)

    @callback
    def detach() -> None:
        entries.discard(entry.entry_id)
        if not entries:
            frontend.remove_extra_js_url(hass, MODULE_URL)

    entry.async_on_unload(detach)
