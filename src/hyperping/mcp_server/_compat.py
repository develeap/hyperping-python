"""Compatibility shim for the ``mcp`` SDK.

``mcp`` 2.x renamed ``mcp.server.fastmcp.FastMCP`` to
``mcp.server.mcpserver.MCPServer`` (same decorator and ``run`` API) and moved the
network bind address from the constructor settings to ``run()`` keyword
arguments. This module exposes the server class under one name and a
:func:`run_server` helper so the rest of the package works with either major
version.
"""

from __future__ import annotations

import inspect
from typing import Literal

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore[attr-defined,no-redef,unused-ignore]

# mcp 1.x takes host/port as constructor settings; 2.x takes them in run().
HOST_PORT_IN_CTOR: bool = "host" in inspect.signature(MCPServer.__init__).parameters

Transport = Literal["stdio", "sse", "streamable-http"]


def run_server(server: MCPServer, transport: Transport, host: str, port: int) -> None:
    """Run *server*, binding network transports to *host*:*port*."""
    if transport == "stdio":
        server.run(transport="stdio")
    elif HOST_PORT_IN_CTOR:
        server.settings.host = host  # type: ignore[attr-defined,unused-ignore]
        server.settings.port = port  # type: ignore[attr-defined,unused-ignore]
        # 1.x pins DNS-rebinding protection to loopback hosts at construction;
        # drop it when the operator explicitly bound a non-loopback address.
        if not is_loopback(host):
            server.settings.transport_security = None  # type: ignore[attr-defined,unused-ignore]
        server.run(transport=transport)
    else:
        server.run(transport, host=host, port=port)  # type: ignore[call-overload,unused-ignore]


def is_loopback(host: str) -> bool:
    """Return True for ``localhost`` and loopback IP literals."""
    import ipaddress

    host = host.strip().lower().rstrip(".")
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


__all__ = ["HOST_PORT_IN_CTOR", "MCPServer", "Transport", "is_loopback", "run_server"]
