"""The write tier's server: every tool that changes state (spec §12.1, §13).

Offered here is `build_server`, which registers the tools over the ports its root
hands it, and the holds each change is made under: `holds_in_the_database`, the
real ones, and the shapes a caller supplying its own has to answer (`OpensHolds`,
`HoldForAChange`).
"""

from __future__ import annotations

from write_mcp_server.fencing import HoldForAChange, OpensHolds, holds_in_the_database
from write_mcp_server.server import build_server

__all__ = [
    "HoldForAChange",
    "OpensHolds",
    "build_server",
    "holds_in_the_database"
]
