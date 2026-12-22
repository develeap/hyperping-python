"""The README's resilience examples, run against a respx-mocked client."""

from unittest.mock import patch

import httpx
import pytest
import respx

from hyperping import HyperpingClient
from hyperping.client import RetryConfig
from hyperping.endpoints import API_BASE, Endpoint
from hyperping.exceptions import HyperpingAPIError
from hyperping.models import MonitorCreate

_NEW = MonitorCreate(name="API", url="https://api.example.com")
_CREATED = {"uuid": "mon_1", "name": "API", "url": "https://api.example.com"}


@respx.mock
def test_max_pages_caps_auto_pagination() -> None:
    client = HyperpingClient(api_key="sk_...", max_pages=2)
    route = respx.get(f"{API_BASE}{Endpoint.OUTAGES}").mock(
        return_value=httpx.Response(
            200,
            json={
                "outages": [{"uuid": "out_1", "monitor_uuid": "mon_1", "status": "active"}],
                "hasNextPage": True,
            },
        )
    )
    with pytest.raises(HyperpingAPIError, match="max_pages=2"):
        client.list_outages()
    assert route.call_count == 2
    client.close()


@respx.mock
def test_max_pages_rejects_invalid_value() -> None:
    with pytest.raises(ValueError, match="max_pages"):
        HyperpingClient(api_key="sk_...", max_pages=0)


@respx.mock
def test_post_not_retried_on_5xx_by_default() -> None:
    client = HyperpingClient(api_key="sk_...", retry_config=RetryConfig(max_retries=2))
    route = respx.post(f"{API_BASE}{Endpoint.MONITORS}").mock(return_value=httpx.Response(503))
    with patch("time.sleep"), pytest.raises(HyperpingAPIError):
        client.create_monitor(_NEW)
    assert route.call_count == 1
    client.close()


@respx.mock
def test_post_retried_on_429_by_default() -> None:
    client = HyperpingClient(api_key="sk_...", retry_config=RetryConfig(max_retries=2))
    route = respx.post(f"{API_BASE}{Endpoint.MONITORS}").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "1"}),
            httpx.Response(200, json=_CREATED),
        ]
    )
    with patch("time.sleep") as sleep:
        client.create_monitor(_NEW)
    assert route.call_count == 2
    sleep.assert_called_once_with(1.0)
    client.close()


@respx.mock
def test_retry_non_idempotent_opt_in_retries_post_on_5xx() -> None:
    client = HyperpingClient(
        api_key="sk_...",
        retry_config=RetryConfig(max_retries=2, retry_non_idempotent=True),
    )
    route = respx.post(f"{API_BASE}{Endpoint.MONITORS}").mock(
        side_effect=[httpx.Response(503), httpx.Response(200, json=_CREATED)]
    )
    with patch("time.sleep"):
        client.create_monitor(_NEW)
    assert route.call_count == 2
    client.close()


@respx.mock
def test_get_retried_on_5xx_by_default() -> None:
    client = HyperpingClient(api_key="sk_...", retry_config=RetryConfig(max_retries=2))
    route = respx.get(f"{API_BASE}{Endpoint.MONITORS}").mock(
        side_effect=[httpx.Response(502), httpx.Response(200, json=[])]
    )
    with patch("time.sleep"):
        assert client.list_monitors() == []
    assert route.call_count == 2
    client.close()
