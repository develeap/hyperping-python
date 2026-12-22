"""Resilience regressions: write-retry safety, breaker recovery, error wrapping, pagination cap."""

import asyncio
import time
from unittest.mock import patch

import httpcore2
import httpx
import pytest
import respx

from hyperping._async_client import AsyncHyperpingClient
from hyperping.client import CircuitBreakerConfig, HyperpingClient, RetryConfig
from hyperping.endpoints import API_BASE, Endpoint
from hyperping.exceptions import HyperpingAPIError, HyperpingNotFoundError
from hyperping.models import MonitorCreate

FAST = RetryConfig(max_retries=2, initial_delay=0.0, max_delay=0.0)
MON = {"uuid": "mon_1", "name": "a", "url": "https://a.example"}


def _sync(**kw):
    kw.setdefault("retry_config", FAST)
    return HyperpingClient(api_key="sk_test_key", base_url=API_BASE, **kw)


def _async(**kw):
    kw.setdefault("retry_config", FAST)
    return AsyncHyperpingClient(api_key="sk_test_key", base_url=API_BASE, **kw)


async def _call_sync(c, method, *a, **kw):
    return getattr(c, method)(*a, **kw)


async def _call_async(c, method, *a, **kw):
    return await getattr(c, method)(*a, **kw)


@pytest.fixture(params=["sync", "async"])
def flavour(request):
    """Yield (client_factory, call) so each test runs against both clients."""
    return (_sync, _call_sync) if request.param == "sync" else (_async, _call_async)


async def _close(c):
    r = c.close()
    if asyncio.iscoroutine(r):
        await r


# ==================== C1: writes are not retried blindly ====================


class TestWriteRetrySafety:
    @respx.mock
    async def test_post_not_retried_on_503(self, flavour):
        make, call = flavour
        route = respx.post(f"{API_BASE}{Endpoint.MONITORS}").mock(
            return_value=httpx.Response(503, json={"error": "x"})
        )
        c = make()
        with pytest.raises(HyperpingAPIError):
            await call(c, "create_monitor", MonitorCreate(name="a", url="https://a.example"))
        assert route.call_count == 1
        await _close(c)

    @respx.mock
    async def test_post_not_retried_on_read_timeout(self, flavour):
        make, call = flavour
        route = respx.post(f"{API_BASE}{Endpoint.INCIDENTS}").mock(
            side_effect=httpcore2.ReadTimeout("t")
        )
        c = make()
        with pytest.raises(HyperpingAPIError):
            await _raw(c, "POST", Endpoint.INCIDENTS)
        assert route.call_count == 1
        await _close(c)

    @respx.mock
    async def test_post_retried_on_connect_error(self, flavour):
        make, _ = flavour
        route = respx.post(f"{API_BASE}{Endpoint.INCIDENTS}").mock(
            side_effect=[httpcore2.ConnectError("refused"), httpx.Response(200, json={"ok": 1})]
        )
        c = make()
        assert await _raw(c, "POST", Endpoint.INCIDENTS) == {"ok": 1}
        assert route.call_count == 2
        await _close(c)

    @respx.mock
    async def test_post_retried_on_429(self, flavour):
        make, _ = flavour
        route = respx.post(f"{API_BASE}{Endpoint.INCIDENTS}").mock(
            side_effect=[
                httpx.Response(429, headers={"Retry-After": "0"}, json={}),
                httpx.Response(200, json={"ok": 1}),
            ]
        )
        c = make()
        assert await _raw(c, "POST", Endpoint.INCIDENTS) == {"ok": 1}
        assert route.call_count == 2
        await _close(c)

    @respx.mock
    @pytest.mark.parametrize("method", ["GET", "PUT", "DELETE"])
    async def test_idempotent_methods_still_retried(self, flavour, method):
        make, _ = flavour
        route = respx.route(method=method, url=f"{API_BASE}/v1/thing").mock(
            side_effect=[httpx.Response(503, json={}), httpx.Response(200, json={"ok": 1})]
        )
        c = make()
        assert await _raw(c, method, "/v1/thing") == {"ok": 1}
        assert route.call_count == 2
        await _close(c)

    @respx.mock
    async def test_idempotent_read_timeout_retried(self, flavour):
        make, _ = flavour
        route = respx.get(f"{API_BASE}/v1/thing").mock(
            side_effect=[httpcore2.ReadTimeout("t"), httpx.Response(200, json={"ok": 1})]
        )
        c = make()
        assert await _raw(c, "GET", "/v1/thing") == {"ok": 1}
        assert route.call_count == 2
        await _close(c)

    @respx.mock
    @pytest.mark.parametrize("method", ["POST", "PATCH"])
    async def test_opt_in_retries_non_idempotent(self, flavour, method):
        make, _ = flavour
        route = respx.route(method=method, url=f"{API_BASE}/v1/thing").mock(
            side_effect=[httpx.Response(503, json={}), httpx.Response(200, json={"ok": 1})]
        )
        c = make(
            retry_config=RetryConfig(
                max_retries=2, initial_delay=0.0, max_delay=0.0, retry_non_idempotent=True
            )
        )
        assert await _raw(c, method, "/v1/thing") == {"ok": 1}
        assert route.call_count == 2
        await _close(c)


async def _raw(c, method, path, **kw):
    r = c._request(method, path, **kw)
    return await r if asyncio.iscoroutine(r) else r


# ==================== C2: breaker never sticks in HALF_OPEN ====================


class TestBreakerRecovery:
    @respx.mock
    async def test_4xx_in_half_open_closes_breaker(self, flavour):
        make, _ = flavour
        c = make(
            retry_config=RetryConfig(max_retries=0),
            circuit_breaker_config=CircuitBreakerConfig(failure_threshold=1, recovery_timeout=0.05),
        )
        respx.get(f"{API_BASE}/v1/boom").mock(return_value=httpx.Response(500, json={}))
        respx.get(f"{API_BASE}/v1/missing").mock(return_value=httpx.Response(404, json={}))
        respx.get(f"{API_BASE}/v1/ok").mock(return_value=httpx.Response(200, json={"ok": 1}))
        with pytest.raises(HyperpingAPIError):
            await _raw(c, "GET", "/v1/boom")
        await asyncio.sleep(0.1)
        for _ in range(3):
            with pytest.raises(HyperpingNotFoundError):
                await _raw(c, "GET", "/v1/missing")
        assert c.circuit_breaker.state.value == "closed"
        assert await _raw(c, "GET", "/v1/ok") == {"ok": 1}
        await _close(c)

    async def test_unexpected_exception_releases_trial_slot(self, flavour):
        make, _ = flavour
        c = make(
            retry_config=RetryConfig(max_retries=0),
            circuit_breaker_config=CircuitBreakerConfig(failure_threshold=1, recovery_timeout=0.0),
        )
        c.circuit_breaker.record_failure()
        boom = RuntimeError("boom")
        target = "_client"
        with patch.object(getattr(c, target), "request", side_effect=boom):
            with pytest.raises(RuntimeError):
                await _raw(c, "GET", "/v1/x")
            with pytest.raises(RuntimeError):  # slot was released, so the call is admitted again
                await _raw(c, "GET", "/v1/x")
        await _close(c)

    async def test_cancellation_releases_trial_slot(self):
        c = _async(
            retry_config=RetryConfig(max_retries=0),
            circuit_breaker_config=CircuitBreakerConfig(failure_threshold=1, recovery_timeout=0.0),
        )
        c.circuit_breaker.record_failure()

        async def hang(*a, **kw):
            await asyncio.sleep(10)

        with patch.object(c._client, "request", side_effect=hang):
            task = asyncio.ensure_future(c._request("GET", "/v1/x"))
            await asyncio.sleep(0.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert c.circuit_breaker.call_allowed()
        await c.close()

    def test_half_open_transition_counts_as_trial_call(self):
        from hyperping._circuit_breaker import CircuitBreaker

        b = CircuitBreaker(CircuitBreakerConfig(failure_threshold=1, recovery_timeout=0.0))
        b.record_failure()
        assert b.call_allowed() is True
        assert b.call_allowed() is False  # only one trial with half_open_max_calls=1

    def test_recovery_uses_monotonic_clock(self):
        from hyperping._circuit_breaker import CircuitBreaker

        b = CircuitBreaker(CircuitBreakerConfig(failure_threshold=1, recovery_timeout=60.0))
        b.record_failure()
        with patch("hyperping._circuit_breaker.time.time", return_value=time.time() + 3600):
            assert b.call_allowed() is False  # wall-clock jumps must not matter


# ==================== M1: SDK exceptions only ====================


class TestErrorWrapping:
    @respx.mock
    async def test_non_json_200_raises_sdk_error(self, flavour):
        make, call = flavour
        respx.get(f"{API_BASE}{Endpoint.MONITORS}").mock(
            return_value=httpx.Response(200, text="<html>gateway</html>")
        )
        c = make()
        with pytest.raises(HyperpingAPIError) as ei:
            await call(c, "list_monitors")
        assert isinstance(ei.value.__cause__, ValueError)
        assert "gateway" not in str(ei.value)
        await _close(c)

    @respx.mock
    async def test_wrong_shape_raises_sdk_error(self, flavour):
        make, call = flavour
        respx.get(f"{API_BASE}{Endpoint.MONITORS}/abc").mock(
            return_value=httpx.Response(200, json=[1])
        )
        c = make()
        with pytest.raises(HyperpingAPIError):
            await call(c, "get_monitor", "abc")
        await _close(c)

    @respx.mock
    async def test_missing_field_raises_sdk_error_without_leaking_input(self, flavour):
        make, call = flavour
        respx.get(f"{API_BASE}{Endpoint.MONITORS}/abc").mock(
            return_value=httpx.Response(200, json={"name": "SECRETVALUE"})
        )
        c = make()
        with pytest.raises(HyperpingAPIError) as ei:
            await call(c, "get_monitor", "abc")
        assert "SECRETVALUE" not in str(ei.value)
        assert ei.value.__cause__ is not None
        await _close(c)

    @respx.mock
    async def test_invalid_outage_action_raises_sdk_error(self, flavour):
        make, call = flavour
        respx.post(f"{API_BASE}{Endpoint.OUTAGES}/out_1/acknowledge").mock(
            return_value=httpx.Response(200, json={})
        )
        c = make()
        with pytest.raises(HyperpingAPIError):
            await call(c, "acknowledge_outage", "out_1")
        await _close(c)


class TestListShapeGuard:
    @respx.mock
    @pytest.mark.parametrize("bad", [3, "oops", {"a": 1}])
    async def test_non_list_raises_sdk_error(self, flavour, bad):
        make, call = flavour
        respx.get(f"{API_BASE}{Endpoint.MONITORS}").mock(
            return_value=httpx.Response(200, json={"monitors": bad})
        )
        c = make()
        with pytest.raises(HyperpingAPIError):
            await call(c, "list_monitors")
        await _close(c)

    @respx.mock
    async def test_null_monitors_is_empty(self, flavour):
        make, call = flavour
        respx.get(f"{API_BASE}{Endpoint.MONITORS}").mock(
            return_value=httpx.Response(200, json={"monitors": None})
        )
        c = make()
        assert await call(c, "list_monitors") == []
        await _close(c)

    @respx.mock
    async def test_paginated_null_items_stops(self, flavour):
        make, call = flavour
        respx.get(f"{API_BASE}{Endpoint.OUTAGES}").mock(
            return_value=httpx.Response(200, json={"outages": None, "hasNextPage": True})
        )
        c = make()
        assert await call(c, "list_outages") == []
        await _close(c)

    @respx.mock
    async def test_paginated_non_list_raises(self, flavour):
        make, call = flavour
        respx.get(f"{API_BASE}{Endpoint.OUTAGES}").mock(
            return_value=httpx.Response(200, json={"outages": 3, "hasNextPage": True})
        )
        c = make()
        with pytest.raises(HyperpingAPIError):
            await call(c, "list_outages")
        await _close(c)

    @respx.mock
    @pytest.mark.parametrize("bad", ["oops", {"a": 1}, 3])
    async def test_reports_non_list_monitors_raises(self, flavour, bad):
        make, call = flavour
        respx.get(f"{API_BASE}{Endpoint.REPORTS}").mock(
            return_value=httpx.Response(200, json={"period": {}, "monitors": bad})
        )
        c = make()
        with pytest.raises(HyperpingAPIError):
            await call(c, "get_all_reports")
        with pytest.raises(HyperpingAPIError):
            await call(c, "get_monitor_report", "abc")
        await _close(c)

    @respx.mock
    async def test_reports_non_dict_items_skipped(self, flavour):
        make, call = flavour
        respx.get(f"{API_BASE}{Endpoint.REPORTS}").mock(
            return_value=httpx.Response(200, json={"period": {}, "monitors": ["x", 1, None]})
        )
        c = make()
        assert await call(c, "get_all_reports") == []
        await _close(c)

    @respx.mock
    async def test_reports_null_monitors_is_empty(self, flavour):
        make, call = flavour
        respx.get(f"{API_BASE}{Endpoint.REPORTS}").mock(
            return_value=httpx.Response(200, json={"period": {}, "monitors": None})
        )
        c = make()
        assert await call(c, "get_all_reports") == []
        await _close(c)


# ==================== M2: pagination cap ====================


class TestPaginationCap:
    @respx.mock
    async def test_cap_raises_instead_of_looping_forever(self, flavour):
        make, call = flavour
        item = {"uuid": "out_1", "monitor_uuid": "mon_1", "status": "active"}
        route = respx.get(f"{API_BASE}{Endpoint.OUTAGES}").mock(
            return_value=httpx.Response(200, json={"outages": [item], "hasNextPage": True})
        )
        c = make(max_pages=5)
        with pytest.raises(HyperpingAPIError, match="max_pages"):
            await call(c, "list_outages")
        assert route.call_count == 5
        await _close(c)

    @respx.mock
    async def test_empty_page_stops_even_if_has_next_page(self, flavour):
        make, call = flavour
        route = respx.get(f"{API_BASE}{Endpoint.OUTAGES}").mock(
            return_value=httpx.Response(200, json={"outages": [], "hasNextPage": True})
        )
        c = make()
        assert await call(c, "list_outages") == []
        assert route.call_count == 1
        await _close(c)

    @respx.mock
    async def test_exactly_max_pages_is_allowed(self, flavour):
        make, call = flavour
        item = {"uuid": "out_1", "monitor_uuid": "mon_1", "status": "active"}
        pages = [
            httpx.Response(200, json={"outages": [item], "hasNextPage": i < 2}) for i in range(3)
        ]
        respx.get(f"{API_BASE}{Endpoint.OUTAGES}").mock(side_effect=pages)
        c = make(max_pages=3)
        assert len(await call(c, "list_outages")) == 3
        await _close(c)

    def test_max_pages_must_be_positive(self):
        with pytest.raises(ValueError):
            _sync(max_pages=0)

    @pytest.mark.parametrize("bad", [None, "5", 2.5, True])
    def test_max_pages_must_be_int(self, bad):
        with pytest.raises(ValueError):
            _sync(max_pages=bad)
        with pytest.raises(ValueError):
            _async(max_pages=bad)
