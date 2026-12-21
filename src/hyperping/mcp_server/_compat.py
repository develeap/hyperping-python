"""Compatibility shim for the ``mcp`` SDK.

``mcp`` 2.x renamed ``mcp.server.fastmcp.FastMCP`` to
``mcp.server.mcpserver.MCPServer`` (same decorator and ``run`` API). This module
exposes the server class under one name so the rest of the package works with
either major version.
"""

from __future__ import annotations

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore[attr-defined,no-redef,unused-ignore]

__all__ = ["MCPServer"]
