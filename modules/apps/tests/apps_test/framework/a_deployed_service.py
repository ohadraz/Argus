"""A service deployed under another name than its own, and what tells a tier's process so.

One for both tiers: what is deployed is one declaration, which each root reads for itself
and hands to the adapter it builds.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Final

from argocd_double import (
    APPLICATION,
    MANIFESTS,
    RESOURCE,
    RESOURCE_ACTION,
    RESOURCE_TREE,
    ROLLBACK,
    Application,
    Container,
    Deployed,
    HeldByArgoCd,
    Host,
    Pod,
    Source,
)

# The one service the server is told is deployed under another name, and that name -
# its application's and its Deployment's alike, since the double keeps one for both.
A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME: Final = "shuki-service"
THE_NAME_IT_IS_DEPLOYED_UNDER: Final = "prod-shuki"

# The account the platform writes on every deployment a rollback of Argus's makes, and
# the one each tier is told Argus signs in as.
THE_ACCOUNT_ARGUS_SIGNS_IN_AS: Final = "argus-in-the-suite"

# The platform's own clock, which stands still, after both deployments and the pod.
THE_PLATFORM_S_TIME: Final = datetime(2026, 8, 20, 12, 5, tzinfo=UTC)
WHEN_THE_LAST_ONE_WAS_DEPLOYED: Final = THE_PLATFORM_S_TIME - timedelta(hours=1)
SOME_NODE: Final = "gpu-a100-0"
SOME_CARD: Final = "NVIDIA-A100-SXM4-40GB"

THE_REVISION_RUNNING_NOW: Final = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"
THE_REVISION_BEFORE_IT: Final = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"

_THE_CARD_LABEL: Final = "nvidia.com/gpu.product"
_DONT_CARE_SOURCE: Final = Source(repo_url="https://github.com/dont-care/configs",
                                  path="dont-care")


def a_platform_as_it_starts() -> HeldByArgoCd:
    """A deployment platform holding nothing under the service's own name, and under the
    name it is deployed under an application deployed twice: Argus's own account made
    the first, somebody else's the one running.

    Restarted pods land at once: the server is a process of its own, so its wait between
    looks would be real time.
    """
    held = HeldByArgoCd(signed_in_as=THE_ACCOUNT_ARGUS_SIGNS_IN_AS, now=THE_PLATFORM_S_TIME,
                        rollouts_land_at_once=True)
    held.hold(
        Application(
            THE_NAME_IT_IS_DEPLOYED_UNDER,
            history=[
                Deployed(id=1, revision=THE_REVISION_BEFORE_IT,
                         deployed_at=WHEN_THE_LAST_ONE_WAS_DEPLOYED - timedelta(hours=1),
                         source=_DONT_CARE_SOURCE, by=THE_ACCOUNT_ARGUS_SIGNS_IN_AS),
                Deployed(id=2, revision=THE_REVISION_RUNNING_NOW,
                         deployed_at=WHEN_THE_LAST_ONE_WAS_DEPLOYED,
                         source=_DONT_CARE_SOURCE, by="kuki")
            ],
            renderings={
                revision: [Container(name=THE_NAME_IT_IS_DEPLOYED_UNDER, image=revision)]
                for revision in (THE_REVISION_BEFORE_IT, THE_REVISION_RUNNING_NOW)
            },
            pods=[Pod(name=f"{THE_NAME_IT_IS_DEPLOYED_UNDER}-7d4f9c", node=SOME_NODE,
                      created_at=WHEN_THE_LAST_ONE_WAS_DEPLOYED)]
        ),
        Host(name=SOME_NODE, labels={_THE_CARD_LABEL: SOME_CARD})
    )

    return held


def what_tells_a_tier_of_it(platform_url: str) -> dict[str, str]:
    """The settings that point a tier at the platform served at `platform_url`, say whose
    account is Argus's there, and what the service is deployed as."""
    return {
        "ARGOCD_BASE_URL": platform_url,
        "ARGOCD_APPLICATION_PATH": APPLICATION,
        "ARGOCD_RESOURCE_PATH": RESOURCE,
        "ARGOCD_RESOURCE_ACTION_PATH": RESOURCE_ACTION,
        "ARGOCD_RESOURCE_TREE_PATH": RESOURCE_TREE,
        "ARGOCD_ROLLBACK_PATH": ROLLBACK,
        "ARGOCD_MANIFESTS_PATH": MANIFESTS,
        "ARGOCD_ACTOR": THE_ACCOUNT_ARGUS_SIGNS_IN_AS,
        # Empty on purpose: the double takes no credential, and an inherited one
        # would be sent to it.
        "ARGOCD_AUTH_TOKEN": "",
        "DEPLOYED_SERVICES": json.dumps([{
            "service": A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME,
            "application": THE_NAME_IT_IS_DEPLOYED_UNDER,
            "deployment": THE_NAME_IT_IS_DEPLOYED_UNDER
        }])
    }
