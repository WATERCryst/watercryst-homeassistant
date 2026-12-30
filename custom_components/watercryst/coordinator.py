"""Coordinated polling, conservative commands, and notification handling."""

import asyncio
import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    HomeAssistantError,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    ApiDisabledError,
    AuthenticationError,
    RateLimitError,
    UnsupportedError,
    WatercrystClient,
    WatercrystError,
)
from .const import (
    CONF_CONSUMPTION_INTERVAL,
    CONF_MEASUREMENT_INTERVAL,
    CONF_STATE_INTERVAL,
    DEFAULT_CONSUMPTION_INTERVAL,
    DEFAULT_MEASUREMENT_INTERVAL,
    DEFAULT_PAUSE_DURATION,
    DEFAULT_STATE_INTERVAL,
    DOMAIN,
    HISTORY_CACHE_SECONDS,
    METADATA_INTERVAL,
)
from .models import DeviceInfo, Event, Measurements, State, Statistics

_LOGGER = logging.getLogger(__name__)
_COMMANDS = frozenset(
    {
        "acknowledge_event",
        "enable_absence",
        "disable_absence",
        "pause_leakage_protection",
        "unpause_leakage_protection",
        "start_self_test",
        "start_micro_leakage_measurement",
        "open_water_supply",
        "close_water_supply",
    }
)
_PROTECTION_COMMANDS = _COMMANDS - {"acknowledge_event", "start_self_test"}


@dataclass(frozen=True, slots=True)
class WatercrystData:
    """Independent endpoint health prevents unrelated sensors disappearing."""

    device: DeviceInfo
    state: State
    measurements: Measurements | None = None
    todays_consumption: float | None = None
    total_consumption: float | None = None
    measurements_available: bool = False
    daily_available: bool = False
    total_available: bool = False


type WatercrystConfigEntry = ConfigEntry[WatercrystCoordinator]


def store_key(entry_id: str) -> str:
    """Store local settings outside the replaceable integration directory."""
    return f"{DOMAIN}.{entry_id}"


class WatercrystCoordinator(DataUpdateCoordinator[WatercrystData]):
    """Poll status frequently and slower readings only when they are due."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: WatercrystConfigEntry,
        client: WatercrystClient,
        device: DeviceInfo,
    ) -> None:
        self.client = client
        self.device = device
        self.entry = entry
        self.pause_duration = DEFAULT_PAUSE_DURATION
        self.latest_event: Event | None = None
        self._event_callbacks: list[Callable[[Event], None]] = []
        self._seen_events: deque[tuple[Any, ...]] = deque(maxlen=128)
        self._last_event_timestamp: datetime | None = None
        self._command_lock = asyncio.Lock()
        self._history_lock = asyncio.Lock()
        self._store: Store[dict[str, Any]] = Store(hass, 1, store_key(entry.entry_id))
        self._last_measurements = float("-inf")
        self._last_consumption = float("-inf")
        self._last_metadata = time.monotonic()
        self._history: Statistics | None = None
        self._last_history = float("-inf")
        self._refresh_cancel: Callable[[], None] | None = None
        self._failed_endpoints: set[str] = set()
        self._stopped = False
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=max(
                    DEFAULT_STATE_INTERVAL,
                    int(entry.options.get(CONF_STATE_INTERVAL, DEFAULT_STATE_INTERVAL)),
                )
            ),
            always_update=False,
        )

    @property
    def supports_water_protection(self) -> bool:
        """The metadata endpoint is authoritative for device capabilities."""
        return self.device.has_leakage_protection_system

    async def async_initialize(self) -> None:
        """Restore the local pause duration, without sending a device command."""
        stored = await self._store.async_load()
        if (
            stored
            and type(value := stored.get("pause_duration")) is int
            and 1 <= value <= 4320
        ):
            self.pause_duration = value

    async def async_set_pause_duration(self, value: int) -> None:
        """Change the next pause duration, without changing device protection."""
        if type(value) is not int or not 1 <= value <= 4320:
            raise ValueError("Pause duration must be between 1 and 4320 minutes")
        self.pause_duration = value
        await self._store.async_save({"pause_duration": value})
        self.async_update_listeners()

    @callback
    def async_stop(self) -> None:
        """Cancel delayed work when the entry is unloaded."""
        self._stopped = True
        if self._refresh_cancel:
            self._refresh_cancel()
            self._refresh_cancel = None
        self._event_callbacks.clear()

    @callback
    def async_add_event_listener(
        self, listener: Callable[[Event], None]
    ) -> Callable[[], None]:
        """Subscribe to deduplicated device events."""
        self._event_callbacks.append(listener)

        @callback
        def remove() -> None:
            if listener in self._event_callbacks:
                self._event_callbacks.remove(listener)

        return remove

    @callback
    def async_receive_event(self, event: Event | None) -> None:
        """Ignore retries, older notifications, and malformed empty events."""
        if event is None or event.event_id is None or event.category is None:
            return
        identity = (
            event.event_id,
            event.timestamp,
            event.category,
            event.title if event.timestamp is None else None,
        )
        if identity in self._seen_events:
            return
        if (
            event.timestamp
            and self._last_event_timestamp
            and event.timestamp < self._last_event_timestamp
        ):
            return
        self._seen_events.append(identity)
        self.latest_event = event
        if event.timestamp:
            self._last_event_timestamp = event.timestamp
        for listener in tuple(self._event_callbacks):
            listener(event)

    @callback
    def _schedule_delayed_refresh(self, delay: float = 3) -> None:
        if self._stopped or self._refresh_cancel is not None:
            return

        async def refresh(_now: datetime) -> None:
            self._refresh_cancel = None
            if not self._stopped:
                await self.async_request_refresh()

        self._refresh_cancel = async_call_later(self.hass, delay, refresh)

    async def _optional_read(
        self, endpoint: str, getter: Callable, previous: Any
    ) -> tuple[Any, bool]:
        try:
            value = await getter()
        except AuthenticationError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except WatercrystError:
            if endpoint not in self._failed_endpoints:
                _LOGGER.warning(
                    "WATERCryst %s data is unavailable; retrying on the next interval",
                    endpoint,
                )
                self._failed_endpoints.add(endpoint)
            return previous, False
        if endpoint in self._failed_endpoints:
            _LOGGER.info("WATERCryst %s data recovered", endpoint)
            self._failed_endpoints.remove(endpoint)
        return value, True

    async def _async_update_data(self) -> WatercrystData:
        """A status failure affects the entry; optional endpoint failures do not."""
        now = time.monotonic()
        try:
            state = await self.client.get_state()
        except AuthenticationError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except ApiDisabledError as err:
            raise ConfigEntryError(
                translation_domain=DOMAIN, translation_key="api_disabled"
            ) from err
        except RateLimitError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="rate_limited",
                retry_after=err.retry_after,
            ) from err
        except WatercrystError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="cannot_connect"
            ) from err

        previous = self.data
        measurements = previous.measurements if previous else None
        daily = previous.todays_consumption if previous else None
        total = previous.total_consumption if previous else None
        measurements_ok = previous.measurements_available if previous else False
        daily_ok = previous.daily_available if previous else False
        total_ok = previous.total_available if previous else False
        # A reconnection always refreshes readings, not just status.
        reconnect = previous is not None and not previous.state.online and state.online
        if state.online:
            measurement_interval = max(
                DEFAULT_MEASUREMENT_INTERVAL,
                int(
                    self.entry.options.get(
                        CONF_MEASUREMENT_INTERVAL, DEFAULT_MEASUREMENT_INTERVAL
                    )
                ),
            )
            consumption_interval = max(
                DEFAULT_CONSUMPTION_INTERVAL,
                int(
                    self.entry.options.get(
                        CONF_CONSUMPTION_INTERVAL, DEFAULT_CONSUMPTION_INTERVAL
                    )
                ),
            )
            if (
                self.device.has_temperature_sensor
                or self.device.has_pressure_sensor
                or self.device.has_flow_rate_sensor
            ) and (reconnect or now - self._last_measurements >= measurement_interval):
                measurements, measurements_ok = await self._optional_read(
                    "measurements", self.client.get_measurements, measurements
                )
                self._last_measurements = now
            if self.device.has_flow_rate_sensor and (
                reconnect or now - self._last_consumption >= consumption_interval
            ):
                daily, daily_ok = await self._optional_read(
                    "daily consumption", self.client.get_todays_consumption, daily
                )
                total, total_ok = await self._optional_read(
                    "total consumption", self.client.get_total_consumption, total
                )
                self._last_consumption = now
        else:
            measurements_ok = daily_ok = total_ok = False

        if now - self._last_metadata >= METADATA_INTERVAL:
            device, valid = await self._optional_read(
                "device metadata", self.client.get_device_info, self.device
            )
            self._last_metadata = now
            if valid and device.biocat_serial != self.device.biocat_serial:
                raise ConfigEntryAuthFailed(
                    translation_domain=DOMAIN, translation_key="wrong_device"
                )
            if valid:
                self.device = device
                registry = dr.async_get(self.hass)
                if registered := registry.async_get_device_by_identifier(
                    identifier=(DOMAIN, device.biocat_serial),
                    config_entry_id=self.entry.entry_id,
                ):
                    registry.async_update_device(
                        registered.id,
                        sw_version=device.current_firmware_version,
                        hw_version=device.current_hardware_version,
                        model=device.get_model_name(),
                    )
        self.async_receive_event(state.event)
        return WatercrystData(
            self.device,
            state,
            measurements,
            daily,
            total,
            measurements_ok,
            daily_ok,
            total_ok,
        )

    async def async_execute(self, command: str, **kwargs: Any) -> None:
        """Send a command once; only later device state confirms the effect."""
        if command not in _COMMANDS:
            raise ValueError("Unsupported command")
        async with self._command_lock:
            if (
                self._stopped
                or not self.last_update_success
                or not self.data
                or not self.data.state.online
            ):
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="device_offline"
                )
            if command in _PROTECTION_COMMANDS and not self.supports_water_protection:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="not_supported"
                )
            try:
                await getattr(self.client, command)(**kwargs)
            except AuthenticationError as err:
                self.entry.async_start_reauth(self.hass)
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="invalid_auth"
                ) from err
            except ApiDisabledError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="api_disabled"
                ) from err
            except RateLimitError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="rate_limited"
                ) from err
            except UnsupportedError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="not_supported"
                ) from err
            except WatercrystError as err:
                # The command may have arrived: reconcile, never retry it blindly.
                self._schedule_delayed_refresh()
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="command_uncertain"
                ) from err
            self._schedule_delayed_refresh()

    async def async_get_daily_statistics(self) -> Statistics:
        """Fetch history on demand, with a shared cache and concurrency lock."""
        if not self.device.has_flow_rate_sensor:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="not_supported"
            )
        async with self._history_lock:
            if (
                self._history is not None
                and time.monotonic() - self._last_history < HISTORY_CACHE_SECONDS
            ):
                return self._history
            try:
                self._history = await self.client.get_daily_statistics()
            except AuthenticationError as err:
                self.entry.async_start_reauth(self.hass)
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="invalid_auth"
                ) from err
            except WatercrystError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="history_unavailable"
                ) from err
            self._last_history = time.monotonic()
            return self._history
