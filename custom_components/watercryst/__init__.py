"""The WATERCryst BIOCAT integration for the Home Assistant Marketplace."""

from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .api import (
    ApiDisabledError,
    AuthenticationError,
    RateLimitError,
    WatercrystClient,
    WatercrystError,
    get_async_client,
)
from .config_flow import supports_current_api
from .const import DOMAIN, PLATFORMS
from .coordinator import WatercrystConfigEntry, WatercrystCoordinator, store_key
from .dashboard import async_attach_dashboard
from .services import async_register_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register actions that resolve their target entry at call time."""
    async_register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: WatercrystConfigEntry) -> None:
    """Initialize an entry, including devices that are currently offline."""
    client = WatercrystClient(get_async_client(hass), entry.data[CONF_API_KEY])
    try:
        device = await client.get_device_info()
    except AuthenticationError as err:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="invalid_auth"
        ) from err
    except ApiDisabledError as err:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="api_disabled"
        ) from err
    except RateLimitError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="rate_limited",
            retry_after=err.retry_after,
        ) from err
    except WatercrystError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN, translation_key="cannot_connect"
        ) from err
    if device.biocat_serial != entry.unique_id:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="wrong_device"
        )
    if not supports_current_api(device):
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="unsupported_firmware"
        )

    coordinator = WatercrystCoordinator(hass, entry, client, device)
    await coordinator.async_initialize()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(coordinator.async_stop)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await async_attach_dashboard(hass, entry)


async def async_unload_entry(hass: HomeAssistant, entry: WatercrystConfigEntry) -> None:
    """Unload platforms; registered callbacks are removed by the entry."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: WatercrystConfigEntry) -> None:
    """Forget the stored local duration when the device is removed."""
    await Store(hass, 1, store_key(entry.entry_id)).async_remove()
