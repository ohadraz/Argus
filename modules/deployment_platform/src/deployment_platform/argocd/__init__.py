"""The deployment platform, as an Argo CD server answers for it.

`ArgoCd` answers the write port and `ArgoCdReads` the read port, each under its
own tier's settings. Everything else here is the adapter's own: the choreography
each intent takes (`rolling_back`, `scaling`, `pinning`, `accelerators`, and the
sync switch all four hold off, `sync_switch`), what that choreography asks of the
server (`server`), and the client that asks it over the wire (`client`). Beside
them, the four names of the wire's sync policy a suite reads a server's by.
"""

from __future__ import annotations

from deployment_platform.argocd.client import (
    AUTOMATED,
    ENABLED,
    SPEC,
    SYNC_POLICY,
    ArgoCdReads,
    ArgoCdReadSettings,
    ArgoCdSettings,
)
from deployment_platform.argocd.platform import ArgoCd

__all__ = [
    "AUTOMATED",
    "ENABLED",
    "SPEC",
    "SYNC_POLICY",
    "ArgoCd",
    "ArgoCdReadSettings",
    "ArgoCdReads",
    "ArgoCdSettings"
]
