"""Noyau commun des serveurs MCP : permissions, catalogue, dispatch."""

from mcp.common.errors import ToolError, ToolErrorCode, source_unavailable
from mcp.common.models import ScheduledEventInput
from mcp.common.permissions import (
    ANALYST_ROLES,
    WRITE_ALLOWED_ROLES,
    WRITE_FORBIDDEN_ROLES,
    AccessLevel,
    Role,
)
from mcp.common.protocol import tool_descriptor, tools_call, tools_list
from mcp.common.registry import ToolRegistry, ToolSpec
from mcp.common.server import DEFAULT_TIMEOUT_SECONDS, Handler, MCPServer
from mcp.common.stdio import PROTOCOL_VERSION, StdioSession, run_stdio

__all__ = [
    "ANALYST_ROLES",
    "DEFAULT_TIMEOUT_SECONDS",
    "PROTOCOL_VERSION",
    "WRITE_ALLOWED_ROLES",
    "WRITE_FORBIDDEN_ROLES",
    "AccessLevel",
    "Handler",
    "MCPServer",
    "Role",
    "ScheduledEventInput",
    "StdioSession",
    "ToolError",
    "ToolErrorCode",
    "ToolRegistry",
    "ToolSpec",
    "run_stdio",
    "source_unavailable",
    "tool_descriptor",
    "tools_call",
    "tools_list",
]
