"""Useful diagnostics without credentials, event text, or household readings."""

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant

from .coordinator import WatercrystConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: WatercrystConfigEntry
) -> dict:
    """Use an allowlist instead of dumping API payloads or config-entry data."""
    coordinator = entry.runtime_data
    device = coordinator.device
    data = coordinator.data
    return {
        "options": async_redact_data(dict(entry.options), {CONF_API_KEY}),
        "model": device.get_model_name(),
        "firmware": device.current_firmware_version,
        "capabilities": {
            "flow": device.has_flow_rate_sensor,
            "pressure": device.has_pressure_sensor,
            "temperature": device.has_temperature_sensor,
            "leakage_protection": device.has_leakage_protection_system,
        },
        "last_update_success": coordinator.last_update_success,
        "online": data.state.online if data else None,
        "endpoint_health": {
            "measurements": data.measurements_available if data else False,
            "daily_consumption": data.daily_available if data else False,
            "total_consumption": data.total_available if data else False,
        },
        "quota": {
            "requests_in_window": coordinator.client.requests_in_window,
            "retry_after_seconds": coordinator.client.retry_after,
        },
    }
