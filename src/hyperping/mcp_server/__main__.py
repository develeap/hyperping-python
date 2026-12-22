"""CLI entrypoint for the Hyperping MCP server.

Run with::

    HYPERPING_API_KEY=sk_... python -m hyperping.mcp_server
    python -m hyperping.mcp_server --api-key-file ~/.config/hyperping/key
    python -m hyperping.mcp_server --transport sse --port 8080
    python -m hyperping.mcp_server --tools monitors,incidents --allow-writes

The server is read-only by default. ``--allow-writes`` exposes tools that create
or modify resources and ``--allow-destructive`` (which requires
``--allow-writes``) adds deletes, subscriber removal and outage escalation.
Network transports bind to loopback unless ``--allow-remote`` is given; the
server has no authentication of its own, so never expose it to untrusted networks.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from hyperping.mcp_server import create_mcp_server
from hyperping.mcp_server._compat import is_loopback, run_server

_TRUTHY = frozenset({"1", "true", "yes", "on"})
_FALSY = frozenset({"0", "false", "no", "off"})


def _env_flag(parser: argparse.ArgumentParser, name: str) -> bool:
    """Parse a boolean env var strictly: a typo must not silently pick a safety tier."""
    raw = os.environ.get(name, "").strip().lower()
    if raw in _TRUTHY:
        return True
    if raw == "" or raw in _FALSY:
        return False
    parser.error(
        f"{name}={os.environ[name]!r} is not a valid boolean. Use 1/true/yes/on or 0/false/no/off."
    )


def _port(value: str) -> int:
    port = int(value)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError(f"{value} is not a valid port (1-65535)")
    return port


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m hyperping.mcp_server",
        description="Start the Hyperping MCP server (read-only unless --allow-writes).",
    )
    key_group = parser.add_mutually_exclusive_group()
    key_group.add_argument(
        "--api-key",
        default=None,
        help=(
            "Hyperping API key. Visible to other users in the process list; prefer the "
            "HYPERPING_API_KEY environment variable or --api-key-file."
        ),
    )
    key_group.add_argument(
        "--api-key-file",
        type=Path,
        default=None,
        help="Read the Hyperping API key from this file (first line, whitespace stripped).",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse", "streamable-http"],
        default="stdio",
        help="MCP transport to use (default: stdio).",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Bind address for network transports (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=_port,
        default=8080,
        help="Port for network transports (default: 8080).",
    )
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        default=_env_flag(parser, "HYPERPING_MCP_ALLOW_REMOTE"),
        help=(
            "Permit binding network transports to a non-loopback address. The server has "
            "no authentication; only use behind an authenticating proxy or private network. "
            "Env: HYPERPING_MCP_ALLOW_REMOTE."
        ),
    )
    parser.add_argument(
        "--allow-writes",
        action="store_true",
        default=_env_flag(parser, "HYPERPING_MCP_ALLOW_WRITES"),
        help=(
            "Expose tools that create or modify resources (default: read-only). "
            "Env: HYPERPING_MCP_ALLOW_WRITES."
        ),
    )
    parser.add_argument(
        "--allow-destructive",
        action="store_true",
        default=_env_flag(parser, "HYPERPING_MCP_ALLOW_DESTRUCTIVE"),
        help=(
            "Also expose destructive tools: delete_*, remove_subscriber, escalate_outage. "
            "Requires --allow-writes. Env: HYPERPING_MCP_ALLOW_DESTRUCTIVE."
        ),
    )
    parser.add_argument(
        "--tools",
        default=None,
        help=(
            "Comma-separated list of tool groups to enable. "
            "Valid groups: monitors, incidents, maintenance, outages, "
            "statuspages, healthchecks, observability. "
            "Omit to enable all groups."
        ),
    )
    parser.add_argument(
        "--name",
        default="hyperping",
        help="Server name (default: hyperping).",
    )
    return parser


def _resolve_api_key(parser: argparse.ArgumentParser, args: argparse.Namespace) -> str:
    if args.api_key_file is not None:
        try:
            file_key: str = (args.api_key_file.read_text().splitlines() or [""])[0].strip()
        except OSError as exc:
            parser.error(f"cannot read --api-key-file: {exc}")
        if not file_key:
            parser.error(f"--api-key-file {args.api_key_file} is empty")
        return file_key
    if args.api_key:
        print(
            "warning: --api-key is visible to other users in the process list; "
            "use HYPERPING_API_KEY or --api-key-file instead.",
            file=sys.stderr,
        )
        return str(args.api_key)
    env_key = os.environ.get("HYPERPING_API_KEY")
    if not env_key:
        parser.error(
            "API key is required. Set HYPERPING_API_KEY (preferred), or pass "
            "--api-key-file or --api-key."
        )
    return env_key


def main(argv: list[str] | None = None) -> None:
    """Parse arguments and start the MCP server."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    api_key = _resolve_api_key(parser, args)

    if args.allow_destructive and not args.allow_writes:
        parser.error("--allow-destructive requires --allow-writes.")

    if args.transport != "stdio" and not args.allow_remote and not is_loopback(args.host):
        parser.error(
            f"refusing to bind to non-loopback address {args.host!r}: the server has no "
            "authentication. Pass --allow-remote if you have secured access to it."
        )

    tools: list[str] | None = None
    if args.tools:
        tools = [t.strip() for t in args.tools.split(",") if t.strip()]

    server = create_mcp_server(
        api_key=api_key,
        tools=tools,
        name=args.name,
        allow_writes=args.allow_writes,
        allow_destructive=args.allow_destructive,
    )

    run_server(server, args.transport, args.host, args.port)


if __name__ == "__main__":
    main()
