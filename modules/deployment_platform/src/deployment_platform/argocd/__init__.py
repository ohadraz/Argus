"""The deployment platform, as an Argo CD server answers for it.

`ArgoCd` answers the write port and `ArgoCdReads` the read port, each under its
own tier's settings. Everything else here is the adapter's own: the choreography
each intent takes (`rolling_back`, `scaling`, `pinning`, `accelerators`, and the
sync switch all four hold off, `sync_switch`), what that choreography asks of the
server (`server`), the client that asks it over the wire (`client`), and the
shapes that client reads the answers in (`served`). Beside them, the four names of
the wire's sync policy a suite reads a server's by.
"""

from __future__ import annotations

from deployment_platform.argocd.client import ArgoCdReads, ArgoCdReadSettings, ArgoCdSettings
from deployment_platform.argocd.platform import ArgoCd
from deployment_platform.argocd.served import AUTOMATED, ENABLED, SPEC, SYNC_POLICY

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
