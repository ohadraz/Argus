"""Where each MCP tier listens, and where a caller reaches it.

Both sides of one fact, which is why each is declared here rather than by the
server or by the client: the server binds the host and port, and its client
dials the URL they compose into. Every process on either side installs this
package, since the transport both ends speak is this package's.

How long a caller waits for the read tier's answer is here as well. How long one waits
for the write tier's follows from what a change may take, which is the domain's to say,
so it is declared by that tier's client (`write_mcp_client.WriteMcpWait`).
"""

from __future__ import annotations

from typing import Final

from core import DeclaredSettings
from pydantic import Field

# How long a client to the read tier waits for a tool's answer before it takes
# the call to be lost - above the slowest tool that tier serves, which reads a
# whole repository archive, under a thirty-second timeout of its own.
_READ_MCP_ANSWERED_WITHIN_SECONDS: Final = 120.0


class ReadMcpEndpoint(DeclaredSettings):
    """Where `argus-read-mcp` listens, and where a caller reaches it.

    The server binds the host and port, and `read_mcp_client` dials the URL
    they compose into (`read_mcp_url`) - and waits as long as it says for an
    answer, which only the caller reads.
    """

    read_mcp_host: str = Field(default="localhost")
    read_mcp_port: int = Field(default=8090)
    # How long a client waits for a read tool's answer, in seconds.
    read_mcp_answered_within_seconds: float = Field(
        default=_READ_MCP_ANSWERED_WITHIN_SECONDS, gt=0.0
    )

    @property
    def read_mcp_url(self) -> str:
        """Where a caller reaches the read tier."""
        return f"http://{self.read_mcp_host}:{self.read_mcp_port}"


class WriteMcpEndpoint(DeclaredSettings):
    """Where `argus-write-mcp` listens, and where a caller reaches it.

    Separate from the read tier's endpoint, as the servers are. Two addresses
    rather than one, though - not two tiers: what makes the write tier the
    write tier is that it holds the admin credential and the read server is
    issued none, and that nothing outside the declared set of generic
    mitigations has a function on either (spec §12.1, §13). An address is how a
    caller finds a server, and finding one authorizes nothing.
    """

    write_mcp_host: str = Field(default="localhost")
    write_mcp_port: int = Field(default=8092)

    @property
    def write_mcp_url(self) -> str:
        """Where a caller reaches the write tier."""
        return f"http://{self.write_mcp_host}:{self.write_mcp_port}"
