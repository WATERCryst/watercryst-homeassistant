"""UI setup, key rotation, and interval options."""

import re
from typing import Any

import probatio as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_API_KEY
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    ApiDisabledError,
    AuthenticationError,
    RateLimitError,
    WatercrystClient,
    WatercrystError,
    get_async_client,
)
from .const import (
    APP_URL,
    CONF_CONSUMPTION_INTERVAL,
    CONF_MEASUREMENT_INTERVAL,
    CONF_STATE_INTERVAL,
    DEFAULT_CONSUMPTION_INTERVAL,
    DEFAULT_MEASUREMENT_INTERVAL,
    DEFAULT_STATE_INTERVAL,
    DOMAIN,
)
from .models import DeviceInfo

_KEY_SCHEMA = vol.Schema(
    {
        vol.Required(vol.Secret(CONF_API_KEY)): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    }
)


def supports_current_api(device: DeviceInfo) -> bool:
    """Reject documented old firmware without invoking a legacy endpoint."""
    version = re.search(r"(\d+)\.(\d+)\.(\d+)", device.current_firmware_version or "")
    if version is None:
        return True  # Unknown metadata: endpoint validation remains authoritative.
    current = tuple(int(part) for part in version.groups())
    series = (device.series or "").upper().replace(" ", "")
    if series.startswith(("KLS", "KS")):
        return current >= (1, 3, 1)
    if series.startswith("LS"):
        return current >= (1, 0, 8)
    return True


class WatercrystConfigFlow(ConfigFlow, domain=DOMAIN):
    """One API key identifies one device; identity survives key replacement."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> WatercrystOptionsFlow:
        return WatercrystOptionsFlow()

    async def _validate_key(
        self, user_input: dict[str, Any]
    ) -> tuple[DeviceInfo | None, str | None]:
        key = user_input[CONF_API_KEY].strip()
        if not key:
            return None, "invalid_auth"
        client = WatercrystClient(get_async_client(self.hass), key)
        try:
            device = await client.get_device_info()
        except AuthenticationError:
            return None, "invalid_auth"
        except ApiDisabledError:
            return None, "api_disabled"
        except RateLimitError:
            return None, "rate_limited"
        except WatercrystError:
            return None, "cannot_connect"
        if not supports_current_api(device):
            return None, "unsupported_firmware"
        return device, None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            device, error = await self._validate_key(user_input)
            if error:
                errors["base"] = error
            else:
                assert device is not None
                await self.async_set_unique_id(device.biocat_serial)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=device.name or device.biocat_serial,
                    data={CONF_API_KEY: user_input[CONF_API_KEY].strip()},
                )
        return self.async_show_form(
            step_id="user",
            data_schema=_KEY_SCHEMA,
            errors=errors,
            description_placeholders={"app_url": APP_URL},
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._replace_key(
            "reauth_confirm", self._get_reauth_entry(), user_input
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._replace_key(
            "reconfigure", self._get_reconfigure_entry(), user_input
        )

    async def _replace_key(
        self, step: str, entry: ConfigEntry, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            device, error = await self._validate_key(user_input)
            if error:
                errors["base"] = error
            else:
                assert device is not None
                if device.biocat_serial != entry.unique_id:
                    return self.async_abort(reason="wrong_device")
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_API_KEY: user_input[CONF_API_KEY].strip()}
                )
        return self.async_show_form(
            step_id=step,
            data_schema=_KEY_SCHEMA,
            errors=errors,
            description_placeholders={"app_url": APP_URL},
        )


class WatercrystOptionsFlow(OptionsFlowWithReload):
    """Choose safe intervals and display a secret callback URL only in setup."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        options = self.config_entry.options
        if user_input is not None:
            bounds = {
                CONF_STATE_INTERVAL: (30, 300),
                CONF_MEASUREMENT_INTERVAL: (60, 900),
                CONF_CONSUMPTION_INTERVAL: (300, 3600),
            }
            for key, (minimum, maximum) in bounds.items():
                value = user_input.get(key)
                if not (
                    type(value) in (int, float)
                    and minimum <= value <= maximum
                    and float(value).is_integer()
                ):
                    errors["base"] = "invalid_interval"
                    break
            if not errors:
                user_input = {
                    **user_input,
                    **{key: int(user_input[key]) for key in bounds},
                }
        if user_input is not None and not errors:
            return self.async_create_entry(title="", data=user_input)
        schema: dict = {
            vol.Required(
                CONF_STATE_INTERVAL,
                default=options.get(CONF_STATE_INTERVAL, DEFAULT_STATE_INTERVAL),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=30,
                    max=300,
                    step=1,
                    mode=NumberSelectorMode.BOX,
                    unit_of_measurement="s",
                )
            ),
            vol.Required(
                CONF_MEASUREMENT_INTERVAL,
                default=options.get(
                    CONF_MEASUREMENT_INTERVAL, DEFAULT_MEASUREMENT_INTERVAL
                ),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=60,
                    max=900,
                    step=1,
                    mode=NumberSelectorMode.BOX,
                    unit_of_measurement="s",
                )
            ),
            vol.Required(
                CONF_CONSUMPTION_INTERVAL,
                default=options.get(
                    CONF_CONSUMPTION_INTERVAL, DEFAULT_CONSUMPTION_INTERVAL
                ),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=300,
                    max=3600,
                    step=1,
                    mode=NumberSelectorMode.BOX,
                    unit_of_measurement="s",
                )
            ),
        }
        return self.async_show_form(
            step_id="init", data_schema=vol.Schema(schema), errors=errors
        )
