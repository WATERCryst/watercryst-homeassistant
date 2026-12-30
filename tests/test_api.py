"""Exercise the real client through httpx2's in-memory transport, no cloud I/O."""

import asyncio
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from unittest.mock import patch

import httpx2
import pytest

from custom_components.watercryst import api
from custom_components.watercryst.api import (
    ApiDisabledError,
    AuthenticationError,
    CommunicationError,
    InvalidResponseError,
    RateLimitError,
    UnsupportedError,
    WatercrystClient,
)

API_KEY = "do-not-log-this-test-key"


@pytest.fixture(autouse=True)
def no_request_spacing():
    """Rate-limit timing gets its own test; keep other contract tests fast."""
    with patch.object(api, "MIN_REQUEST_INTERVAL", 0):
        yield


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("get_device_info", "/v1/device", {"biocatSerial": "BSN-42"}),
        ("get_state", "/v1/state", {"online": True, "mode": {"id": "WT"}}),
        ("get_measurements", "/v1/measurements/direct", {"flowRate": 3.2}),
        ("get_todays_consumption", "/v1/statistics/cumulative/daily", 42.5),
        ("get_total_consumption", "/v1/statistics/cumulative/total", 1001.3),
        ("get_daily_statistics", "/v1/statistics/daily/direct", {"entries": []}),
    ],
)
async def test_read_endpoints_and_auth(method, path, payload) -> None:
    requests = []

    def handler(request):
        requests.append(request)
        assert request.url.scheme == "https"
        assert request.url.host == "appapi.watercryst.com"
        assert request.url.path == path
        assert request.headers["X-API-KEY"] == API_KEY
        assert request.headers["Accept"] == "application/json"
        assert request.extensions["timeout"]["read"] == 20.0
        assert request.method == "GET"
        if method == "get_state":
            assert dict(request.url.params) == {"locale": "en", "format": "plain"}
        return httpx2.Response(200, json=payload)

    async with httpx2.AsyncClient(
        **api.client_options(), transport=httpx2.MockTransport(handler)
    ) as http:
        client = WatercrystClient(http, f" {API_KEY} ")
        await getattr(client, method)()
        assert len(requests) == 1
        assert not http.is_closed
        assert client.requests_in_window == 1


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("acknowledge_event", "/v1/ackevent"),
        ("enable_absence", "/v1/absence/enable"),
        ("disable_absence", "/v1/absence/disable"),
        ("unpause_leakage_protection", "/v1/leakageprotection/unpause"),
        ("start_self_test", "/v1/selftest"),
        ("start_micro_leakage_measurement", "/v1/mlmeasurement/start"),
        ("open_water_supply", "/v1/watersupply/open"),
        ("close_water_supply", "/v1/watersupply/close"),
    ],
)
async def test_command_endpoints(method, path) -> None:
    requests = []

    def handler(request):
        requests.append(request)
        assert request.url.path == path
        return httpx2.Response(200)

    async with httpx2.AsyncClient(
        **api.client_options(), transport=httpx2.MockTransport(handler)
    ) as http:
        assert await getattr(WatercrystClient(http, API_KEY), method)() is None
    assert len(requests) == 1


@pytest.mark.parametrize("minutes", [1, 60, 4320])
async def test_pause_limits_are_sent_as_query_parameters(minutes) -> None:
    def handler(request):
        assert request.url.path == "/v1/leakageprotection/pause"
        assert dict(request.url.params) == {"minutes": str(minutes)}
        return httpx2.Response(200)

    async with httpx2.AsyncClient(
        **api.client_options(), transport=httpx2.MockTransport(handler)
    ) as http:
        await WatercrystClient(http, API_KEY).pause_leakage_protection(minutes)


@pytest.mark.parametrize("minutes", [0, -1, 4321, True, 1.0, "30", None])
async def test_invalid_pause_never_sends_request(minutes) -> None:
    def handler(request):
        pytest.fail("Invalid pause must be rejected before cloud I/O")

    async with httpx2.AsyncClient(
        **api.client_options(), transport=httpx2.MockTransport(handler)
    ) as http:
        with pytest.raises(ValueError):
            await WatercrystClient(http, API_KEY).pause_leakage_protection(minutes)


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (400, UnsupportedError),
        (401, AuthenticationError),
        (403, ApiDisabledError),
        (404, CommunicationError),
        (500, CommunicationError),
        (503, CommunicationError),
    ],
)
async def test_status_errors_are_typed_and_redacted(status, error) -> None:
    def handler(request):
        return httpx2.Response(status, json={"error": API_KEY})

    async with httpx2.AsyncClient(
        **api.client_options(), transport=httpx2.MockTransport(handler)
    ) as http:
        with pytest.raises(error) as caught:
            await WatercrystClient(http, API_KEY).get_state()
    assert API_KEY not in str(caught.value)


async def test_redirect_is_never_followed_with_credentials() -> None:
    requests = []

    def handler(request):
        requests.append(request)
        return httpx2.Response(
            302, headers={"Location": "https://untrusted.example/collect"}
        )

    async with httpx2.AsyncClient(
        **api.client_options(),
        transport=httpx2.MockTransport(handler),
    ) as http:
        with pytest.raises(CommunicationError):
            await WatercrystClient(http, API_KEY).enable_absence()
    assert len(requests) == 1
    assert requests[0].url.host == "appapi.watercryst.com"


@pytest.mark.parametrize(
    "method",
    ["get_state", "open_water_supply", "close_water_supply", "start_self_test"],
)
async def test_timeout_does_not_replay_commands(method) -> None:
    requests = []

    def handler(request):
        requests.append(request)
        raise httpx2.ReadTimeout(API_KEY, request=request)

    async with httpx2.AsyncClient(
        **api.client_options(), transport=httpx2.MockTransport(handler)
    ) as http:
        with pytest.raises(CommunicationError) as error:
            await getattr(WatercrystClient(http, API_KEY), method)()
    assert len(requests) == 1
    assert API_KEY not in str(error.value)
    assert error.value.__suppress_context__


async def test_task_cancellation_propagates_and_releases_lock() -> None:
    entered = asyncio.Event()
    can_finish = asyncio.Event()
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            entered.set()
            await can_finish.wait()
        return httpx2.Response(200, json={"online": True})

    async with httpx2.AsyncClient(
        **api.client_options(), transport=httpx2.MockTransport(handler)
    ) as http:
        client = WatercrystClient(http, API_KEY)
        task = asyncio.create_task(client.get_state())
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert (await client.get_state()).online is True


@pytest.mark.parametrize("header", ["120", "120.5"])
async def test_429_cooldown_shared_by_reads_and_commands(header) -> None:
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx2.Response(429, headers={"Retry-After": header})

    async with httpx2.AsyncClient(
        **api.client_options(), transport=httpx2.MockTransport(handler)
    ) as http:
        client = WatercrystClient(http, API_KEY)
        with pytest.raises(RateLimitError) as error:
            await client.get_state()
        assert error.value.retry_after == float(header)
        assert 119 <= client.retry_after <= 121
        with pytest.raises(RateLimitError):
            await client.close_water_supply()
        assert calls == 1
        client._blocked_until = time.monotonic() - 1
        with pytest.raises(RateLimitError):
            await client.get_state()
        assert calls == 2


@pytest.mark.parametrize("header", [None, "not-a-date", "nan", "inf", "-12"])
async def test_bad_retry_after_uses_safe_quota_window(header) -> None:
    assert await retry_seconds(header) == 900


async def retry_seconds(header):
    def handler(req):
        return httpx2.Response(429, headers={"Retry-After": header} if header else {})

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as http:
        with pytest.raises(RateLimitError) as err:
            await WatercrystClient(http, API_KEY).get_state()
        return err.value.retry_after


async def test_http_date_retry_after() -> None:
    future = datetime.now(UTC) + timedelta(seconds=120)
    seconds = await retry_seconds(format_datetime(future, usegmt=True))
    assert 118 <= seconds <= 120
    assert await retry_seconds("0") == 1


async def test_local_quota_preserves_reserve_and_expires() -> None:
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx2.Response(200, json={"online": True})

    async with httpx2.AsyncClient(
        **api.client_options(), transport=httpx2.MockTransport(handler)
    ) as http:
        client = WatercrystClient(http, API_KEY)
        now = time.monotonic()
        client._request_times = deque([now] * api.REQUEST_BUDGET)
        with pytest.raises(RateLimitError) as error:
            await client.get_state()
        assert 899 <= error.value.retry_after <= 900
        assert calls == 0
        assert client.requests_in_window == api.REQUEST_BUDGET
        client._request_times = deque([now - 901] * api.REQUEST_BUDGET)
        assert client.requests_in_window == 0
        await client.get_state()
        assert calls == 1


async def test_request_spacing_and_serialization() -> None:
    active = 0
    maximum_active = 0

    async def handler(request):
        nonlocal active, maximum_active
        active += 1
        maximum_active = max(maximum_active, active)
        await asyncio.sleep(0.005)
        active -= 1
        return httpx2.Response(200)

    async with httpx2.AsyncClient(
        **api.client_options(), transport=httpx2.MockTransport(handler)
    ) as http:
        client = WatercrystClient(http, API_KEY)
        with patch.object(api, "MIN_REQUEST_INTERVAL", 0.02):
            await asyncio.gather(
                client.enable_absence(),
                client.disable_absence(),
                client.close_water_supply(),
            )
    assert maximum_active == 1
    # The client spaces dispatches. HTTPX may take a variable amount of time
    # to build a request before the test transport sees it.
    starts = list(client._request_times)
    assert len(starts) == 3
    assert all(
        later - earlier >= 0.019
        for earlier, later in zip(starts, starts[1:], strict=False)
    )


@pytest.mark.parametrize("content", [b"", b"not json", b'{"online":', b"\xff"])
async def test_invalid_json_never_becomes_measurements(content) -> None:
    async with httpx2.AsyncClient(
        **api.client_options(),
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(200, content=content)
        ),
    ) as http:
        with pytest.raises(InvalidResponseError):
            await WatercrystClient(http, API_KEY).get_state()


@pytest.mark.parametrize(
    ("method", "payload"),
    [
        ("get_state", {}),
        ("get_state", {"online": "true"}),
        ("get_device_info", {}),
        ("get_measurements", {"error": "offline"}),
        ("get_todays_consumption", True),
        ("get_total_consumption", float("nan")),
        ("get_daily_statistics", {"entries": [{"consumption": 1}]}),
    ],
)
async def test_invalid_models_map_to_safe_api_exception(method, payload) -> None:
    # json.dumps permits NaN so test the parser's explicit finite-value guard.
    import json

    async with httpx2.AsyncClient(
        **api.client_options(),
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(200, content=json.dumps(payload))
        ),
    ) as http:
        with pytest.raises(InvalidResponseError):
            await getattr(WatercrystClient(http, API_KEY), method)()


@pytest.mark.parametrize(
    "length", [str(api.MAX_RESPONSE_BYTES + 1), "-1", "not-a-number"]
)
async def test_declared_response_size_is_bounded(length) -> None:
    async with httpx2.AsyncClient(
        **api.client_options(),
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(
                200, headers={"Content-Length": length}, content=b"{}"
            )
        ),
    ) as http:
        with pytest.raises(InvalidResponseError):
            await WatercrystClient(http, API_KEY).get_state()


async def test_streamed_response_size_is_bounded() -> None:
    class LargeStream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            yield b" " * (api.MAX_RESPONSE_BYTES // 2)
            yield b" " * (api.MAX_RESPONSE_BYTES // 2 + 1)

    async with httpx2.AsyncClient(
        **api.client_options(),
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(200, stream=LargeStream())
        ),
    ) as http:
        with pytest.raises(InvalidResponseError):
            await WatercrystClient(http, API_KEY).get_state()


@pytest.mark.parametrize("key", ["", " ", None, 123])
def test_blank_api_key_is_rejected(key) -> None:
    with pytest.raises(ValueError):
        WatercrystClient(None, key)


async def test_entire_stream_has_a_deadline_and_is_closed() -> None:
    """A peer sending tiny chunks must not extend the operation indefinitely."""
    closed = asyncio.Event()

    class SlowStream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            yield b"{"
            await asyncio.Event().wait()

        async def aclose(self):
            closed.set()

    async with httpx2.AsyncClient(
        **api.client_options(),
        transport=httpx2.MockTransport(
            lambda request: httpx2.Response(200, stream=SlowStream())
        ),
    ) as http:
        client = WatercrystClient(http, API_KEY)
        with patch.object(api, "REQUEST_TIMEOUT", 0.02):
            with pytest.raises(CommunicationError):
                await client.get_state()
        assert closed.is_set()


async def test_pyocat_full_entry(hass, config_entry):
    """Test the entire setup with real pyocat models and fixture HTTP bodies."""
    from pathlib import Path

    from homeassistant.helpers import entity_registry as er

    root = Path(__file__).parent / "fixtures"
    fixtures = {
        k: (root / (k + ".json")).read_bytes()
        for k in ("device_info", "state", "measurements")
    }
    bodies = {
        "/v1/device": fixtures["device_info"],
        "/v1/state": fixtures["state"],
        "/v1/measurements/direct": fixtures["measurements"],
        "/v1/statistics/cumulative/daily": b"31.11",
        "/v1/statistics/cumulative/total": b"532.34",
    }

    def handler(request):
        return httpx2.Response(200, content=bodies[request.url.path])

    with patch("custom_components.watercryst.get_async_client") as get_client:
        async with httpx2.AsyncClient(
            **api.client_options(), transport=httpx2.MockTransport(handler)
        ) as http:
            get_client.return_value = http
            config_entry.add_to_hass(hass)
            assert await hass.config_entries.async_setup(config_entry.entry_id)
            await hass.async_block_till_done()
            assert config_entry.runtime_data.data.state.mode.id == "water_treatment"
            assert config_entry.runtime_data.data.total_consumption == 532.34
            entries = er.async_entries_for_config_entry(
                er.async_get(hass), config_entry.entry_id
            )
            assert len(entries) == 25
            assert await hass.config_entries.async_unload(config_entry.entry_id)


@pytest.mark.parametrize(
    ("method", "body"),
    [
        ("get_state", {"online": True, "mode": {"id": "SU"}}),
        ("get_state", {"online": True, "event": {"timestamp": "2026-01-01T10:00:00"}}),
        ("get_measurements", {"waterTapVolume": 3}),
        ("get_measurements", {"waterTemp": 23.7}),
    ],
)
async def test_pyocat_client_compatibility(method, body):
    """Make upstream incompatibilities visible when the dependency is updated."""
    async with httpx2.AsyncClient(
        **api.client_options(),
        transport=httpx2.MockTransport(lambda req: httpx2.Response(200, json=body)),
    ) as http:
        result = await getattr(WatercrystClient(http, API_KEY), method)()
        if "mode" in body:
            assert result.mode.id == "start_up"
        elif "event" in body:
            assert result.event.timestamp == datetime(2026, 1, 1, 10, tzinfo=UTC)
        elif "waterTapVolume" in body:
            assert result.last_water_tap_volume == 3
        else:
            assert result.water_temp == 23.7


async def test_unknown_codes_survive_pyocat_normalization():
    body = {"online": True, "mode": {"id": "ZX"}, "mlState": "future-test"}
    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(lambda req: httpx2.Response(200, json=body))
    ) as http:
        state = await WatercrystClient(http, API_KEY).get_state()
    assert state.mode.id == state.ml_state == "unknown"
    assert state.mode.raw_id == "ZX"
    assert state.raw_ml_state == "future-test"


async def test_duplicate_online_does_not_confirm_connectivity():
    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(
            lambda req: httpx2.Response(200, content=b'{"online":false,"online":true}')
        )
    ) as http:
        with pytest.raises(InvalidResponseError):
            await WatercrystClient(http, API_KEY).get_state()


@pytest.mark.parametrize("status", [403, 500])
async def test_close_rejected_or_uncertain(hass, config_entry, status):
    """Check the device command through the coordinator and installed wheel."""
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.watercryst.coordinator import WatercrystCoordinator
    from custom_components.watercryst.models import DeviceInfo

    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path == "/v1/state":
            return httpx2.Response(200, json={"online": True, "mode": {"id": "WT"}})
        return httpx2.Response(status)

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as http:
        device = DeviceInfo(
            biocat_serial=config_entry.unique_id, has_leakage_protection_system=True
        )
        coordinator = WatercrystCoordinator(
            hass, config_entry, WatercrystClient(http, API_KEY), device
        )
        await coordinator.async_refresh()
        with patch.object(coordinator, "_schedule_delayed_refresh") as refresh:
            with pytest.raises(HomeAssistantError) as err:
                await coordinator.async_execute("close_water_supply")
            assert err.value.translation_key == (
                "api_disabled" if status == 403 else "command_uncertain"
            )
            assert refresh.call_count == int(status == 500)
        assert coordinator.data.state.mode.id == "water_treatment"
        assert paths == ["/v1/state", "/v1/watersupply/close"]
        coordinator.async_stop()
