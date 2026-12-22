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

    def test_async_clients_are_gated_too(self):
        from hyperping._async_client import AsyncHyperpingClient
        from hyperping.mcp_server import create_mcp_server

        server = create_mcp_server(client=MagicMock(spec=AsyncHyperpingClient))
        assert all(_expected_access(n) == "read" for n in _names(server))


class TestAnnotations:
    def test_every_tool_is_annotated_consistently(self, clients):
        server = _build(clients, allow_writes=True, allow_destructive=True)
        for tool in server._tool_manager.list_tools():
            assert tool.annotations is not None, tool.name
            ann = _hints(tool)
            access = _expected_access(tool.name)
            assert ann["readOnlyHint"] is (access == "read"), tool.name
            assert ann["destructiveHint"] is (access == "destructive"), tool.name
            assert ann["openWorldHint"] is True, tool.name
            if access == "write":
                assert isinstance(ann["idempotentHint"], bool), tool.name

    def test_idempotent_hints(self, clients):
        server = _build(clients, allow_writes=True)
        ann = {t.name: _hints(t) for t in server._tool_manager.list_tools()}
        assert ann["pause_monitor"]["idempotentHint"] is True
        assert ann["update_monitor"]["idempotentHint"] is True
        assert ann["create_monitor"]["idempotentHint"] is False
        assert ann["add_subscriber"]["idempotentHint"] is False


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
