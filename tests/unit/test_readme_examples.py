"""Run the README's runnable examples against a respx-mocked client.

Convention: a ```python fence in README.md that is immediately preceded by a
line ``<!-- runnable: NAME -->`` (blank lines in between are tolerated) is
executed by these tests. Unmarked blocks stay illustrative. Each runnable block
must be self-contained and must not touch the network: every test runs it inside
``respx.mock``, which fails on any unmocked request. Removing or renaming a
marker fails ``test_runnable_markers_present_and_unique``.
"""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest
import respx

from hyperping import HyperpingClient
from hyperping.client import RetryConfig
from hyperping.endpoints import API_BASE, Endpoint
from hyperping.exceptions import HyperpingAPIError
from hyperping.models import MonitorCreate

_README = Path(__file__).resolve().parents[2] / "README.md"
_MARKER = re.compile(
    r"^<!-- runnable: (?P<name>[\w-]+) -->[ \t]*\n\s*```python\n(?P<code>.*?)^```",
    re.MULTILINE | re.DOTALL,
)
_EXPECTED = {"retry-config", "retry-non-idempotent", "max-pages", "create-unconfirmed"}

_NEW = MonitorCreate(name="API", url="https://api.example.com")
_CREATED = {"uuid": "mon_1", "name": "API", "url": "https://api.example.com"}


def _runnable_blocks() -> dict[str, str]:
    text = _README.read_text(encoding="utf-8")
    names = [m["name"] for m in _MARKER.finditer(text)]
    assert len(names) == len(set(names)), f"duplicate runnable markers: {names}"
    return {m["name"]: m["code"] for m in _MARKER.finditer(text)}


@contextmanager
def _run(name: str) -> Iterator[tuple[dict[str, Any], respx.MockRouter]]:
    """Exec a README block under a fresh respx router; yield (namespace, router)."""
    code = _runnable_blocks()[name]
    ns: dict[str, Any] = {}
    with respx.mock() as router, patch("time.sleep"):
        yield ns, router
        exec(compile(code, f"README:{name}", "exec"), ns)  # noqa: S102
    client = ns.get("client")
    if client is not None:
        client.close()


def test_runnable_markers_present_and_unique() -> None:
    blocks = _runnable_blocks()
    assert set(blocks) == _EXPECTED
    assert all(code.strip() for code in blocks.values())


def test_extractor_returns_block_text() -> None:
    assert "retry_non_idempotent=True" in _runnable_blocks()["retry-non-idempotent"]


def test_retry_config_readme_example() -> None:
    with _run("retry-config") as (ns, _router):
        pass
    cfg = ns["client"].retry_config
    assert (cfg.max_retries, cfg.initial_delay, cfg.max_delay, cfg.backoff_factor) == (
        3,
        1.0,
        30.0,
        2.0,
    )
    assert ns["client"]._circuit_breaker_config.failure_threshold == 5


def test_retry_non_idempotent_readme_example() -> None:
    with _run("retry-non-idempotent") as (_ns, router):
        route = router.post(f"{API_BASE}{Endpoint.MONITORS}").mock(
            side_effect=[httpx.Response(503), httpx.Response(200, json=_CREATED)]
        )
    assert route.call_count == 2


def test_max_pages_readme_example() -> None:
    with pytest.raises(HyperpingAPIError, match="max_pages=50"):  # noqa: SIM117
        with _run("max-pages") as (_ns, router):
            route = router.get(f"{API_BASE}{Endpoint.OUTAGES}").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "outages": [{"uuid": "o", "monitor_uuid": "m", "status": "active"}],
                        "hasNextPage": True,
                    },
                )
            )
    assert route.call_count == 50


def test_create_unconfirmed_readme_example() -> None:
    with _run("create-unconfirmed") as (ns, router):
        post = router.post(f"{API_BASE}{Endpoint.INCIDENTS}").mock(
            return_value=httpx.Response(201, json={"message": "ok", "uuid": "inci_new"})
        )
        router.get(f"{API_BASE}{Endpoint.INCIDENTS}/inci_new").mock(
            return_value=httpx.Response(503)
        )
    assert post.call_count == 1
    assert ns["unconfirmed_uuid"] == "inci_new"
    assert ns["unconfirmed_resource"] == "incident"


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
def test_get_retried_on_5xx_by_default() -> None:
    client = HyperpingClient(api_key="sk_...", retry_config=RetryConfig(max_retries=2))
    route = respx.get(f"{API_BASE}{Endpoint.MONITORS}").mock(
        side_effect=[httpx.Response(502), httpx.Response(200, json=[])]
    )
    with patch("time.sleep"):
        assert client.list_monitors() == []
    assert route.call_count == 2
    client.close()


def test_max_pages_rejects_invalid_value() -> None:
    with pytest.raises(ValueError, match="max_pages"):
        HyperpingClient(api_key="sk_...", max_pages=0)
