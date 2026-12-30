"""Asynchronous, quota-aware client for the non-legacy myBIOCAT API.

All requests use the fixed HTTPS origin. Side-effectful GET requests are sent
exactly once: a network timeout does not establish whether a device received a
command, so the caller must reconcile through /state instead of blindly retrying.
The injected HTTP client belongs to Home Assistant and is never closed here.
"""

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any, TypeVar

import httpx2
import pyocat
from homeassistant.core import HomeAssistant
from homeassistant.helpers.httpx_client import create_async_httpx_client
from homeassistant.helpers.singleton import singleton

from .models import (
    DeviceInfo,
    Measurements,
    ModelError,
    State,
    Statistics,
    parse_number,
)

REQUEST_TIMEOUT = 20.0
MAX_RESPONSE_BYTES = 512 * 1024
REQUEST_BUDGET = 180
RATE_WINDOW = 900.0
MIN_REQUEST_INTERVAL = 0.125
DEFAULT_RETRY_AFTER = 900.0


class WatercrystError(Exception):
    """Base API error with a safe, fixed message."""


class AuthenticationError(WatercrystError):
    """The API key is invalid or has expired (HTTP 401)."""


class ApiDisabledError(WatercrystError):
    """The API or endpoint was disabled (HTTP 403)."""


class UnsupportedError(WatercrystError):
    """This operation is not supported by this device (HTTP 400)."""


class CommunicationError(WatercrystError):
    """The request did not complete successfully."""


class InvalidResponseError(WatercrystError):
    """A response cannot safely be represented as device data."""


class RateLimitError(WatercrystError):
    """Requests must wait for the local or server quota window."""

    def __init__(self, retry_after: float = DEFAULT_RETRY_AFTER) -> None:
        self.retry_after = max(1.0, retry_after)
        super().__init__("WATERCryst API quota exceeded")


T = TypeVar("T")


def client_options() -> dict[str, Any]:
    """Options for the integration-scoped HA-managed session."""
    return dict(
        timeout=REQUEST_TIMEOUT,
        follow_redirects=False,
        headers={"Accept": "application/json", "Accept-Encoding": "identity"},
    )


@singleton("watercryst_http_client")
def get_async_client(hass: HomeAssistant) -> httpx2.AsyncClient:
    """Create one managed session for all entries and config flows."""
    return create_async_httpx_client(hass, **client_options())


class WatercrystClient:
    """One serialized API client per configured BIOCAT device."""

    def __init__(self, http_client: httpx2.AsyncClient, api_key: str) -> None:
        if not isinstance(api_key, str) or not api_key.strip():
            raise ValueError("An API key is required")
        self._api = pyocat.AsyncApiClient(
            pyocat.AsyncAuth(
                http_client,
                api_key.strip(),
                timeout=REQUEST_TIMEOUT,
                max_response_bytes=MAX_RESPONSE_BYTES,
            )
        )
        self._request_lock = asyncio.Lock()
        self._request_times: deque[float] = deque()
        self._blocked_until = 0.0

    @property
    def retry_after(self) -> float:
        """Seconds left in the shared server backoff window."""
        return max(0.0, self._blocked_until - time.monotonic())

    @property
    def requests_in_window(self) -> int:
        """Expose quota usage without exposing credentials."""
        self._prune_window(time.monotonic())
        return len(self._request_times)

    def _prune_window(self, now: float) -> None:
        while self._request_times and self._request_times[0] <= now - RATE_WINDOW:
            self._request_times.popleft()

    async def _call(self, operation: Callable[..., Awaitable[T]], **kwargs: Any) -> T:
        """Serialize pyocat calls and apply the device quota."""
        async with self._request_lock:
            now = time.monotonic()
            if self._blocked_until > now:
                raise RateLimitError(self._blocked_until - now)
            self._prune_window(now)
            if len(self._request_times) >= REQUEST_BUDGET:
                raise RateLimitError(self._request_times[0] + RATE_WINDOW - now)
            if self._request_times:
                delay = self._request_times[-1] + MIN_REQUEST_INTERVAL - now
                if delay > 0:
                    await asyncio.sleep(delay)
            self._request_times.append(time.monotonic())
            try:
                async with asyncio.timeout(REQUEST_TIMEOUT):
                    return await operation(**kwargs)
            except pyocat.WTCApiBadRequestError:
                raise UnsupportedError("Operation unsupported") from None
            except pyocat.WTCApiUnauthorizedError:
                raise AuthenticationError("Invalid credentials") from None
            except pyocat.WTCApiDisabledError:
                raise ApiDisabledError("API disabled") from None
            except pyocat.WTCApiQuotaExceededError as err:
                retry = (
                    max(1.0, err.retry_after)
                    if err.retry_after is not None
                    else DEFAULT_RETRY_AFTER
                )
                self._blocked_until = time.monotonic() + retry
                raise RateLimitError(retry) from None
            except (
                pyocat.WTCApiValidationError,
                ValueError,
                RecursionError,
                OverflowError,
            ):
                raise InvalidResponseError("Invalid API response") from None
            except pyocat.WTCApiError, TimeoutError, OSError, httpx2.HTTPError:
                raise CommunicationError(
                    "Unable to communicate with WATERCryst"
                ) from None

    async def _read(
        self,
        operation: Callable[..., Awaitable[Any]],
        parser: Callable[[Any], T],
        **kwargs: Any,
    ) -> T:
        result = await self._call(operation, **kwargs)
        try:
            if isinstance(result, float):
                return parser(result)
            return parser(
                result.model_dump(mode="json", by_alias=True, exclude_unset=True)
            )
        except ModelError:
            raise InvalidResponseError("Invalid WATERCryst response data") from None

    async def get_device_info(self) -> DeviceInfo:
        return await self._read(self._api.get_device_info, DeviceInfo.from_dict)

    async def get_state(self) -> State:
        result = await self._call(self._api.get_state, locale="en", format="plain")
        try:
            state = State.from_dict(
                result.model_dump(mode="json", by_alias=True, exclude_unset=True)
            )
        except ModelError:
            raise InvalidResponseError("Invalid WATERCryst response data") from None
        # pyocat intentionally excludes raw codes from its normalized dumps.
        # Preserve them separately without changing the normalized state.
        if state.mode and state.mode.id == "unknown" and result.mode.raw_id:
            state = replace(state, mode=replace(state.mode, raw_id=result.mode.raw_id))
        if state.ml_state == "unknown" and result.raw_ml_state:
            state = replace(state, raw_ml_state=result.raw_ml_state)
        return state

    async def get_measurements(self) -> Measurements:
        return await self._read(self._api.get_measurements, Measurements.from_dict)

    async def get_todays_consumption(self) -> float:
        return await self._read(self._api.get_todays_consumption, parse_number)

    async def get_total_consumption(self) -> float:
        return await self._read(self._api.get_total_consumption, parse_number)

    async def get_daily_statistics(self) -> Statistics:
        return await self._read(self._api.get_daily_statistics, Statistics.from_dict)

    async def acknowledge_event(self) -> None:
        await self._call(self._api.acknowledge_event)

    async def enable_absence(self) -> None:
        await self._call(self._api.enable_absence)

    async def disable_absence(self) -> None:
        await self._call(self._api.disable_absence)

    async def pause_leakage_protection(self, minutes: int) -> None:
        if type(minutes) is not int or not 1 <= minutes <= 4320:
            raise ValueError("Invalid pause duration")
        await self._call(self._api.pause_leakage_protection, minutes=minutes)

    async def unpause_leakage_protection(self) -> None:
        await self._call(self._api.unpause_leakage_protection)

    async def start_self_test(self) -> None:
        await self._call(self._api.start_self_test)

    async def start_micro_leakage_measurement(self) -> None:
        await self._call(self._api.start_micro_leakage_measurement)

    async def open_water_supply(self) -> None:
        await self._call(self._api.open_water_supply)

    async def close_water_supply(self) -> None:
        await self._call(self._api.close_water_supply)
