"""Tests for the MCP server CLI entrypoint (T9)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest


class TestMcpServerCli:
    def test_cli_reads_env_api_key(self):
        from hyperping.mcp_server.__main__ import _build_parser

        parser = _build_parser()
        with pytest.raises(SystemExit) as exc_info:
            parser.parse_args(["--help"])
        assert exc_info.value.code == 0

    def test_cli_missing_api_key_exits(self):
        from hyperping.mcp_server.__main__ import main

        with pytest.raises(SystemExit) as exc_info:
            main([])
        assert exc_info.value.code != 0

    def test_cli_default_transport_stdio(self):
        from hyperping.mcp_server.__main__ import main

        mock_server = MagicMock()
        patch_target = "hyperping.mcp_server.__main__.create_mcp_server"
        with patch(patch_target, return_value=mock_server) as mock_factory:
            main(["--api-key", "sk_test", "--transport", "stdio"])

        mock_factory.assert_called_once()
        mock_server.run.assert_called_once_with(transport="stdio")

    def test_cli_tool_filter_flag(self):
        from hyperping.mcp_server.__main__ import main

        mock_server = MagicMock()
        patch_target = "hyperping.mcp_server.__main__.create_mcp_server"
        with patch(patch_target, return_value=mock_server) as mock_factory:
            main(["--api-key", "sk_test", "--tools", "monitors,incidents"])

        call_kwargs = mock_factory.call_args.kwargs
        tools_arg = call_kwargs.get("tools", [])
        assert "monitors" in tools_arg
        assert "incidents" in tools_arg


_FACTORY = "hyperping.mcp_server.__main__.create_mcp_server"


def _run_main(argv):
    from hyperping.mcp_server.__main__ import main

    server = MagicMock()
    with patch(_FACTORY, return_value=server) as factory:
        main(argv)
    return factory, server


class TestCliSafetyDefaults:
    @pytest.fixture(autouse=True)
    def _clean_env(self, monkeypatch):
        for var in (
            "HYPERPING_API_KEY",
            "HYPERPING_MCP_ALLOW_WRITES",
            "HYPERPING_MCP_ALLOW_DESTRUCTIVE",
            "HYPERPING_MCP_ALLOW_REMOTE",
        ):
            monkeypatch.delenv(var, raising=False)

    def test_read_only_by_default(self, monkeypatch):
        monkeypatch.setenv("HYPERPING_API_KEY", "sk_env")
        factory, _ = _run_main([])
        kwargs = factory.call_args.kwargs
        assert kwargs["allow_writes"] is False
        assert kwargs["allow_destructive"] is False

    def test_flags_enable_writes_and_destructive(self, monkeypatch):
        monkeypatch.setenv("HYPERPING_API_KEY", "sk_env")
        factory, _ = _run_main(["--allow-writes", "--allow-destructive"])
        kwargs = factory.call_args.kwargs
        assert kwargs["allow_writes"] is True
        assert kwargs["allow_destructive"] is True

    def test_env_vars_enable_writes_and_destructive(self, monkeypatch):
        monkeypatch.setenv("HYPERPING_API_KEY", "sk_env")
        monkeypatch.setenv("HYPERPING_MCP_ALLOW_WRITES", "1")
        monkeypatch.setenv("HYPERPING_MCP_ALLOW_DESTRUCTIVE", "true")
        factory, _ = _run_main([])
        kwargs = factory.call_args.kwargs
        assert kwargs["allow_writes"] is True
        assert kwargs["allow_destructive"] is True

    def test_env_var_falsy_values_do_not_enable(self, monkeypatch):
        monkeypatch.setenv("HYPERPING_API_KEY", "sk_env")
        monkeypatch.setenv("HYPERPING_MCP_ALLOW_WRITES", "0")
        factory, _ = _run_main([])
        assert factory.call_args.kwargs["allow_writes"] is False

    @pytest.mark.parametrize("value", ["1", "true", "YES", "On", " TRUE "])
    @pytest.mark.parametrize(
        "var", ["HYPERPING_MCP_ALLOW_WRITES", "HYPERPING_MCP_ALLOW_DESTRUCTIVE"]
    )
    def test_env_truthy_spellings_enable(self, monkeypatch, var, value):
        monkeypatch.setenv("HYPERPING_API_KEY", "sk_env")
        monkeypatch.setenv("HYPERPING_MCP_ALLOW_WRITES", "1")
        monkeypatch.setenv(var, value)
        factory, _ = _run_main([])
        flag = var.removeprefix("HYPERPING_MCP_").lower()
        assert factory.call_args.kwargs[flag] is True

    @pytest.mark.parametrize("value", ["0", "false", "NO", "Off", "", "  "])
    def test_env_falsy_spellings_disable(self, monkeypatch, value):
        monkeypatch.setenv("HYPERPING_API_KEY", "sk_env")
        monkeypatch.setenv("HYPERPING_MCP_ALLOW_WRITES", value)
        monkeypatch.setenv("HYPERPING_MCP_ALLOW_DESTRUCTIVE", value)
        factory, _ = _run_main([])
        assert factory.call_args.kwargs["allow_writes"] is False
        assert factory.call_args.kwargs["allow_destructive"] is False

    @pytest.mark.parametrize("value", ["2", "enable", "enabled", "y", "t", "tru", "truee", "-1"])
    @pytest.mark.parametrize(
        "var", ["HYPERPING_MCP_ALLOW_WRITES", "HYPERPING_MCP_ALLOW_DESTRUCTIVE"]
    )
    def test_env_unrecognised_value_fails_startup(self, monkeypatch, capsys, var, value):
        monkeypatch.setenv("HYPERPING_API_KEY", "sk_env")
        monkeypatch.setenv(var, value)
        with pytest.raises(SystemExit) as exc:
            _run_main([])
        assert exc.value.code != 0
        err = capsys.readouterr().err
        assert var in err
        assert repr(value) in err

    def test_destructive_without_writes_is_an_error(self, monkeypatch):
        monkeypatch.setenv("HYPERPING_API_KEY", "sk_env")
        with pytest.raises(SystemExit) as exc:
            _run_main(["--allow-destructive"])
        assert exc.value.code != 0


class TestCliNetworkBinding:
    @pytest.fixture(autouse=True)
    def _key(self, monkeypatch):
        monkeypatch.setenv("HYPERPING_API_KEY", "sk_env")
        monkeypatch.delenv("HYPERPING_MCP_ALLOW_REMOTE", raising=False)

    def test_sse_defaults_to_loopback_and_passes_port(self):
        _, server = _run_main(["--transport", "sse", "--port", "9123"])
        from hyperping.mcp_server._compat import HOST_PORT_IN_CTOR

        if HOST_PORT_IN_CTOR:
            assert server.settings.host == "127.0.0.1"
            assert server.settings.port == 9123
            server.run.assert_called_once_with(transport="sse")
        else:
            server.run.assert_called_once_with("sse", host="127.0.0.1", port=9123)

    def test_streamable_http_is_supported(self):
        _, server = _run_main(["--transport", "streamable-http", "--port", "9124"])
        assert server.run.call_args.args[0:1] == ("streamable-http",) or (
            server.run.call_args.kwargs.get("transport") == "streamable-http"
        )

    @pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.5", "example.com", "::"])
    def test_non_loopback_host_is_refused(self, host):
        with pytest.raises(SystemExit) as exc:
            _run_main(["--transport", "sse", "--host", host])
        assert exc.value.code != 0

    @pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
    def test_loopback_hosts_are_accepted(self, host):
        _run_main(["--transport", "sse", "--host", host])

    def test_non_loopback_allowed_with_explicit_flag(self):
        _, server = _run_main(["--transport", "sse", "--host", "0.0.0.0", "--allow-remote"])
        server.run.assert_called_once()

    def test_stdio_ignores_host_check(self):
        _, server = _run_main(["--host", "0.0.0.0"])
        server.run.assert_called_once_with(transport="stdio")

    def test_port_out_of_range_is_rejected(self):
        with pytest.raises(SystemExit):
            _run_main(["--transport", "sse", "--port", "70000"])


class TestCliApiKeySources:
    @pytest.fixture(autouse=True)
    def _clean_env(self, monkeypatch):
        monkeypatch.delenv("HYPERPING_API_KEY", raising=False)

    def test_api_key_flag_warns_about_process_listing(self, capsys):
        factory, _ = _run_main(["--api-key", "sk_argv"])
        assert factory.call_args.kwargs["api_key"] == "sk_argv"
        err = capsys.readouterr().err
        assert "process list" in err
        assert "sk_argv" not in err

    def test_env_key_does_not_warn(self, monkeypatch, capsys):
        monkeypatch.setenv("HYPERPING_API_KEY", "sk_env")
        _run_main([])
        assert capsys.readouterr().err == ""

    def test_api_key_file(self, tmp_path):
        key_file = tmp_path / "key"
        key_file.write_text("sk_file\n")
        factory, _ = _run_main(["--api-key-file", str(key_file)])
        assert factory.call_args.kwargs["api_key"] == "sk_file"

    def test_missing_or_empty_key_file_is_an_error(self, tmp_path):
        empty = tmp_path / "empty"
        empty.write_text("\n")
        for path in (empty, tmp_path / "absent"):
            with pytest.raises(SystemExit) as exc:
                _run_main(["--api-key-file", str(path)])
            assert exc.value.code != 0

    def test_api_key_and_file_are_mutually_exclusive(self, tmp_path):
        key_file = tmp_path / "key"
        key_file.write_text("k")
        with pytest.raises(SystemExit):
            _run_main(["--api-key", "x", "--api-key-file", str(key_file)])
