"""Tests for the MCP server safety model: gating, annotations, redaction."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

READ_PREFIXES = ("list_", "get_", "search_", "is_")
DESTRUCTIVE_PREFIXES = ("delete_", "remove_", "escalate_")


@pytest.fixture()
def clients():
    from hyperping.client import HyperpingClient
    from hyperping.mcp_client import HyperpingMcpClient

    return MagicMock(spec=HyperpingClient), MagicMock(spec=HyperpingMcpClient)


def _build(clients, **kwargs):
    from hyperping.mcp_server import create_mcp_server

    client, mcp_client = clients
    return create_mcp_server(client=client, mcp_client=mcp_client, **kwargs)


def _names(server) -> set[str]:
    return {t.name for t in server._tool_manager.list_tools()}


def _hints(tool) -> dict:
    # mcp 1.x exposes camelCase attributes, 2.x snake_case with camelCase aliases;
    # the by-alias dump is the wire format both agree on.
    return tool.annotations.model_dump(by_alias=True)


def _expected_access(name: str) -> str:
    if name.startswith(READ_PREFIXES):
        return "read"
    if name.startswith(DESTRUCTIVE_PREFIXES):
        return "destructive"
    return "write"


class TestToolGating:
    def test_default_registers_only_read_tools(self, clients):
        names = _names(_build(clients))
        assert names
        assert all(_expected_access(n) == "read" for n in names), sorted(names)

    def test_allow_writes_excludes_destructive_tools(self, clients):
        names = _names(_build(clients, allow_writes=True))
        access = {_expected_access(n) for n in names}
        assert access == {"read", "write"}
        assert "create_monitor" in names
        assert "delete_monitor" not in names
        assert "escalate_outage" not in names

    def test_allow_destructive_registers_everything(self, clients):
        names = _names(_build(clients, allow_writes=True, allow_destructive=True))
        assert len(names) == 62
        assert {"delete_monitor", "escalate_outage", "remove_subscriber"} <= names

    def test_destructive_requires_writes(self, clients):
        with pytest.raises(ValueError, match="allow_writes"):
            _build(clients, allow_destructive=True)

    def test_policy_table_matches_registered_tools(self, clients):
        from hyperping.mcp_server._safety import TOOL_ACCESS

        names = _names(_build(clients, allow_writes=True, allow_destructive=True))
        assert set(TOOL_ACCESS) == names

    def test_unclassified_tool_is_rejected(self):
        from hyperping.mcp_server._safety import ToolRegistrar

        registrar = ToolRegistrar(MagicMock(), allow_writes=True, allow_destructive=True)

        def brand_new_tool() -> dict:
            return {}

        with pytest.raises(ValueError, match="brand_new_tool"):
            registrar.tool()(brand_new_tool)

    def test_register_tools_rejects_unwrapped_server(self):
        from hyperping.mcp_server._registry import register_tools

        # A raw server would register every tool with no gating or redaction.
        with pytest.raises(TypeError, match="ToolRegistrar"):
            register_tools(MagicMock(), MagicMock(), None, ["monitors"])

    def test_async_clients_are_gated_too(self):
        from hyperping._async_client import AsyncHyperpingClient
        from hyperping.mcp_server import create_mcp_server

        server = create_mcp_server(client=MagicMock(spec=AsyncHyperpingClient))
        assert all(_expected_access(n) == "read" for n in _names(server))


# (destructiveHint, idempotentHint) for every non-read tool, spelled out so a
# change to the implementation cannot silently change the oracle.
_ADDITIVE = (False, False)  # only adds new things; repeating repeats the effect
_OVERWRITES = (True, True)  # replaces existing state; same input converges
_OVERWRITES_ONCE = (True, False)  # changes state and records a new event per call
_RESTORES = (False, True)  # reverts a pause/ack; converges, loses nothing
EXPECTED_WRITE_HINTS: dict[str, tuple[bool, bool]] = {
    "create_monitor": _ADDITIVE,
    "update_monitor": _OVERWRITES,
    "pause_monitor": _OVERWRITES,
    "resume_monitor": _RESTORES,
    "delete_monitor": _OVERWRITES,
    "create_incident": _ADDITIVE,
    "update_incident": _OVERWRITES,
    "add_incident_update": _ADDITIVE,
    "resolve_incident": _OVERWRITES_ONCE,
    "delete_incident": _OVERWRITES,
    "create_maintenance": _ADDITIVE,
    "update_maintenance": _OVERWRITES,
    "delete_maintenance": _OVERWRITES,
    "create_outage": _ADDITIVE,
    "acknowledge_outage": _RESTORES,
    "resolve_outage": _OVERWRITES_ONCE,
    "unacknowledge_outage": _OVERWRITES,
    "escalate_outage": _OVERWRITES_ONCE,
    "delete_outage": _OVERWRITES,
    "create_status_page": _ADDITIVE,
    "update_status_page": _OVERWRITES,
    "add_subscriber": _ADDITIVE,
    "delete_status_page": _OVERWRITES,
    "remove_subscriber": _OVERWRITES,
    "create_healthcheck": _ADDITIVE,
    "update_healthcheck": _OVERWRITES,
    "pause_healthcheck": _OVERWRITES,
    "resume_healthcheck": _RESTORES,
    "delete_healthcheck": _OVERWRITES,
}


class TestAnnotations:
    def test_every_tool_is_annotated_consistently(self, clients):
        server = _build(clients, allow_writes=True, allow_destructive=True)
        for tool in server._tool_manager.list_tools():
            assert tool.annotations is not None, tool.name
            ann = _hints(tool)
            access = _expected_access(tool.name)
            assert ann["readOnlyHint"] is (access == "read"), tool.name
            assert ann["openWorldHint"] is True, tool.name
            if access == "read":
                assert ann["destructiveHint"] is False, tool.name
                assert ann["idempotentHint"] is True, tool.name
            else:
                destructive, idempotent = EXPECTED_WRITE_HINTS[tool.name]
                assert ann["destructiveHint"] is destructive, tool.name
                assert ann["idempotentHint"] is idempotent, tool.name

    def test_expected_table_covers_every_write_tool(self):
        from hyperping.mcp_server._safety import TOOL_ACCESS, Access

        writes = {n for n, a in TOOL_ACCESS.items() if a is not Access.READ}
        assert set(EXPECTED_WRITE_HINTS) == writes

    def test_overwriting_tools_are_never_marked_non_destructive(self, clients):
        server = _build(clients, allow_writes=True)
        ann = {t.name: _hints(t) for t in server._tool_manager.list_tools()}
        for name in ("update_monitor", "pause_monitor", "update_status_page", "update_incident"):
            assert ann[name]["destructiveHint"] is True, name
        for name in ("resolve_incident", "resolve_outage", "create_monitor", "add_subscriber"):
            assert ann[name]["idempotentHint"] is False, name


class TestInstructions:
    def test_server_instructions_flag_untrusted_output(self, clients):
        server = _build(clients)
        assert "untrusted" in (server.instructions or "").lower()


class TestRedaction:
    def test_monitor_request_header_values_are_redacted(self, clients):
        from hyperping.models import Monitor

        client, _ = clients
        client.get_monitor.return_value = Monitor.model_validate(
            {
                "uuid": "mon_1",
                "name": "api",
                "url": "https://example.com",
                "protocol": "http",
                "request_headers": [{"name": "Authorization", "value": "Bearer s3cr3t"}],
            }
        )
        server = _build(clients)
        tool = next(t for t in server._tool_manager.list_tools() if t.name == "get_monitor")
        result = tool.fn(monitor_id="mon_1")

        assert "s3cr3t" not in repr(result)
        assert result["request_headers"] == [{"name": "Authorization", "value": "[REDACTED]"}]

    def test_secret_named_keys_are_redacted_recursively(self):
        from hyperping.mcp_server._safety import redact

        data = {
            "name": "slack",
            "metadata": {"webhookUrl": "https://hooks.slack.com/T/B/x", "api_key": "k"},
            "items": [{"token": "t", "Password": "p", "keep": "ok"}],
        }
        out = redact(data)
        assert out["name"] == "slack"
        assert out["metadata"] == {"webhookUrl": "[REDACTED]", "api_key": "[REDACTED]"}
        assert out["items"] == [{"token": "[REDACTED]", "Password": "[REDACTED]", "keep": "ok"}]

    def test_sensitive_lines_in_header_blob_are_redacted(self):
        from hyperping.mcp_server._safety import redact

        blob = "Content-Type: text/html\r\nSet-Cookie: sid=abc\r\nX-Api-Key: zzz"
        out = redact({"headers": blob})["headers"]
        assert "Content-Type: text/html" in out
        assert "abc" not in out
        assert "zzz" not in out

    @pytest.mark.parametrize(
        "key",
        [
            "auth",
            "Auth",
            "oauth",
            "userAuth",
            "auth_header",
            "bearer",
            "bearerToken",
            "pwd",
            "db_pwd",
            "dsn",
            "sentryDsn",
            "sessionId",
            "session_id",
            "SessionID",
            "private_key",
            "privateKey",
            "ping_url",
            "pingUrl",
            "ping-url",
        ],
    )
    def test_additional_secret_looking_keys_are_redacted(self, key):
        from hyperping.mcp_server._safety import redact

        assert redact({key: "value-1234"}) == {key: "[REDACTED]"}

    @pytest.mark.parametrize(
        "key",
        [
            "author",
            "authority",
            "authored_by",
            "authenticated",
            "session",
            "ping",
            "pinged_at",
            "dsnumber",
            "bearing",
            "uuid",
            "url",
            "name",
        ],
    )
    def test_lookalike_keys_are_not_redacted(self, key):
        from hyperping.mcp_server._safety import redact

        assert redact({key: "plain"}) == {key: "plain"}

    def test_healthcheck_ping_url_is_redacted_whole(self):
        from hyperping.mcp_server._safety import redact

        hc = {"uuid": "hc_1", "name": "cron", "pingUrl": "https://hc.hyperping.io/abc123token"}
        out = redact({"healthchecks": [hc]})["healthchecks"][0]
        assert out == {"uuid": "hc_1", "name": "cron", "pingUrl": "[REDACTED]"}

    def test_url_query_params_use_extended_key_matching(self):
        from hyperping.mcp_server._safety import redact

        out = redact({"url": "https://x.example/p?sessionId=abc&author=bob&pwd=z"})["url"]
        assert "abc" not in out
        assert "z" != out.rsplit("=", 1)[-1]
        assert "author=bob" in out

    def test_non_secret_values_pass_through(self):
        from hyperping.mcp_server._safety import redact

        assert redact([1, "a", None, {"uuid": "x", "email": "a@b.c"}]) == [
            1,
            "a",
            None,
            {"uuid": "x", "email": "a@b.c"},
        ]

    async def test_async_tools_are_redacted(self):
        from hyperping._async_client import AsyncHyperpingClient
        from hyperping.mcp_server import create_mcp_server
        from hyperping.models import Monitor

        client = MagicMock(spec=AsyncHyperpingClient)
        monitor = Monitor.model_validate(
            {
                "uuid": "m",
                "name": "n",
                "url": "https://example.com",
                "protocol": "http",
                "request_headers": [{"name": "X-Token", "value": "hunter2"}],
            }
        )

        async def _list():
            return [monitor]

        client.list_monitors.side_effect = _list
        server = create_mcp_server(client=client)
        tool = next(t for t in server._tool_manager.list_tools() if t.name == "list_monitors")
        result = await tool.fn()
        assert "hunter2" not in repr(result)

    def test_request_body_is_redacted(self):
        from hyperping.mcp_server._safety import redact

        out = redact({"request_body": "client_secret=BODYSECRET", "requestBody": {"a": 1}})
        assert out == {"request_body": "[REDACTED]", "requestBody": "[REDACTED]"}
        assert redact({"request_body": ""}) == {"request_body": ""}
        assert redact({"request_body": None}) == {"request_body": None}

    def test_camel_case_request_headers_are_redacted(self):
        from hyperping.mcp_server._safety import redact

        out = redact({"requestHeaders": [{"name": "A", "value": "v"}]})
        assert out == {"requestHeaders": [{"name": "A", "value": "[REDACTED]"}]}

    def test_url_userinfo_and_sensitive_query_params_are_redacted(self):
        from hyperping.mcp_server._safety import redact

        url = "https://user:pw@example.com:8443/x?api_key=QSECRET&page=2&Token=T&flag"
        out = redact({"url": url})["url"]
        assert "pw" not in out.replace("page", "")
        assert "user" not in out
        assert "QSECRET" not in out
        assert "=T&" not in out and not out.endswith("=T")
        assert "example.com:8443/x" in out
        assert "page=2" in out

    def test_url_without_secrets_is_unchanged(self):
        from hyperping.mcp_server._safety import redact

        url = "https://example.com/path?a=1&b=two#frag"
        assert redact({"url": url}) == {"url": url}
        assert redact({"url": "not a url"}) == {"url": "not a url"}

    def test_non_string_values_under_sensitive_keys_are_kept(self):
        from hyperping.mcp_server._safety import redact

        assert redact({"password_protected": False, "tokens_used": 5}) == {
            "password_protected": False,
            "tokens_used": 5,
        }

    def test_tuples_are_traversed(self):
        from hyperping.mcp_server._safety import redact

        assert redact({"x": ({"token": "t"},)}) == {"x": [{"token": "[REDACTED]"}]}

    async def test_call_tool_redacts_text_and_structured_content(self, clients):
        import json

        from hyperping.models import Monitor

        client, _ = clients
        client.get_monitor.return_value = Monitor.model_validate(
            {
                "uuid": "mon_1",
                "name": "api",
                "url": "https://user:pw@example.com/x?api_key=QSECRET",
                "protocol": "http",
                "request_body": "client_secret=BODYSECRET",
                "request_headers": [{"name": "Authorization", "value": "Bearer s3cr3t"}],
            }
        )
        server = _build(clients)
        result = await server.call_tool("get_monitor", {"monitor_id": "mon_1"})
        blob = repr(result) + json.dumps(result, default=repr)
        for secret in ("s3cr3t", "QSECRET", "BODYSECRET", "user:pw"):
            assert secret not in blob, secret
