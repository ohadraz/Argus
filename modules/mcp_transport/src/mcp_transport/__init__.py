"""How Argus reaches an MCP server and answers as one: the held client session,
the traced server, and the wire a refusal travels on.

A package of its own so the kernel installs no MCP SDK, no HTTP client and no
ASGI server; the two tiers' clients and both servers take it, and so do the
processes' roots, for where each tier is reached (`ReadMcpEndpoint`,
`WriteMcpEndpoint`), which the server binds and the client dials.
"""

from mcp_transport.endpoints import ReadMcpEndpoint, WriteMcpEndpoint
from mcp_transport.transport import (
    ACTION_META_KEY,
    FENCE_META_KEY,
    PING_SECONDS,
    REFUSAL_KEY,
    SESSION_IDLE_SECONDS,
    Asking,
    AskingBound,
    BuildsClient,
    LostAfterSending,
    McpClient,
    McpToolError,
    McpUnreachable,
    TracedMCPServer,
    WhichAsking,
    an_http_client_waiting,
    every_tool_listed,
    serving_a_tool_call,
)

__all__ = [
    "ACTION_META_KEY",
    "FENCE_META_KEY",
    "PING_SECONDS",
    "REFUSAL_KEY",
    "SESSION_IDLE_SECONDS",
    "Asking",
    "AskingBound",
    "BuildsClient",
    "LostAfterSending",
    "McpClient",
    "McpToolError",
    "McpUnreachable",
    "ReadMcpEndpoint",
    "TracedMCPServer",
    "WhichAsking",
    "WriteMcpEndpoint",
    "an_http_client_waiting",
    "every_tool_listed",
    "serving_a_tool_call"
]
