"""How Argus reaches an MCP server and answers as one: the held client session,
the traced server, and the wire a refusal travels on.

A package of its own so the kernel installs no MCP SDK, no HTTP client and no
ASGI server; the two tiers' clients and both servers take it, and so do the
processes' roots, for where each tier is reached (`ReadMcpEndpoint`,
`WriteMcpEndpoint`), which the server binds and the client dials.
"""

from mcp_transport.client import (
    ACTION_META_KEY,
    FENCE_META_KEY,
    Asking,
    AskingBound,
    BuildsClient,
    McpClient,
    WhichAsking,
    every_tool_listed,
)
from mcp_transport.endpoints import ReadMcpEndpoint, WriteMcpEndpoint
from mcp_transport.errors import (
    REFUSAL_KEY,
    REFUSED_FOR_KEY,
    ArgumentUndeclared,
    CallRefused,
    LostAfterSending,
    McpToolError,
    McpUnreachable,
    NothingSent,
    RefusedFor,
)
from mcp_transport.server import SESSION_IDLE_SECONDS, TracedMCPServer, serving_a_tool_call
from mcp_transport.session import PING_SECONDS, an_http_client_waiting

__all__ = [
    "ACTION_META_KEY",
    "FENCE_META_KEY",
    "PING_SECONDS",
    "REFUSAL_KEY",
    "REFUSED_FOR_KEY",
    "SESSION_IDLE_SECONDS",
    "ArgumentUndeclared",
    "Asking",
    "AskingBound",
    "BuildsClient",
    "CallRefused",
    "LostAfterSending",
    "McpClient",
    "McpToolError",
    "McpUnreachable",
    "NothingSent",
    "ReadMcpEndpoint",
    "RefusedFor",
    "TracedMCPServer",
    "WhichAsking",
    "WriteMcpEndpoint",
    "an_http_client_waiting",
    "every_tool_listed",
    "serving_a_tool_call"
]
