"""A stand-in for the part of Argo CD that Argus talks to: an application and the
patch of it, its resource tree, its live resources and the patch of one, the
restart action, a rollback, and the manifests a revision renders.

`HeldByArgoCd` is what one server holds, an `Application` at a time, and
`serving` is the app that answers for it. A suite builds both, so two servers
share nothing and nothing outlives the case that staged it - which is why there
is no `/double-control/*` seam: the case holds the object. The stacks ask the
Target Service's own stand-in, never this.
"""

from argocd_double.application import (
    Application,
    Autoscaler,
    Container,
    Deployed,
    Host,
    Pod,
    ReplicaSet,
    Source,
)
from argocd_double.platform import HeldByArgoCd, Write, WriteTaken
from argocd_double.server import (
    APPLICATION,
    MANIFESTS,
    RESOURCE,
    RESOURCE_ACTION,
    RESOURCE_TREE,
    ROLLBACK,
    serving,
)

__all__ = [
    "APPLICATION",
    "MANIFESTS",
    "RESOURCE",
    "RESOURCE_ACTION",
    "RESOURCE_TREE",
    "ROLLBACK",
    "Application",
    "Autoscaler",
    "Container",
    "Deployed",
    "HeldByArgoCd",
    "Host",
    "Pod",
    "ReplicaSet",
    "Source",
    "Write",
    "WriteTaken",
    "serving"
]
