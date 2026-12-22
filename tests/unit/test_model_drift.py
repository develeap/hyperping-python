"""Response models must tolerate API drift instead of dropping records."""

import logging
from typing import Any

import httpx
import pytest
import respx
from pydantic import BaseModel, ValidationError

from hyperping import AsyncHyperpingClient, observe_parse_skips
from hyperping._utils import parse_list
from hyperping.client import HyperpingClient
from hyperping.endpoints import API_BASE, Endpoint
from hyperping.models import (
    Healthcheck,
    HttpMethod,
    Incident,
    IncidentUpdate,
    Integration,
    Maintenance,
    Monitor,
    MonitorCreate,
    MonitorProtocol,
    MonitorUpdate,
    Outage,
    StatusPage,
)


def _monitor(uuid: str, **overrides: Any) -> dict[str, Any]:
    return {"uuid": uuid, "name": f"m-{uuid}", "url": "https://example.com", **overrides}


class TestMonitorDrift:
    def test_unknown_protocol_is_kept(self) -> None:
        m = Monitor.model_validate(_monitor("mon_1", protocol="websocket"))
        assert m.protocol == "websocket"

    def test_unknown_http_method_is_kept(self) -> None:
        m = Monitor.model_validate(_monitor("mon_1", http_method="OPTIONS"))
        assert m.http_method == "OPTIONS"

    def test_empty_name_is_kept(self) -> None:
        m = Monitor.model_validate(_monitor("mon_1", name=""))
        assert m.name == ""

    def test_known_values_still_compare_equal_to_enums(self) -> None:
        m = Monitor.model_validate(_monitor("mon_1", protocol="dns", http_method="POST"))
        assert m.protocol == MonitorProtocol.DNS
        assert m.http_method == HttpMethod.POST

    def test_defaults_unchanged(self) -> None:
        m = Monitor.model_validate(_monitor("mon_1"))
        assert m.protocol == MonitorProtocol.HTTP
        assert m.http_method == HttpMethod.GET

    def test_create_model_stays_strict(self) -> None:
        with pytest.raises(ValidationError):
            MonitorCreate(name="a", url="https://a", protocol="websocket")  # type: ignore[arg-type]
        with pytest.raises(ValidationError):
            MonitorCreate(name="a", url="https://a", http_method="OPTIONS")  # type: ignore[arg-type]
        with pytest.raises(ValidationError):
            MonitorCreate(name="", url="https://a")

    def test_update_model_stays_strict(self) -> None:
        with pytest.raises(ValidationError):
            MonitorUpdate(protocol="websocket")  # type: ignore[arg-type]

    @respx.mock
    def test_list_monitors_returns_every_record(self, client: HyperpingClient) -> None:
        payload = [
            _monitor("mon_1"),
            _monitor("mon_2", protocol="websocket"),
            _monitor("mon_3", http_method="OPTIONS"),
            _monitor("mon_4", name=""),
        ]
        respx.get(f"{API_BASE}{Endpoint.MONITORS}").mock(
            return_value=httpx.Response(200, json=payload)
        )
        assert [m.uuid for m in client.list_monitors()] == [f"mon_{i}" for i in range(1, 5)]


class TestIncidentDrift:
    @pytest.mark.parametrize("update_type", ["investigating", "resolved", "something_new"])
    def test_update_type_keeps_any_string(self, update_type: str) -> None:
        u = IncidentUpdate.model_validate(
            {"uuid": "u1", "date": "2026-01-01", "text": {"en": "x"}, "type": update_type}
        )
        assert u.type == update_type

    def test_incident_with_resolved_update_is_parsed_and_resolved(self) -> None:
        inc = Incident.model_validate(
            {
                "uuid": "inci_1",
                "title": {"en": "t"},
                "type": "maintenance-ish",
                "updates": [
                    {"uuid": "u1", "date": "2026-01-01", "text": {"en": "x"}, "type": "resolved"}
                ],
            }
        )
        assert inc.is_resolved


class TestOtherFamiliesDrift:
    def test_maintenance_unknown_notification_option_and_extras(self) -> None:
        m = Maintenance.model_validate(
            {"uuid": "mw_1", "name": "n", "notificationOption": "sms", "newField": 1}
        )
        assert m.notification_option == "sms"

    def test_outage_null_and_unknown_fields(self) -> None:
        o = Outage.model_validate({"uuid": "o1", "cause": None, "severity": "sev9"})
        assert o.uuid == "o1"

    def test_healthcheck_unknown_fields(self) -> None:
        h = Healthcheck.model_validate(
            {"uuid": "hc_1", "name": "", "period": 60, "grace": 10, "status": "weird"}
        )
        assert h.name == ""

    def test_status_page_unknown_fields(self) -> None:
        sp = StatusPage.model_validate({"uuid": "sp_1", "name": "", "theme": "neon"})
        assert sp.uuid == "sp_1"

    def test_integration_unknown_channel(self) -> None:
        i = Integration.model_validate({"uuid": "i1", "name": "n", "channel": "carrier-pigeon"})
        assert i.integration_type == "carrier-pigeon"


class _Strict(BaseModel):
    n: int


class TestParseListObservability:
    def test_on_skip_called_for_each_dropped_record(self) -> None:
        skipped: list[tuple[Any, Exception]] = []
        result = parse_list(
            [{"n": 1}, {"n": "x"}, {"n": 3}, "bad"],
            _Strict,
            "thing",
            on_skip=lambda raw, exc: skipped.append((raw, exc)),
        )
        assert [r.n for r in result] == [1, 3]
        assert [raw for raw, _ in skipped] == [{"n": "x"}, "bad"]
        assert all(isinstance(exc, ValueError) for _, exc in skipped)

    def test_warning_carries_counts(self, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level(logging.WARNING, logger="hyperping"):
            parse_list([{"n": 1}, {"n": "x"}], _Strict, "thing")
        assert any(
            r.levelno == logging.WARNING and "1 of 2 thing records" in r.getMessage()
            for r in caplog.records
        )

    def test_no_callback_is_backwards_compatible(self) -> None:
        assert parse_list([{"n": "x"}], _Strict, "thing") == []

    def test_on_skip_not_called_when_all_valid(self) -> None:
        called: list[Any] = []
        parse_list([{"n": 1}], _Strict, "thing", on_skip=lambda *a: called.append(a))
        assert called == []


class TestPublicSkipHook:
    @respx.mock
    def test_list_monitors_reports_skipped_record(self) -> None:
        good = _monitor("mon_1")
        bad = {"name": "no-uuid"}
        respx.get(f"{API_BASE}{Endpoint.MONITORS}").mock(
            return_value=httpx.Response(200, json=[good, bad])
        )
        seen: list[tuple[Any, Exception]] = []
        client = HyperpingClient(api_key="k")
        with observe_parse_skips(lambda raw, exc: seen.append((raw, exc))):
            monitors = client.list_monitors()
        assert [m.uuid for m in monitors] == ["mon_1"]
        assert len(seen) == 1
        assert seen[0][0] == bad
        assert isinstance(seen[0][1], ValueError)

    @respx.mock
    def test_hook_not_active_outside_context(self) -> None:
        respx.get(f"{API_BASE}{Endpoint.MONITORS}").mock(
            return_value=httpx.Response(200, json=[{"name": "x"}])
        )
        seen: list[Any] = []
        with observe_parse_skips(lambda raw, exc: seen.append(raw)):
            pass
        assert HyperpingClient(api_key="k").list_monitors() == []
        assert seen == []

    @respx.mock
    async def test_async_list_monitors_reports_skipped_record(self) -> None:
        bad = {"name": "no-uuid"}
        respx.get(f"{API_BASE}{Endpoint.MONITORS}").mock(
            return_value=httpx.Response(200, json=[_monitor("mon_1"), bad])
        )
        seen: list[Any] = []
        async with AsyncHyperpingClient(api_key="k") as client:
            with observe_parse_skips(lambda raw, exc: seen.append(raw)):
                monitors = await client.list_monitors()
        assert len(monitors) == 1
        assert seen == [bad]

    def test_nested_contexts_restore_outer_hook(self) -> None:
        outer: list[Any] = []
        inner: list[Any] = []
        with observe_parse_skips(lambda raw, exc: outer.append(raw)):
            with observe_parse_skips(lambda raw, exc: inner.append(raw)):
                parse_list([{"n": "a"}], _Strict, "thing")
            parse_list([{"n": "b"}], _Strict, "thing")
        assert inner == [{"n": "a"}]
        assert outer == [{"n": "b"}]

    def test_raising_hook_still_logs(self, caplog: pytest.LogCaptureFixture) -> None:
        def boom(raw: Any, exc: Exception) -> None:
            raise RuntimeError("fail fast")

        with caplog.at_level(logging.WARNING, logger="hyperping"):
            with pytest.raises(RuntimeError):
                parse_list([{"n": "x"}], _Strict, "thing", on_skip=boom)
        assert any("Failed to parse thing data" in r.getMessage() for r in caplog.records)

    def test_on_skip_is_keyword_only(self) -> None:
        with pytest.raises(TypeError):
            parse_list([], _Strict, "thing", lambda *a: None)  # type: ignore[misc]
