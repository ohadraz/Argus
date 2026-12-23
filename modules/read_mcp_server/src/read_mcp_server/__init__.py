"""The read tier's server: every tool that only looks (spec §12.1, §13).

Offered here is `build_server`, which registers the tools over the ports its root
hands it. And how the repository is searched by meaning - the query itself
(`passages_in`, a `NearestPassages`), how near a passage has to be and how many
are answered - for the script that measures where that floor belongs, which has to
ask what the tool asks.
"""

from __future__ import annotations

from read_mcp_server.meaning import (
    MOST_PASSAGES_WORTH_ANSWERING,
    NEAR_ENOUGH_TO_ANSWER,
    NearestPassages,
    passages_in,
)
from read_mcp_server.server import build_server

__all__ = [
    "MOST_PASSAGES_WORTH_ANSWERING",
    "NEAR_ENOUGH_TO_ANSWER",
    "NearestPassages",
    "build_server",
    "passages_in"
]
