"""The deployment platform the write server is put in front of: `argocd_double`,
holding one application an operator declared and deployed twice, and the settings
that say where it is served.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from argocd_double import (
    APPLICATION,
    MANIFESTS,
    RESOURCE,
    RESOURCE_ACTION,
    RESOURCE_TREE,
    ROLLBACK,
    Application,
    Autoscaler,
    Container,
    Deployed,
    HeldByArgoCd,
    Pod,
    Source,
)

SOME_APPLICATION = "io-shop"

# The account the platform writes on every history entry a rollback through the
# write server adds - as a real Argo CD writes the account the credential
# belongs to - and the name the write server is told it signs in as.
THE_ACCOUNT_ARGUS_SIGNS_IN_AS = "Argus"

# The platform's own clock, which stands still: every answer is sent with it as
# its `Date`, which is what a plan is dated by, and every entry a rollback adds
# is stamped with it - so a rollback made from a plan lands at the plan's own
# moment, which is "at or after" it, as a real one lands moments later. After
# both entries of the history it starts with, and after the pod serving started.
THE_PLATFORM_S_TIME = datetime(2026, 8, 20, 12, 5, tzinfo=UTC)
WHEN_THE_POD_SERVING_STARTED = datetime(2026, 8, 20, 11, 6, tzinfo=UTC)
# Where it runs: serving, so on a node.
SOME_NODE = "io-shop-node-1"

# Two entries, because a rollback is addressed to a history entry and an
# application with one entry has nothing to return to. The revisions are commit
# shapes rather than real commits: what a caller can tell from them is which
# entry it came *from*, which is what the descriptor records.
THE_REVISION_RUNNING_NOW = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"
THE_REVISION_BEFORE_IT = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
THE_HISTORY_RUNNING_NOW = 2
THE_HISTORY_BEFORE_IT = 1
# A third the repository has, for somebody to deploy over Argus.
A_REVISION_SOMEBODY_DEPLOYED = "9b2c4e1f0a7d8c6b5e4f3a2d1c0b9a8f7e6d5c4b"
DONT_CARE_SOURCE = Source(repo_url="https://github.com/dont-care/configs", path="dont-care")

# The autoscaler a case may stage beside the Deployment, and the bounds it is
# declared with: room between them for a pin, and a ceiling under the most
# replicas Argus may ask for, so a pin raises the floor to the ceiling itself.
THE_AUTOSCALER_FLOOR = 2
THE_AUTOSCALER_CEILING = 8
THE_AUTOSCALER = Autoscaler(name="io-shop-cpu", floor=THE_AUTOSCALER_FLOOR,
                            ceiling=THE_AUTOSCALER_CEILING)

# What the deployment is running when anybody looks. A scale-out reads it,
# doubles it, and the resource then reports what it was set to - so the round
# trip shows the count came from the platform rather than from a number the
# caller invented.
THE_COUNT_RUNNING = 3


def a_gitops_sync_policy() -> dict[str, Any]:
    """Automated sync as an operator declares it, with `selfHeal` on.

    `selfHeal` is there so that a suspension which disturbed the rest of the
    policy is visible: a caller that wrote an `automated` object of its own, or
    removed the operator's, would lose it.
    """
    return {"automated": {"selfHeal": True}}


def an_application(name: str) -> Application:
    """An application deployed twice and running the second, held to no card and
    with no autoscaler, each revision rendering an image of its own - as a build
    pipeline tags them."""
    return Application(
        name,
        history=[
            Deployed(id=THE_HISTORY_BEFORE_IT, revision=THE_REVISION_BEFORE_IT,
                     deployed_at=datetime(2026, 8, 20, 10, 5, tzinfo=UTC),
                     source=DONT_CARE_SOURCE),
            Deployed(id=THE_HISTORY_RUNNING_NOW, revision=THE_REVISION_RUNNING_NOW,
                     deployed_at=datetime(2026, 8, 20, 11, 5, tzinfo=UTC),
                     source=DONT_CARE_SOURCE)
        ],
        renderings={
            revision: [Container(name=name, image=f"{name}:{revision[:7]}")]
            for revision in (THE_REVISION_BEFORE_IT, THE_REVISION_RUNNING_NOW,
                             A_REVISION_SOMEBODY_DEPLOYED)
        },
        replicas=THE_COUNT_RUNNING,
        pods=[Pod(name=f"{name}-7d4f9c", node=SOME_NODE,
                  created_at=WHEN_THE_POD_SERVING_STARTED)],
        sync_policy=a_gitops_sync_policy()
    )


def a_platform_as_it_starts() -> HeldByArgoCd:
    """A deployment platform holding `SOME_APPLICATION` and nothing any test did to
    it, for a test to stage what somebody did, say when a sync it accepted has
    finished, and read back what it was asked to do and what it is now.

    Restarted pods land at once: the server is a process of its own, so its wait
    between looks would be real time.
    """
    return HeldByArgoCd(an_application(SOME_APPLICATION),
                        signed_in_as=THE_ACCOUNT_ARGUS_SIGNS_IN_AS,
                        now=THE_PLATFORM_S_TIME, rollouts_land_at_once=True)


def the_platform_settings(platform_url: str) -> dict[str, str]:
    """The settings that point the write server at the platform served at
    `platform_url`."""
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
        "ARGOCD_AUTH_TOKEN": ""
    }
