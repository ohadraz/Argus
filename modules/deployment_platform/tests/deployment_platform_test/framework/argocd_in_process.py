"""Argo CD as this module's suites reach it: `argocd_double`, served in-process.

Not a second stand-in for Argo CD. The two MCP clients' suites serve the same app
to a real server, and a stand-in of this suite's own would be a second thing to
keep right. Its app is asked here through Starlette's `TestClient`, and each
answer handed to the adapter as the `httpx2.Response` it reads, through the
`transport` seam the adapter has for it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

import argocd_double
import httpx2
from argocd_double import (
    APPLICATION,
    MANIFESTS,
    RESOURCE,
    RESOURCE_ACTION,
    RESOURCE_TREE,
    ROLLBACK,
    HeldByArgoCd,
    serving,
)
from argus_testkit import as_handed
from deployment_platform.argocd import ArgoCdReadSettings, ArgoCdSettings
from fastapi.testclient import TestClient

from deployment_platform_test.framework.seed import (
    ApplicationState,
    Container,
    HistoryEntry,
    PlatformState,
    PodGeneration,
)

# Where the stand-in is addressed. Nothing listens there: the transport answers.
_BASE_URL: Final = "http://argocd.invalid"
# Where every application's own resources are, which the adapter is told too.
_NAMESPACE: Final = "production"
# The node label a card's product is published under, spelled as NVIDIA spells it
# rather than by the adapter's name for it.
_CARD_LABEL: Final = "nvidia.com/gpu.product"
# What a restart is, in Kubernetes' own words, and of which kind of object.
_RESTART_ANNOTATION: Final = "kubectl.kubernetes.io/restartedAt"
_DEPLOYMENT: Final = "Deployment"
# When every pod of a generation started, which no case reads.
_SOME_START: Final = datetime(2026, 11, 25, 9, 6, 2, tzinfo=UTC)


@dataclass(frozen=True)
class ArgoCdInProcess:
    """A server of its own: the transport to it, and how to tell it to finish
    what it was asked."""

    transport: httpx2.MockTransport
    finished: Callable[[], None]


def argo_cd_settings(argus_account: str | None) -> ArgoCdSettings:
    """The write adapter's settings, addressing this stand-in, and recognising
    `argus_account` as Argus's - none, where it is `None`. Every field named, so a
    developer's own environment reaches no case."""
    return as_handed(ArgoCdSettings)(
        argocd_base_url=_BASE_URL,
        argocd_actor=argus_account or "",
        argocd_auth_token="",
        argocd_application_path=APPLICATION,
        argocd_resource_path=RESOURCE,
        argocd_resource_action_path=RESOURCE_ACTION,
        argocd_rollback_path=ROLLBACK,
        argocd_resource_tree_path=RESOURCE_TREE,
        argocd_manifests_path=MANIFESTS,
        scale_namespace=_NAMESPACE,
        restart_namespace=_NAMESPACE
    )


def argo_cd_read_settings(argus_account: str | None) -> ArgoCdReadSettings:
    """The read adapter's settings for the same stand-in, naming none of the
    routes a write goes to."""
    return as_handed(ArgoCdReadSettings)(
        argocd_base_url=_BASE_URL,
        argocd_actor=argus_account or "",
        argocd_read_token="",
        argocd_application_path=APPLICATION,
        argocd_resource_path=RESOURCE,
        argocd_resource_tree_path=RESOURCE_TREE,
        scale_namespace=_NAMESPACE
    )


def argo_cd_holding(state: PlatformState,
                    *,
                    clock: Callable[[], datetime],
                    unreachable: bool = False) -> ArgoCdInProcess:
    """A server of its own holding `state`, its clock standing at what `clock`
    says now.

    `unreachable` is a server nothing reaches: every request fails as a refused
    connection, before a byte of it was sent.
    """
    held = HeldByArgoCd(
        *(_an_application(application) for application in state.applications),
        signed_in_as=state.signed_in_as,
        now=clock(),
        hosts=[argocd_double.Host(name=node.name,
                                  labels={} if node.card is None else {_CARD_LABEL: node.card})
               for node in state.nodes]
    )
    app = TestClient(serving(held), base_url=_BASE_URL)

    def answered(request: httpx2.Request) -> httpx2.Response:
        if unreachable:
            raise httpx2.ConnectError("connection refused", request=request)

        answer = app.request(request.method, str(request.url), headers=dict(request.headers),
                             content=request.content)

        return httpx2.Response(answer.status_code, content=answer.content,
                               headers=dict(answer.headers), request=request)

    return ArgoCdInProcess(transport=httpx2.MockTransport(answered), finished=held.finished)


def _an_application(seeded: ApplicationState) -> argocd_double.Application:
    autoscaler = seeded.autoscaler
    held = argocd_double.Application(
        seeded.name,
        namespace=_NAMESPACE,
        history=[_a_deployment(entry) for entry in seeded.history],
        renderings={rendering.revision: _as_containers(rendering.containers)
                    for rendering in seeded.renderings},
        replicas=seeded.replicas,
        paused=seeded.paused,
        pods=[argocd_double.Pod(name=pod.name, node=pod.node, created_at=pod.started_at)
              for pod in seeded.pods] + _the_pods_of(seeded.generations),
        replica_sets=[
            argocd_double.ReplicaSet(name=made.name,
                                     containers=_as_containers(made.containers),
                                     replicas=made.replicas,
                                     annotations=_restarted(made.restarted_at))
            for made in seeded.generations
        ],
        sync_policy={"automated": {}} if seeded.syncs_itself else None,
        node_selector=({} if seeded.accelerator_pin is None
                       else {_CARD_LABEL: seeded.accelerator_pin}),
        set_by_hand=None if seeded.running is None else _as_containers(seeded.running),
        deployment_status=_a_rollout_s_status(seeded),
        autoscaler=None if autoscaler is None else argocd_double.Autoscaler(
            name=autoscaler.autoscaler.name,
            namespace=autoscaler.autoscaler.namespace,
            floor=autoscaler.bounds.floor,
            ceiling=autoscaler.bounds.ceiling
        )
    )

    if seeded.restarted_at is not None:
        held.patch_live(_DEPLOYMENT, {"spec": {"template": {"metadata": {
            "annotations": _restarted(seeded.restarted_at)
        }}}})

    return held


def _the_pods_of(generations: tuple[PodGeneration, ...]) -> list[argocd_double.Pod]:
    """A pod for each replica of each generation, waiting for a node: none of
    them is placed, so no case about where pods run is handed one."""
    return [argocd_double.Pod(name=f"{made.name}-{number}", node=None, created_at=_SOME_START,
                              replica_set=made.name)
            for made in generations for number in range(made.replicas)]


def _restarted(at: datetime | None) -> dict[str, str]:
    """What a restart leaves on a pod template, as Argo CD's own action writes it."""
    return {} if at is None else {_RESTART_ANNOTATION: at.isoformat()}


def _a_deployment(entry: HistoryEntry) -> argocd_double.Deployed:
    return argocd_double.Deployed(
        id=entry.history_id,
        revision=entry.revision,
        deployed_at=datetime.fromisoformat(entry.deployed_at),
        source=(None if entry.repo_url is None
                else argocd_double.Source(repo_url=entry.repo_url, path=entry.path)),
        by=entry.initiated_by
    )


def _as_containers(containers: tuple[Container, ...]) -> list[argocd_double.Container]:
    return [argocd_double.Container(name=one.name, image=one.image, init=one.init)
            for one in containers]


def _a_rollout_s_status(seeded: ApplicationState) -> dict[str, Any]:
    """The Deployment's own status, saying only what the seed says of it."""
    return {
        **({} if seeded.serving is None else {"replicas": seeded.serving}),
        **({} if seeded.updated is None else {"updatedReplicas": seeded.updated}),
        **({"conditions": [{"type": "Progressing", "status": "False"}]}
           if seeded.has_failed else {})
    }
