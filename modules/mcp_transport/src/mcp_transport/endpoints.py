"""Where each MCP tier listens, and where a caller reaches it.

Both sides of one fact, which is why each is declared here rather than by the
server or by the client: the server binds the host and port, and its client
dials the URL they compose into - and waits as long as the endpoint says for an
answer, which only the caller reads. Every process on either side installs this
package, since the transport both ends speak is this package's.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Final

from core import DeclaredSettings
from mitigation_contract import A_CHANGE_TAKES_AT_MOST
from pydantic import Field

# How long a client to each MCP tier waits for a tool's answer before it takes
# the call to be lost - above the slowest tool that tier serves. The read tier's
# slowest reads a whole repository archive, under a thirty-second timeout of its
# own. The write tier's is a restart, which takes no longer than a change may. The
# minute over that is for the question the platform is being asked when the
# restart's time is up, and for what comes before it: up to five seconds at each
# of the tier's database's addresses to reach it, and five more for the run to be
# free.
_READ_MCP_ANSWERED_WITHIN_SECONDS: Final = 120.0
_WRITE_MCP_ANSWERED_WITHIN_SECONDS: Final = (
    A_CHANGE_TAKES_AT_MOST + timedelta(minutes=1)
).total_seconds()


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
    caller finds a server, and finding one authorizes nothing. How long a
    caller waits for an answer is here too, and only the caller reads it.
    """

    write_mcp_host: str = Field(default="localhost")
    write_mcp_port: int = Field(default=8092)
    # How long a client waits for a write tool's answer, in seconds. A call
    # that meets it is asked again only where asking again is harmless, so
    # one below the slowest tool hands a restart that is still being made to a
    # person.
    write_mcp_answered_within_seconds: float = Field(
        default=_WRITE_MCP_ANSWERED_WITHIN_SECONDS, gt=0.0
    )

    @property
    def write_mcp_url(self) -> str:
        """Where a caller reaches the write tier."""
        return f"http://{self.write_mcp_host}:{self.write_mcp_port}"
