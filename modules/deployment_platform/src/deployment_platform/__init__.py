"""The deployment platform, as Argus needs it (spec §12.1, §13).

A port and the one adapter behind it. The port is named for the role - what
Argus asks of whatever deploys its services - and the adapter for the vendor
that answers today, in `deployment_platform.argocd`. Nothing above the port
sees a route, a selector or a response body, nor how many asks of the platform
one intent takes.

The adapter is not exported here. It is built where a server is wired, and
everything else is handed it typed as a port - so the one module allowed to
name it is the one that has to.

What a deployment of Argus declares of each service it deploys is here too
(`DeployedServiceSettings`): an adapter is handed how a service is deployed, and
declares none of it.
"""

from __future__ import annotations

from deployment_platform.deployed import (
    DeployedAs,
    DeployedAsOf,
    DeployedService,
    DeployedServiceSettings,
)
from deployment_platform.failures import (
    DeploymentPlatformError,
    DeploymentPlatformRefused,
    DeploymentPlatformUnavailable,
)
from deployment_platform.policy import the_first_of_each_stretch
from deployment_platform.port import (
    Applied,
    ComparedRollout,
    DeploymentPlatformReads,
    DeploymentPlatformWrites,
    DeploymentRecord,
    Mark,
    PlatformChange,
    ToldByItsMark,
    ToldByTheAccount,
)
from deployment_platform.refusing import a_platform_refusal

__all__ = [
    "Applied",
    "ComparedRollout",
    "DeployedAs",
    "DeployedAsOf",
    "DeployedService",
    "DeployedServiceSettings",
    "DeploymentPlatformError",
    "DeploymentPlatformReads",
    "DeploymentPlatformRefused",
    "DeploymentPlatformUnavailable",
    "DeploymentPlatformWrites",
    "DeploymentRecord",
    "Mark",
    "PlatformChange",
    "ToldByItsMark",
    "ToldByTheAccount",
    "a_platform_refusal",
    "the_first_of_each_stretch"
]
