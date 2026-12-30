"""Constants shared by the WATERCryst integration."""

from homeassistant.const import Platform

DOMAIN = "watercryst"
APP_URL = "https://app.watercryst.com"
CONF_STATE_INTERVAL = "state_interval"
CONF_MEASUREMENT_INTERVAL = "measurement_interval"
CONF_CONSUMPTION_INTERVAL = "consumption_interval"
CONF_CONFIG_ENTRY_ID = "config_entry_id"
DEFAULT_STATE_INTERVAL = 30
DEFAULT_MEASUREMENT_INTERVAL = 60
DEFAULT_CONSUMPTION_INTERVAL = 300
DEFAULT_PAUSE_DURATION = 60
METADATA_INTERVAL = 86400
HISTORY_CACHE_SECONDS = 900
PLATFORMS = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.VALVE,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.EVENT,
]
