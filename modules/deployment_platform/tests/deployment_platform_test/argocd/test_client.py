"""An Argo CD server, as the adapter's two clients ask it and read its answers
in Argus's own values.

The one suite in Argus that knows Argo CD's wire shape. Every intent's
choreography is tested against `ArgoCdServer`, and every read above the port
against the port, so what is pinned here is the whole of what they rely on:
which route each question goes to, the exact body each change is sent as, how
each answer is read - and which failures mean the platform is not there at all.

The platform is a `MockTransport` rather than a stubbed function, so what is
asserted is the request as it would leave the process: method, path, query,
headers and body. A selector dropped or a body reshaped is a request a real
Argo CD answers differently, and nothing above the client could notice.

The cases at the end ask `argocd_double` instead, served in-process
(`framework.argocd_in_process`): what a change leaves the server holding, read
back through the client - what lands later than the answer, a rollback's
history entry, only once the server has been told to finish what it was asked.
"""

from __future__ import annotations

import json
import logging
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import httpx2
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    calling,
    on_a_small_stack,
    one_record_was_logged,
    the_answer_was,
    the_error_left_out,
    the_error_mentioned,
    the_logged_error_left_out,
)
from core import AUTHORIZATION_HEADER, BEARER_SCHEME, parse_iso
from deployment_platform import (
    Applied,
    ComparedRollout,
    DeployedAsOf,
    DeployedService,
    DeployedServiceSettings,
    DeploymentPlatformError,
    DeploymentPlatformReads,
    DeploymentPlatformRefused,
    DeploymentPlatformUnavailable,
    DeploymentRecord,
    Mark,
)
from deployment_platform.argocd import ArgoCdReads, ArgoCdReadSettings, ArgoCdSettings
from deployment_platform.argocd.client import ANOTHER_OPERATION_IN_PROGRESS, ArgoCdClient
from deployment_platform.argocd.server import (
    Autoscaler,
    AutoscalerBounds,
    MarkedObject,
    MarkFound,
    RequestedSync,
    SyncOperations,
    SyncPhase,
    SyncRun,
)
from deployment_platform.argocd.server import HistoryEntry as AnEntryRead
from evidence_contract import PodPlacement, RolloutProgress
from pydantic import ValidationError

from deployment_platform_test.framework import (
    ApplicationState,
    AutoscalerState,
    Container,
    HistoryEntry,
    Node,
    PlatformState,
    Pod,
    Rendering,
    argo_cd_holding,
    argo_cd_settings,
)

SOME_APPLICATION = "io-shop"
SOME_TOKEN = "some-argocd-token"
# The read tier's own credential: an account that can read the platform and
# change nothing on it.
SOME_READ_TOKEN = "some-argocd-read-token"
# The account Argus signs in as, which is how a deployment it started is told
# from anybody else's - and somebody else's.
THE_ACCOUNT_ARGUS_SIGNS_IN_AS = "Argus"
SOMEBODY_ELSE = "buki"
# Every way whose a deployment or a sync is gets told: the account configured
# as Argus's, the one the platform recorded, and what the client says of it.
EVERY_WAY_WHOSE_A_CHANGE_IS_TOLD = [
    # A rollback is recorded as a deployment like any other, under the account
    # that asked for it - so Argus's own is told by that account.
    pytest.param(THE_ACCOUNT_ARGUS_SIGNS_IN_AS, THE_ACCOUNT_ARGUS_SIGNS_IN_AS, True,
                 id="argus-s-own"),
    # The name is configured in one place and recorded in another. Case
    # drifting between them must not quietly read Argus's rollback as a
    # person's, which is the one failure telling them apart exists to prevent.
    pytest.param(THE_ACCOUNT_ARGUS_SIGNS_IN_AS, THE_ACCOUNT_ARGUS_SIGNS_IN_AS.lower(), True,
                 id="in-another-case"),
    pytest.param(THE_ACCOUNT_ARGUS_SIGNS_IN_AS, SOMEBODY_ELSE, False, id="somebody-else-s"),
    # No account recorded is not Argus's account recorded: nobody can say.
    pytest.param(THE_ACCOUNT_ARGUS_SIGNS_IN_AS, None, None, id="nobody-named"),
    # Argus sharing its credential with people cannot tell them apart at all,
    # and saying "not Argus" there would be acting on a guess.
    pytest.param("", THE_ACCOUNT_ARGUS_SIGNS_IN_AS, None, id="no-account-configured")
]
SOME_NAMESPACE = "kuki-production"
DONT_CARE_BASE_URL = "http://argocd.invalid"

# The routes, as a real server spells them - the demo's stand-in is the same
# settings with other values.
THE_APPLICATION = f"/api/v1/applications/{SOME_APPLICATION}"
THE_RESOURCE = f"{THE_APPLICATION}/resource"
THE_RESOURCE_ACTIONS = f"{THE_APPLICATION}/resource/actions/v2"
THE_ROLLBACK = f"{THE_APPLICATION}/rollback"
THE_RESOURCE_TREE = f"{THE_APPLICATION}/resource-tree"
THE_MANIFESTS = f"{THE_APPLICATION}/manifests"

# In the Deployment's own namespace: an autoscaler sizes nothing outside its own.
SOME_AUTOSCALER = Autoscaler(name="io-shop-hpa", namespace=SOME_NAMESPACE)
# How the autoscaler is addressed on the resource route, read and write alike.
THE_AUTOSCALER_SELECTORS = {
    "resourceName": SOME_AUTOSCALER.name,
    "namespace": SOME_AUTOSCALER.namespace,
    "group": "autoscaling",
    "version": "v2",
    "kind": "HorizontalPodAutoscaler"
}

# How the application's own Deployment is addressed on the resource route - read
# and write alike - when a pin to a card is read or set.
THE_DEPLOYMENT_SELECTORS = {
    "resourceName": SOME_APPLICATION,
    "namespace": SOME_NAMESPACE,
    "group": "apps",
    "version": "v1",
    "kind": "Deployment"
}
# The node label GPU Feature Discovery publishes a card's product under, which
# Argo CD reports on a host once it is allow-listed. Spelled out rather than
# imported, because this file is what pins the wire shape.
THE_CARD_LABEL = "nvidia.com/gpu.product"
SOME_CARD = "Tesla-V100-SXM2-16GB"
SOME_OTHER_CARD = "NVIDIA-A100-SXM4-40GB"
# A node of the cluster's.
SOME_NODE = "gpu-node-1"

# What a Deployment's pods start, by container name: the application's own
# container and the init container that runs before it - and another chart's.
THE_IMAGES = {
    SOME_APPLICATION: "io-shop:544cef3",
    "migrate": "io-shop-migrations:544cef3"
}
SOME_OTHER_IMAGES = {"worker": "io-shop-worker:0d8e826"}
# Which of `THE_IMAGES` is an init container rather than one serving.
THE_INIT_CONTAINERS = {"migrate"}

# The mark every write Argus makes is made under: the action row it is made for,
# and when the write tier wrote it - to the millisecond here, so that a moment
# said to the second is seen to be cut there.
SOME_MARK = Mark(
    action_id="6f1c1d2e-0000-4000-8000-0000000000a1",
    written_at=datetime(2026, 11, 18, 13, 5, 0, 417000, tzinfo=UTC)
)
# The mark as it lands on the written object's own metadata. The moment is
# spelled out rather than worked out from the one above: the spelling - UTC, to
# the second, with a `Z` - is the wire shape this file pins.
THE_ACTION_ANNOTATION = "argus/action"
THE_WRITTEN_AT_ANNOTATION = "argus/written-at"
THE_MARKED_METADATA = {
    "annotations": {
        THE_ACTION_ANNOTATION: SOME_MARK.action_id,
        THE_WRITTEN_AT_ANNOTATION: "2026-11-18T13:05:00Z"
    }
}
# The moment the mark above says it was written, read back off the object: cut
# to the second, as it was spelled there.
THE_MOMENT_THE_MARK_SAYS = SOME_MARK.written_at.replace(microsecond=0)

# The pod template's annotation a restart is, and nothing else: what the platform's
# own restart action writes, and `kubectl rollout restart`.
THE_RESTART_ANNOTATION = "kubectl.kubernetes.io/restartedAt"
AN_EARLIER_RESTART = "2026-11-17T08:00:00Z"
SOME_RESTART = "2026-11-18T13:05:00Z"
# What a template may say beside a restart and a card, of which nothing is known.
SOME_ANNOTATION = "kuki.example/buki"
SOME_NODE_LABEL = "disktype"
SOME_IMAGE = "io-shop:544cef3"
AN_EARLIER_IMAGE = "io-shop:0d8e826"
# A fleet whose pods are being replaced, one of them so far: by the Deployment's
# own count, and split between its newest ReplicaSet and the one before.
THE_COUNT_SERVING = 3
THE_COUNT_UPDATED = 1
THE_COUNT_BEHIND = THE_COUNT_SERVING - THE_COUNT_UPDATED
THE_PROGRESS_BEHIND = RolloutProgress(replicas_wanted=THE_COUNT_SERVING,
                                      replicas_serving=THE_COUNT_SERVING,
                                      replicas_updated=THE_COUNT_UPDATED)
THE_OLDER_ONE = "io-shop-6f7c9d8b5"
THE_NEWEST_ONE = "io-shop-7b9d4c6f8"
# A moment a mark says it was written at that does not read as a time.
AN_UNREADABLE_MOMENT = "not a moment"
# What somebody else wrote about an object, which a mark is read from beside.
SOMEBODY_ELSES_ANNOTATIONS = {"kubernetes.io/change-cause": "kubectl scale --replicas=6"}

# The one moment RFC 9110 (5.6.7) spells in each of the three formats a
# recipient must accept - its own examples, read here as the platform's clock.
THE_MOMENT_RFC_9110_SPELLS = datetime(1994, 11, 6, 8, 49, 37, tzinfo=UTC)
THE_IMF_FIXDATE = "Sun, 06 Nov 1994 08:49:37 GMT"
THE_OBSOLETE_RFC_850_DATE = "Sunday, 06-Nov-94 08:49:37 GMT"
THE_ASCTIME_DATE = "Sun Nov  6 08:49:37 1994"
# The IMF-fixdate with a year no `datetime` holds: it parses, and its numbers
# overflow on the way to a moment.
A_DATE_PAST_ANY_MOMENT = THE_IMF_FIXDATE.replace("1994", "99999999999999999999")

# A sync an application is asked for: the revision it is to, the account that
# asked, and the history entry a rollback names.
SOME_REVISION = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
SOME_ACCOUNT = "argus"
# Which is the account Argus signs in as, spelled in another case.
SOME_ACCOUNT_IS_ARGUS_S = True
SOME_HISTORY_ID = 41
# When the controller started a sync, as Argo CD spells it and as Argus reads it.
SOME_SYNC_START = "2026-11-18T13:05:00Z"
THE_SYNC_START_READ = datetime(2026, 11, 18, 13, 5, tzinfo=UTC)
# What the controller says of a run that failed of itself - objects that would
# not apply - which is no stop of anybody's.
A_FAILED_RUN_S_MESSAGE = "one or more objects failed to apply"
# And of a run that errored of itself - the repository it renders from could
# not be reached.
AN_ERRORED_RUN_S_MESSAGE = "rpc error: code = Unavailable desc = connection refused"
# How gitops-engine's `Terminate()` finishes a run somebody terminated: failed,
# saying so, or errored, where the termination itself had errors. Spelled out
# rather than imported, because this file is what pins the wire shape.
THE_TERMINATED_RUN_S_MESSAGE = "Operation terminated"
THE_ERRED_TERMINATION_S_MESSAGE = "Operation termination had errors"
# And errored where it could not read a hook's health while terminating: the
# words `Terminate()` alone writes, followed by whatever error it met - one
# here, as the API server says a resource is gone.
THE_UNREAD_HOOK_S_MESSAGE = (
    "Failed to get hook health: the server could not find the requested resource"
)
# gRPC's code for a request refused for the state the system is in, which Argo
# CD's gateway serves a sync asked during another as.
FAILED_PRECONDITION = 9

GET = "GET"
POST = "POST"
PATCH = "PATCH"

# A service the platform calls something else, and runs in a Deployment called
# something else again, in a namespace of its own: four names no two of which are one.
SOME_SERVICE = "checkout"
THE_SERVICE_S_APPLICATION = "prod-checkout"
THE_SERVICE_S_DEPLOYMENT = "checkout-api"
THE_SERVICE_S_NAMESPACE = "payments"
SOME_DECLARED_SERVICE = DeployedService(service=SOME_SERVICE,
                                        application=THE_SERVICE_S_APPLICATION,
                                        deployment=THE_SERVICE_S_DEPLOYMENT,
                                        namespace=THE_SERVICE_S_NAMESPACE)
THE_DECLARED_APPLICATION = f"/api/v1/applications/{THE_SERVICE_S_APPLICATION}"
THE_DECLARED_DEPLOYMENT_SELECTORS = {
    "resourceName": THE_SERVICE_S_DEPLOYMENT,
    "namespace": THE_SERVICE_S_NAMESPACE,
    "group": "apps",
    "version": "v1",
    "kind": "Deployment"
}


@dataclass
class _Platform:
    """Argo CD's routes, answering what each case set and recording what was asked.

    A route nobody set answers 404, which is what a real server says about an
    application or a route it does not have - so a request sent somewhere it
    should not go fails the case rather than being quietly answered.

    The resource route answers for many resources. An answer set as `named` is
    for the one of that name alone.
    """

    answers: dict[tuple[str, str, str | None], httpx2.Response] = field(default_factory=dict)
    asked: list[httpx2.Request] = field(default_factory=list)

    def answering(self, method: str, path: str, response: httpx2.Response,
                  *, named: str | None = None) -> _Platform:
        self.answers[(method, path, named)] = response
        return self

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(request)
        route = (request.method, request.url.path)

        return self.answers.get(
            (*route, request.url.params.get("resourceName")),
            self.answers.get((*route, None), httpx2.Response(404))
        )


def _a_platform_syncing_nothing() -> _Platform:
    """The platform holding an application nobody has asked a sync of."""
    return _Platform().answering(GET, THE_APPLICATION, _ok(_an_application()))


def _ok(body: Any = None) -> httpx2.Response:
    return httpx2.Response(200, json=body if body is not None else {})


def _ok_dated(date: str | None, body: Any = None) -> httpx2.Response:
    """An answer carrying `date` as its `Date` header, or none where it is `None`."""
    return httpx2.Response(
        200,
        json=body if body is not None else {},
        headers={} if date is None else {"Date": date}
    )


def _deployed_as(*declared: DeployedService) -> DeployedAsOf:
    """How each service is deployed, as a deployment that declares `declared` says."""
    return as_handed(DeployedServiceSettings)(deployed_services=declared).of


def _argo_cd_over(platform: Any,
                  auth_token: str = SOME_TOKEN,
                  argus: str = THE_ACCOUNT_ARGUS_SIGNS_IN_AS,
                  *,
                  declaring: tuple[DeployedService, ...] = ()) -> ArgoCdClient:
    """The write tier's client, configured as a real server would be and reaching
    only `platform`.

    The host does not resolve, so a request that escaped the transport would fail
    as a connection error rather than reach anything real.
    """
    return ArgoCdClient(
        as_handed(ArgoCdSettings)(
            argocd_base_url=DONT_CARE_BASE_URL,
            argocd_auth_token=auth_token,
            argocd_actor=argus,
            argocd_namespace=SOME_NAMESPACE
        ),
        _deployed_as(*declaring),
        transport=httpx2.MockTransport(platform)
    )


def _argo_cd_reads_over(platform: Any,
                        read_token: str = SOME_READ_TOKEN,
                        argus: str = THE_ACCOUNT_ARGUS_SIGNS_IN_AS,
                        base_url: str = DONT_CARE_BASE_URL,
                        *,
                        declaring: tuple[DeployedService, ...] = ()) -> ArgoCdReads:
    """The read tier's adapter, configured as `_argo_cd_over`'s client is for the routes
    a read asks, and reaching only `platform` - or, for `None`, whatever is at
    `base_url`, over the client's own transport."""
    return ArgoCdReads(
        as_handed(ArgoCdReadSettings)(
            argocd_base_url=base_url,
            argocd_read_token=read_token,
            argocd_actor=argus,
            argocd_namespace=SOME_NAMESPACE
        ),
        _deployed_as(*declaring),
        transport=None if platform is None else httpx2.MockTransport(platform)
    )


@pytest.mark.unit
@pytest.mark.parametrize("settings", [ArgoCdReadSettings, ArgoCdSettings])
@pytest.mark.parametrize("handed", [
    pytest.param({}, id="left-out"),
    pytest.param({"argocd_base_url": ""}, id="left-empty")
])
def test_an_argo_cd_nobody_said_the_address_of_is_refused(
    settings: type[ArgoCdReadSettings] | type[ArgoCdSettings], handed: dict[str, str]
) -> None:
    # Taken for the demo's, the process would start, and the first incident would
    # be what found out.
    Scenario() \
        .given(handed) \
        .when(attempting(lambda: as_handed(settings).model_validate(handed))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("argocd_base_url")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("settings", "setting"), [
    (ArgoCdReadSettings, "argocd_application_path"),
    (ArgoCdReadSettings, "argocd_resource_path"),
    (ArgoCdReadSettings, "argocd_resource_tree_path"),
    (ArgoCdSettings, "argocd_resource_action_path"),
    (ArgoCdSettings, "argocd_rollback_path"),
    (ArgoCdSettings, "argocd_manifests_path")
])
def test_a_route_of_argo_cd_s_that_names_anything_else_is_refused_as_it_is_read(
    settings: type[ArgoCdReadSettings] | type[ArgoCdSettings], setting: str
) -> None:
    # Read as it stands, the first incident would be what found out, by a bare `KeyError`.
    a_route_over_another_name = "/api/v1/applications/{name}"

    Scenario() \
        .given(a_route_over_another_name) \
        .when(attempting(lambda: as_handed(settings).model_validate({
            "argocd_base_url": DONT_CARE_BASE_URL, setting: a_route_over_another_name
        }))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(setting),
            the_error_mentioned("{application}")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("signed_in_as", ["bobi:kuki-password", "kuki-password"],
                         ids=["a-user-and-a-password", "a-user-alone"])
@pytest.mark.parametrize(("settings", "token_in"), [
    pytest.param(ArgoCdReadSettings, "argocd_read_token", id="read"),
    pytest.param(ArgoCdSettings, "argocd_auth_token", id="write")
])
def test_a_password_in_argo_cd_s_address_beside_a_token_is_refused(
    settings: type[ArgoCdReadSettings] | type[ArgoCdSettings], token_in: str, signed_in_as: str
) -> None:
    # The password would be sent and the token never, and Argo CD's refusal reads as a
    # token that is wrong. Said by the two settings, and by nothing they hold.
    some_token = "kuki-token"

    Scenario() \
        .given(signed_in_as) \
        .when(attempting(lambda: as_handed(settings).model_validate({
            "argocd_base_url": f"http://{signed_in_as}@argocd.invalid", token_in: some_token
        }))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("ARGOCD_BASE_URL"),
            the_error_mentioned(token_in.upper()),
            the_logged_error_left_out("kuki-password"),
            the_logged_error_left_out(some_token)
        ))


# Every read the read tier asks the platform.
EVERY_READ = [
    pytest.param(lambda argo_cd: argo_cd.deployments_of(SOME_APPLICATION), id="deployments"),
    pytest.param(lambda argo_cd: argo_cd.rollout_of(SOME_APPLICATION), id="rollout"),
    pytest.param(lambda argo_cd: argo_cd.compared_rollout_of(SOME_APPLICATION),
                 id="compared-rollout"),
    pytest.param(lambda argo_cd: argo_cd.placements_of(SOME_APPLICATION), id="placements")
]


def _a_platform_answering_every_read() -> _Platform:
    """The platform answering each of `EVERY_READ` with something to read."""
    return _Platform() \
        .answering(GET, THE_APPLICATION, _ok(_an_application(history=[{
            "id": 7,
            "revision": "26f1d7e",
            "deployedAt": "2026-10-07T09:14:00Z",
            "initiatedBy": {"username": SOMEBODY_ELSE}
        }]))) \
        .answering(GET, THE_RESOURCE, _ok(_a_managed_resource(
            _a_deployment_running(SOME_APPLICATION, THE_IMAGES)
        ))) \
        .answering(GET, THE_RESOURCE_TREE, _ok(_a_placed_tree(
            [_a_pod_on("io-shop-1", "gpu-node-1", "2026-10-07T09:14:00Z")],
            [_a_host("gpu-node-1", SOME_CARD)]
        )))


def _an_application(syncing: dict[str, Any] | None = None,
                    history: list[dict[str, Any]] | None = None,
                    metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    """An application as `GET /api/v1/applications/{name}` returns one.

    `syncing` is the `automated` object, or `None` for an application with none.
    `metadata` is the application's own, where a case says what it carries.
    """
    sync_policy: dict[str, Any] = {} if syncing is None else {"automated": syncing}
    application: dict[str, Any] = {"spec": {"syncPolicy": sync_policy}, "status": {}}

    if history is not None:
        application["status"]["history"] = history

    if metadata is not None:
        application["metadata"] = metadata

    return application


def _a_managed_resource(manifest: dict[str, Any]) -> dict[str, Any]:
    """The resource route's wrapper: the manifest arrives as *text*."""
    return {"manifest": json.dumps(manifest)}


def _a_deployment_running(name: str, images: dict[str, str]) -> dict[str, Any]:
    """A Deployment named `name` whose pods start `images` - those named in
    `THE_INIT_CONTAINERS` as init containers, the rest as containers - beside
    the fields a real template carries and nobody compares."""
    def containers(*, init: bool) -> list[dict[str, Any]]:
        return [{"name": container, "image": image, "imagePullPolicy": "IfNotPresent"}
                for container, image in images.items()
                if (container in THE_INIT_CONTAINERS) is init]

    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": name},
        "spec": {"replicas": 3, "template": {"spec": {
            "initContainers": containers(init=True),
            "containers": containers(init=False)
        }}}
    }


def _a_tree_of(*nodes: dict[str, Any]) -> dict[str, Any]:
    return {"nodes": list(nodes)}


def _a_placed_tree(nodes: list[dict[str, Any]],
                   hosts: list[dict[str, Any]]) -> dict[str, Any]:
    """A tree with the nodes it lists its pods on, as Argo CD reports them."""
    return {"nodes": nodes, "hosts": hosts}


def _a_pod_on(name: str, node: str | None, created_at: str | None) -> dict[str, Any]:
    """A Pod as the tree lists it: its node said only as an info item."""
    pod: dict[str, Any] = {"kind": "Pod", "name": name, "namespace": "dont-care"}

    if created_at is not None:
        pod["createdAt"] = created_at

    if node is not None:
        pod["info"] = [
            {"name": "Status Reason", "value": "Running"},
            {"name": "Node", "value": node}
        ]

    return pod


def _a_host(name: str, card: str | None) -> dict[str, Any]:
    """A node as the tree's `hosts` lists it, labelled with its card where the
    platform reports that label."""
    labels = {"kubernetes.io/hostname": name}

    if card is not None:
        labels[THE_CARD_LABEL] = card

    return {"name": name, "labels": labels}


def _metadata_annotated(annotations: dict[str, str] | None) -> dict[str, Any]:
    """An object's own metadata, carrying `annotations` - or no such key where
    it is `None`, `annotations` being `omitempty` in Kubernetes' `ObjectMeta`."""
    metadata: dict[str, Any] = {"name": SOME_APPLICATION}

    if annotations is not None:
        metadata["annotations"] = annotations

    return metadata


def _an_autoscaler_sizing(deployment: str, kind: str = "Deployment") -> dict[str, Any]:
    """An autoscaler's live manifest, naming what it sizes."""
    return {
        "kind": "HorizontalPodAutoscaler",
        "spec": {"scaleTargetRef": {"apiVersion": "apps/v1", "kind": kind, "name": deployment},
                 "minReplicas": 2, "maxReplicas": 10}
    }


def _an_autoscaler_listed(autoscaler: Autoscaler) -> dict[str, Any]:
    """An autoscaler as the tree lists it, which says nothing of what it sizes."""
    return {"kind": "HorizontalPodAutoscaler", "name": autoscaler.name,
            "namespace": autoscaler.namespace}


def _a_platform_where(kind: MarkedObject, metadata: dict[str, Any]) -> _Platform:
    """The platform with the object `kind` names carrying `metadata` as its own.

    The application on its own route; the Deployment and the autoscaler as live
    manifests on the resource route, the autoscaler listed in the tree under
    `SOME_AUTOSCALER`'s name and namespace.
    """
    if kind == MarkedObject.APPLICATION:
        return _Platform().answering(
            GET, THE_APPLICATION, _ok(_an_application(metadata=metadata))
        )

    if kind == MarkedObject.DEPLOYMENT:
        return _Platform().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
            **_a_deployment_running(SOME_APPLICATION, THE_IMAGES), "metadata": metadata
        })))

    return _Platform() \
        .answering(GET, THE_RESOURCE_TREE, _ok(_a_tree_of({
            "kind": "HorizontalPodAutoscaler",
            "name": SOME_AUTOSCALER.name,
            "namespace": SOME_AUTOSCALER.namespace
        }))) \
        .answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
            **_an_autoscaler_sizing(SOME_APPLICATION), "metadata": metadata
        })))


def _a_platform_with_no_autoscaler() -> _Platform:
    """The platform whose tree lists the application's Deployment and no
    autoscaler - `_a_platform_where`'s autoscaler case, with none to find."""
    return _Platform().answering(GET, THE_RESOURCE_TREE, _ok(_a_tree_of(
        {"kind": "Deployment", "name": SOME_APPLICATION, "namespace": "dont-care"}
    )))


# ---------------------------------------------------------------------------
# Every request
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_every_request_carries_the_platform_credential() -> None:
    # A real Argo CD answers nothing to a caller it cannot identify, and one
    # request sent bare is one question that can never be answered.
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application()))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform, auth_token=SOME_TOKEN)) \
        .when(lambda: argo_cd.is_syncing_itself(SOME_APPLICATION)) \
        .then(lambda _: _the_last_request_carried(
            platform, AUTHORIZATION_HEADER, f"{BEARER_SCHEME} {SOME_TOKEN}"
        ))


@pytest.mark.integration
def test_an_empty_credential_sends_no_authorization_header() -> None:
    # A placeholder would send a real server something meaningless to reject.
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application()))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform, auth_token="")) \
        .when(lambda: argo_cd.is_syncing_itself(SOME_APPLICATION)) \
        .then(lambda _: _the_last_request_carried_no(platform, AUTHORIZATION_HEADER))


@pytest.mark.integration
@pytest.mark.parametrize("read", EVERY_READ)
def test_the_read_tier_s_requests_carry_its_own_credential(
    read: Callable[[DeploymentPlatformReads], object]
) -> None:
    # Never the write tier's: an account that can roll back is one the read
    # tier could roll back with.
    platform = _a_platform_answering_every_read()

    Scenario() \
        .given(argo_cd := _argo_cd_reads_over(platform, read_token=SOME_READ_TOKEN)) \
        .when(lambda: read(argo_cd)) \
        .then(lambda _: _the_last_request_carried(
            platform, AUTHORIZATION_HEADER, f"{BEARER_SCHEME} {SOME_READ_TOKEN}"
        ))


@pytest.mark.integration
def test_an_empty_read_credential_sends_no_authorization_header() -> None:
    # As the write tier's: the demo's stand-in answers a read that carries none.
    platform = _a_platform_answering_every_read()

    Scenario() \
        .given(argo_cd := _argo_cd_reads_over(platform, read_token="")) \
        .when(lambda: argo_cd.deployments_of(SOME_APPLICATION)) \
        .then(lambda _: _the_last_request_carried_no(platform, AUTHORIZATION_HEADER))


@pytest.mark.integration
@pytest.mark.parametrize("read", EVERY_READ)
def test_the_read_tier_asks_what_the_write_tier_asks_and_reads_it_alike(
    read: Callable[[DeploymentPlatformReads], object]
) -> None:
    # One read, two credentials: what each tier sends and makes of the answer
    # is the same request and the same value, so every read pinned below
    # through the write tier's client is pinned for the read tier's too.
    write_tier_s_platform = _a_platform_answering_every_read()
    read_tier_s_platform = _a_platform_answering_every_read()

    Scenario() \
        .given(write_tier_read := read(_argo_cd_over(write_tier_s_platform))) \
        .when(lambda: read(_argo_cd_reads_over(read_tier_s_platform))) \
        .then(all_of(
            the_answer_was(write_tier_read),
            lambda _: _asked_alike(read_tier_s_platform, write_tier_s_platform)
        ))


@pytest.mark.integration
def test_a_platform_that_was_closed_is_asked_nothing_more() -> None:
    # Closed as the process that opened it ends, and its connections with it.
    platform = _a_platform_answering_every_read()
    argo_cd = _argo_cd_reads_over(platform)
    argo_cd.close()

    Scenario() \
        .given(argo_cd) \
        .when(attempting(lambda: argo_cd.deployments_of(SOME_APPLICATION))) \
        .then(lambda _: _only_these_were_asked(platform, []))


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_an_applications_deployments_are_read_from_its_history() -> None:
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application(
        history=[{
            "id": 7,
            "revision": "26f1d7e",
            "deployedAt": "2026-10-07T09:14:00Z",
            "deployStartedAt": "2026-10-07T09:13:00Z",
            "source": {"repoURL": "https://github.com/kuki/configs", "path": "apps/shop"},
            "initiatedBy": {"username": SOMEBODY_ELSE}
        }]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.deployments_of(SOME_APPLICATION)) \
        .then(the_answer_was([
            DeploymentRecord(
                revision="26f1d7e",
                deployed_at=datetime(2026, 10, 7, 9, 14, tzinfo=UTC),
                applied=Applied(revision="26f1d7e",
                                source=json.dumps(SOME_SOURCE, sort_keys=True)),
                repo_url="https://github.com/kuki/configs",
                path="apps/shop",
                initiated_by=SOMEBODY_ELSE,
                made_by_argus=False
            )
        ]))


@pytest.mark.integration
@pytest.mark.parametrize(("argus", "started_by", "whether_it_was_argus"),
                         EVERY_WAY_WHOSE_A_CHANGE_IS_TOLD)
def test_whether_argus_started_a_deployment_is_told_by_the_account_it_signs_in_as(
    argus: str,
    started_by: str | None,
    *, whether_it_was_argus: bool | None
) -> None:
    initiated_by = {} if started_by is None else {"initiatedBy": {"username": started_by}}
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application(
        history=[{"id": 3, "revision": "abc1234", "deployedAt": "2026-10-07T09:00:00Z",
                  **initiated_by}]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform, argus=argus)) \
        .when(lambda: argo_cd.deployments_of(SOME_APPLICATION)[0].made_by_argus) \
        .then(the_answer_was(whether_it_was_argus))


@pytest.mark.integration
def test_a_deployment_s_moment_is_the_instant_whatever_zone_the_platform_wrote_it_in() -> None:
    # The port gives a time, so no reader of it compares two spellings of one.
    two_hours_ahead_of_utc = "2026-10-07T11:14:00+02:00"
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application(
        history=[_a_history_entry(history_id=1, deployed_at=two_hours_ahead_of_utc)]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.deployments_of(SOME_APPLICATION)[0].deployed_at) \
        .then(the_answer_was(datetime(2026, 10, 7, 9, 14, tzinfo=UTC)))


@pytest.mark.integration
def test_a_history_with_a_moment_that_is_not_one_is_refused() -> None:
    # An answer that does not say what was asked, as one out of shape is: the
    # platform is well, and nothing is made up for the entry.
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application(
        history=[_a_history_entry(history_id=1, deployed_at="the day before yesterday")]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.deployments_of(SOME_APPLICATION))) \
        .then(an_error_was_raised(DeploymentPlatformRefused))


@pytest.mark.integration
def test_deployments_come_back_in_the_order_the_platform_served_them() -> None:
    # Ordering by time is a reader's decision, and the rollback's "the one before
    # the one running" is the platform's own order - so this keeps it.
    the_newer = _a_history_entry(history_id=2, deployed_at="2026-10-07T10:00:00Z")
    the_older = _a_history_entry(history_id=1, deployed_at="2026-10-07T09:00:00Z")
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application(
        history=[the_newer, the_older]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: [
            record.revision for record in argo_cd.deployments_of(SOME_APPLICATION)
        ]) \
        .then(the_answer_was([the_newer["revision"], the_older["revision"]]))


@pytest.mark.integration
def test_an_application_never_deployed_has_no_deployments() -> None:
    # `history` is `omitempty` in Argo CD's own type, so its absence is an
    # ordinary answer rather than a malformed one.
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application()))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.deployments_of(SOME_APPLICATION)) \
        .then(the_answer_was([]))


@pytest.mark.integration
@pytest.mark.parametrize(("named", "in_the_address"), [
    pytest.param("some #1", "some%20%231", id="a-hash"),
    pytest.param("some?application", "some%3Fapplication", id="a-question-mark"),
    pytest.param("some/application", "some%2Fapplication", id="a-slash")
])
def test_an_application_is_asked_for_by_its_whole_name(named: str, in_the_address: str) -> None:
    # Put in the address as it is, all after a `#` is dropped and a `/` is another
    # route: what is asked is then another application, or none.
    platform = _Platform()

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.deployments_of(named))) \
        .then(lambda _: _the_last_request_named_the_application(platform, in_the_address))


@pytest.mark.integration
def test_a_deployment_naming_no_source_or_initiator_says_so() -> None:
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application(
        history=[{"id": 3, "revision": "abc1234", "deployedAt": "2026-10-07T09:00:00Z"}]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.deployments_of(SOME_APPLICATION)) \
        .then(the_answer_was([
            DeploymentRecord(
                revision="abc1234",
                deployed_at=datetime(2026, 10, 7, 9, tzinfo=UTC),
                applied=Applied(revision="abc1234", source=json.dumps({})),
                repo_url=None,
                path=None,
                initiated_by=None
            )
        ]))


# A source as the platform serves one, the same source with its keys served in
# the other order - which the platform's own comparison takes as one value - and
# a source somewhere else.
SOME_SOURCE = {"repoURL": "https://github.com/kuki/configs", "path": "apps/shop"}
THE_SAME_SOURCE_REORDERED = {"path": "apps/shop", "repoURL": "https://github.com/kuki/configs"}
ANOTHER_SOURCE = {"repoURL": "https://github.com/kuki/configs", "path": "apps/shop-canary"}
# When an entry landed, as the platform writes it.
SOME_MOMENT_AN_ENTRY_LANDED = "2026-10-07T09:14:00Z"
# Two entries' numbers and when each landed, which a comparison of what they
# applied never reads.
DONT_CARE_EARLIER_HISTORY_ID = 1
DONT_CARE_LATER_HISTORY_ID = 2
DONT_CARE_MOMENT_THE_EARLIER_LANDED = "2026-10-07T09:00:00Z"
DONT_CARE_MOMENT_THE_LATER_LANDED = "2026-10-07T10:00:00Z"
# A second revision an entry of several sources names beside SOME_REVISION.
DONT_CARE_REVISION_OF_ANOTHER_SOURCE = "26f1d7e"


@pytest.mark.integration
def test_an_applications_history_is_read_with_each_entry_s_number_and_what_it_applied() -> None:
    # What the rollback's choreography reads of each entry: the number a
    # rollback is addressed to, and what it applied - its revision and its
    # whole source, the source spelled with its keys sorted - beside what the
    # read tier reads of it.
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application(
        history=[{
            "id": SOME_HISTORY_ID,
            "revision": SOME_REVISION,
            "deployedAt": SOME_MOMENT_AN_ENTRY_LANDED,
            "source": SOME_SOURCE,
            "initiatedBy": {"username": SOMEBODY_ELSE}
        }]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.history_of(SOME_APPLICATION)) \
        .then(the_answer_was([
            AnEntryRead(
                id=SOME_HISTORY_ID,
                revision=SOME_REVISION,
                deployed_at=SOME_MOMENT_AN_ENTRY_LANDED,
                applied=Applied(revision=SOME_REVISION,
                                source=json.dumps(SOME_SOURCE, sort_keys=True)),
                initiated_by=SOMEBODY_ELSE,
                made_by_argus=False
            )
        ]))


@pytest.mark.integration
@pytest.mark.parametrize(
    ("one", "the_other", "alike"),
    [
        pytest.param({"source": SOME_SOURCE}, {"source": THE_SAME_SOURCE_REORDERED}, True,
                     id="one-source-its-keys-in-another-order"),
        pytest.param({}, {"source": None}, True, id="no-source-absent-or-null"),
        pytest.param({}, {"source": {}}, True, id="no-source-absent-or-empty"),
        pytest.param({"source": SOME_SOURCE}, {"source": ANOTHER_SOURCE}, False,
                     id="two-sources")
    ]
)
def test_what_two_entries_applied_compares_as_the_platform_compares_it(
    one: dict[str, Any], the_other: dict[str, Any], *, alike: bool
) -> None:
    # One revision from one source is one deployment however the platform's
    # JSON happens to spell the source: its keys in either order, or none
    # served, written null or written empty, which to the platform's own types
    # are one value. A source somewhere else is a deployment of its own.
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application(
        history=[{"id": DONT_CARE_EARLIER_HISTORY_ID, "revision": SOME_REVISION,
                  "deployedAt": DONT_CARE_MOMENT_THE_EARLIER_LANDED, **one},
                 {"id": DONT_CARE_LATER_HISTORY_ID, "revision": SOME_REVISION,
                  "deployedAt": DONT_CARE_MOMENT_THE_LATER_LANDED, **the_other}]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: [entry.applied for entry in argo_cd.history_of(SOME_APPLICATION)]) \
        .then(_the_two_applied_alike(expected=alike))


@pytest.mark.integration
def test_a_deployment_of_an_image_set_on_the_application_applied_something_else() -> None:
    # An image named on the application and not in the repository: each deployment
    # edits the source and leaves the revision, the repository and the directory
    # as they were. A reader of the history tells the two apart by what they
    # applied, and by nothing else in the record.
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application(
        history=[{"id": number, "revision": SOME_REVISION, "deployedAt": landed_at,
                  "source": {**SOME_SOURCE, "kustomize": {"images": [image]}}}
                 for number, landed_at, image in (
                     (DONT_CARE_EARLIER_HISTORY_ID, DONT_CARE_MOMENT_THE_EARLIER_LANDED,
                      "io-shop:1.4.0"),
                     (DONT_CARE_LATER_HISTORY_ID, DONT_CARE_MOMENT_THE_LATER_LANDED,
                      "io-shop:1.4.1"))]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: [record.applied for record in argo_cd.deployments_of(SOME_APPLICATION)]) \
        .then(_the_two_applied_alike(expected=False))


@pytest.mark.integration
def test_a_history_entry_of_several_sources_is_refused_as_unreadable() -> None:
    # An application deployed from several sources has its entries written with
    # `revisions` and `sources` and no single `revision`, so there is no one
    # revision to read. Refused rather than read short - and as a read's refusal,
    # known to have changed nothing.
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application(
        history=[{"id": SOME_HISTORY_ID,
                  "revisions": [SOME_REVISION, DONT_CARE_REVISION_OF_ANOTHER_SOURCE],
                  "sources": [SOME_SOURCE, ANOTHER_SOURCE],
                  "deployedAt": SOME_MOMENT_AN_ENTRY_LANDED}]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.history_of(SOME_APPLICATION))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            _it_was_known_not_applied(expected=True)
        ))


def _the_two_applied_alike(*, expected: bool) -> Assertion[list[Applied]]:
    def assertion(applied: list[Applied]) -> bool:
        one, the_other = applied

        if (one == the_other) is not expected:
            raise AssertionError(
                f"Expected what the two entries applied to read "
                f"{'alike' if expected else 'apart'}, and they read [{one}] and "
                f"[{the_other}]."
            )

        return True

    return assertion


@pytest.mark.integration
def test_a_deployment_synced_from_the_repositorys_root_names_no_directory() -> None:
    # "." is Argo CD's word for the root, and nothing past this adapter speaks
    # Argo CD: the root is no directory within the repository to name.
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application(
        history=[{"id": 3, "revision": "abc1234", "deployedAt": "2026-10-07T09:00:00Z",
                  "source": {"repoURL": "https://github.com/kuki/configs", "path": "."}}]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.deployments_of(SOME_APPLICATION)[0].path) \
        .then(the_answer_was(None))


@pytest.mark.integration
def test_a_deployment_with_no_revision_is_refused_rather_than_guessed() -> None:
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application(
        history=[{"id": 3, "deployedAt": "2026-10-07T09:00:00Z"}]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.deployments_of(SOME_APPLICATION))) \
        .then(an_error_was_raised(DeploymentPlatformRefused))


@pytest.mark.integration
def test_a_rollout_is_read_from_the_running_deployment() -> None:
    platform = _a_platform_syncing_nothing().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
        "spec": {"replicas": 6},
        "status": {"replicas": 7, "updatedReplicas": 4}
    })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.rollout_of(SOME_APPLICATION)) \
        .then(the_answer_was(RolloutProgress(
            replicas_wanted=6,
            replicas_serving=7,
            replicas_updated=4,
            is_paused=False,
            has_failed=False
        )))


@pytest.mark.integration
def test_the_running_deployment_is_asked_for_by_the_deployment_s_own_selectors() -> None:
    # Argo CD finds a live resource by group, kind, namespace and name, and
    # refuses a request that names none of them.
    platform = _a_platform_syncing_nothing().answering(
        GET, THE_RESOURCE, _ok(_a_managed_resource({"spec": {"replicas": 3}}))
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.rollout_of(SOME_APPLICATION)) \
        .then(lambda _: _the_last_request_was(platform, GET, THE_RESOURCE,
                                              query=THE_DEPLOYMENT_SELECTORS))


@pytest.mark.integration
def test_a_deployment_reporting_no_rollout_status_reads_as_converged() -> None:
    # Nothing in it says any replica is lagging, so none is. Assuming a split
    # would invent an incident out of a field the platform did not fill in.
    platform = _a_platform_syncing_nothing().answering(
        GET, THE_RESOURCE, _ok(_a_managed_resource({"spec": {"replicas": 3}}))
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.rollout_of(SOME_APPLICATION)) \
        .then(the_answer_was(RolloutProgress(
            replicas_wanted=3,
            replicas_serving=3,
            replicas_updated=3,
            is_paused=False,
            has_failed=False
        )))


@pytest.mark.integration
@pytest.mark.parametrize(
    ("status", "serving", "updated"),
    [
        ({"replicas": 3}, 3, 0),
        ({"updatedReplicas": 2}, 0, 2),
        ({"conditions": [{"type": "Progressing", "status": "True"}]}, 0, 0),
        ({"observedGeneration": 4}, 0, 0)
    ],
    ids=[
        "no replica updated yet",
        "no replica counted yet",
        "conditions and no count",
        "a generation observed and no count"
    ]
)
def test_a_count_the_status_leaves_out_is_zero(
    status: dict[str, Any], serving: int, updated: int
) -> None:
    # Kubernetes writes no count of zero, so in a status that says anything the
    # one missing is zero. Read as the count asked for, a rollout that has not
    # replaced a single pod reads as finished.
    platform = _a_platform_syncing_nothing().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
        "spec": {"replicas": 3},
        "status": status
    })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.rollout_of(SOME_APPLICATION)) \
        .then(the_answer_was(RolloutProgress(
            replicas_wanted=3,
            replicas_serving=serving,
            replicas_updated=updated,
            is_paused=False,
            has_failed=False
        )))


@pytest.mark.integration
def test_a_deployment_scaled_to_nothing_has_converged() -> None:
    # Every count of it is zero, so its status writes none of them.
    platform = _a_platform_syncing_nothing().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
        "spec": {"replicas": 0},
        "status": {"observedGeneration": 4}
    })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.rollout_of(SOME_APPLICATION).has_converged) \
        .then(the_answer_was(expected=True))


@pytest.mark.integration
def test_a_status_of_the_generation_before_is_read_as_one_awaiting_the_platform() -> None:
    # The moment after a rollback is written: the status still counts every
    # replica as updated and still says the rollout before it failed, both of the
    # generation before. Reported as served, and said to be of before the change.
    platform = _a_platform_syncing_nothing().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
        "metadata": {"generation": 5},
        "spec": {"replicas": 3, "paused": True},
        "status": {
            "observedGeneration": 4,
            "replicas": 3,
            "updatedReplicas": 3,
            "conditions": [{"type": "Progressing", "status": "False"}]
        }
    })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.rollout_of(SOME_APPLICATION)) \
        .then(the_answer_was(RolloutProgress(
            replicas_wanted=3,
            replicas_serving=3,
            replicas_updated=3,
            is_paused=True,
            has_failed=True,
            is_awaiting_the_platform=True
        )))


@pytest.mark.integration
@pytest.mark.parametrize(
    ("status", "serving"),
    [
        ({}, 0),
        ({"replicas": 3, "updatedReplicas": 3}, 3)
    ],
    ids=["an empty status", "a status naming no generation"]
)
def test_a_deployment_the_platform_has_never_looked_at_is_awaiting_it(
    status: dict[str, int], serving: int
) -> None:
    # Kubernetes stores a new Deployment as generation 1 and leaves the observed one
    # out while it is zero. Read as saying nothing, a deployment with no pod yet
    # reads as one whose every replica arrived.
    platform = _a_platform_syncing_nothing().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
        "metadata": {"generation": 1},
        "spec": {"replicas": 3},
        "status": status
    })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.rollout_of(SOME_APPLICATION)) \
        .then(the_answer_was(RolloutProgress(
            replicas_wanted=3,
            replicas_serving=serving,
            replicas_updated=serving,
            is_awaiting_the_platform=True
        )))


@pytest.mark.integration
def test_replicas_the_platform_says_are_unavailable_are_counted() -> None:
    # The moment after a scale-out: Kubernetes counts a pod in `replicas` as soon as
    # it is created, and in `unavailableReplicas` until it serves.
    platform = _a_platform_syncing_nothing().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
        "metadata": {"generation": 5},
        "spec": {"replicas": 6},
        "status": {
            "observedGeneration": 5,
            "replicas": 6,
            "updatedReplicas": 6,
            "availableReplicas": 3,
            "unavailableReplicas": 3
        }
    })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.rollout_of(SOME_APPLICATION)) \
        .then(the_answer_was(RolloutProgress(
            replicas_wanted=6,
            replicas_serving=6,
            replicas_updated=6,
            replicas_unavailable=3
        )))


@pytest.mark.integration
@pytest.mark.parametrize(
    ("metadata", "observed"),
    [
        ({"generation": 5}, {"observedGeneration": 5}),
        ({"generation": 5}, {"observedGeneration": 6}),
        ({}, {"observedGeneration": 4}),
        ({}, {})
    ],
    ids=[
        "observed",
        "observed past the one read",
        "a deployment naming no generation",
        "neither naming one"
    ]
)
def test_a_status_not_known_to_be_behind_is_read_as_it_stands(
    metadata: dict[str, int], observed: dict[str, int]
) -> None:
    # Behind is the Deployment's own number being past the one observed. Where the
    # Deployment names none, nothing says the counts are old, and a platform that
    # serves no generation would otherwise have no rollout that ever finished.
    platform = _a_platform_syncing_nothing().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
        "metadata": metadata,
        "spec": {"replicas": 3},
        "status": {"replicas": 3, "updatedReplicas": 3, **observed}
    })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.rollout_of(SOME_APPLICATION)) \
        .then(the_answer_was(RolloutProgress(
            replicas_wanted=3,
            replicas_serving=3,
            replicas_updated=3,
            is_paused=False,
            has_failed=False
        )))


@pytest.mark.integration
def test_a_paused_rollout_says_so() -> None:
    platform = _a_platform_syncing_nothing().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
        "spec": {"replicas": 3, "paused": True},
        "status": {"replicas": 3, "updatedReplicas": 1}
    })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.rollout_of(SOME_APPLICATION).is_paused) \
        .then(the_answer_was(expected=True))


@pytest.mark.integration
@pytest.mark.parametrize(
    "condition",
    [
        {"type": "ReplicaFailure", "status": "True"},
        {"type": "Progressing", "status": "False"}
    ],
    ids=["pods it could not create", "no progress within the deadline"]
)
def test_a_deployment_the_platform_cannot_finish_has_failed(
    condition: dict[str, str]
) -> None:
    platform = _a_platform_syncing_nothing().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
        "spec": {"replicas": 6},
        "status": {"replicas": 3, "updatedReplicas": 3, "conditions": [condition]}
    })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.rollout_of(SOME_APPLICATION).has_failed) \
        .then(the_answer_was(expected=True))


@pytest.mark.integration
def test_a_deployment_still_progressing_has_not_failed() -> None:
    # A paused Deployment reports `Progressing` as `Unknown`, and an ordinary one
    # as `True`; neither is the platform saying it cannot finish.
    platform = _a_platform_syncing_nothing().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
        "spec": {"replicas": 6},
        "status": {
            "replicas": 6,
            "updatedReplicas": 3,
            "conditions": [{"type": "Progressing", "status": "Unknown"}]
        }
    })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.rollout_of(SOME_APPLICATION).has_failed) \
        .then(the_answer_was(expected=False))


@pytest.mark.integration
def test_a_manifest_that_does_not_say_its_size_is_refused() -> None:
    # A guessed count is how a scale-out halves a shop serving three, and how a
    # rollout nobody can read is reported as one that converged.
    platform = _a_platform_syncing_nothing().answering(
        GET, THE_RESOURCE, _ok(_a_managed_resource({"spec": {}}))
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.rollout_of(SOME_APPLICATION))) \
        .then(an_error_was_raised(DeploymentPlatformRefused))


@pytest.mark.integration
def test_a_resource_whose_manifest_is_not_json_is_refused() -> None:
    platform = _a_platform_syncing_nothing().answering(
        GET, THE_RESOURCE, _ok({"manifest": "kind: Deployment"})
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.rollout_of(SOME_APPLICATION))) \
        .then(an_error_was_raised(DeploymentPlatformRefused))


# ---------------------------------------------------------------------------
# What a rollout replaces: another make of pod, or the same one again
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize(("replaced", "live", "metadata"), [
    pytest.param({}, {"annotations": {THE_RESTART_ANNOTATION: SOME_RESTART}}, {},
                 id="restarted"),
    pytest.param({"annotations": {THE_RESTART_ANNOTATION: AN_EARLIER_RESTART}},
                 {"annotations": {THE_RESTART_ANNOTATION: SOME_RESTART}}, {},
                 id="restarted-again"),
    pytest.param({"annotations": {SOME_ANNOTATION: "kuki"}},
                 {"annotations": {SOME_ANNOTATION: "kuki", THE_RESTART_ANNOTATION: SOME_RESTART}},
                 {}, id="restarted-beside-another-annotation"),
    # Argus's own mark is what says to look: a hold leaves nothing on the template
    # but the card, and its release leaves an empty selector or none at all.
    pytest.param({}, {"node_selector": {THE_CARD_LABEL: SOME_CARD}}, THE_MARKED_METADATA,
                 id="held-to-a-card"),
    pytest.param({"node_selector": {THE_CARD_LABEL: SOME_OTHER_CARD}},
                 {"node_selector": {THE_CARD_LABEL: SOME_CARD}}, THE_MARKED_METADATA,
                 id="held-to-another-card"),
    pytest.param({"node_selector": {THE_CARD_LABEL: SOME_CARD}}, {"node_selector": {}},
                 THE_MARKED_METADATA, id="let-go-of-a-card-leaving-an-empty-selector"),
    pytest.param({"node_selector": {THE_CARD_LABEL: SOME_CARD}}, {}, THE_MARKED_METADATA,
                 id="let-go-of-a-card-leaving-no-selector"),
    pytest.param({"node_selector": {THE_CARD_LABEL: SOME_CARD, SOME_NODE_LABEL: "ssd"}},
                 {"node_selector": {SOME_NODE_LABEL: "ssd"}}, THE_MARKED_METADATA,
                 id="let-go-of-a-card-beside-another-label")
])
def test_pods_only_restarted_or_moved_to_a_card_are_replaced_by_ones_alike(
    replaced: dict[str, Any], live: dict[str, Any], metadata: dict[str, Any]
) -> None:
    # Kubernetes counts them as not updated, as it counts the pods of a revision
    # being replaced. Read as those, a restart is two versions serving at once.
    platform = _a_platform_replacing(
        _a_deployment_behind(_a_template(**live), metadata=metadata),
        _a_replica_set(THE_OLDER_ONE, _a_template(**replaced), replicas=THE_COUNT_BEHIND),
        _a_replica_set(THE_NEWEST_ONE, _a_template(**live), replicas=THE_COUNT_UPDATED)
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.compared_rollout_of(SOME_APPLICATION)) \
        .then(the_answer_was(ComparedRollout(progress=THE_PROGRESS_BEHIND,
                                             replicas_replaced_alike=THE_COUNT_BEHIND)))


@pytest.mark.integration
@pytest.mark.parametrize("replaced", [
    pytest.param({"image": AN_EARLIER_IMAGE}, id="another-image"),
    pytest.param({"env": {"PRICES": "v1"}}, id="a-setting-since-removed"),
    pytest.param({"annotations": {SOME_ANNOTATION: "kuki"}}, id="another-annotation"),
    pytest.param({"labels": {"tier": "web"}}, id="another-label"),
    pytest.param({"node_selector": {SOME_NODE_LABEL: "ssd"}}, id="held-to-other-nodes")
])
def test_pods_that_differ_in_anything_else_are_being_replaced_by_another_make(
    replaced: dict[str, Any]
) -> None:
    # The restart annotation stays on the template for good, so the deployment of
    # a new revision after one carries it as well. Only what is known to change
    # nothing the pods run is looked past.
    live = _a_template(annotations={THE_RESTART_ANNOTATION: SOME_RESTART})
    platform = _a_platform_replacing(
        _a_deployment_behind(live),
        _a_replica_set(THE_OLDER_ONE, _a_template(**replaced), replicas=THE_COUNT_BEHIND),
        _a_replica_set(THE_NEWEST_ONE, live, replicas=THE_COUNT_UPDATED)
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.compared_rollout_of(SOME_APPLICATION)) \
        .then(the_answer_was(ComparedRollout(progress=THE_PROGRESS_BEHIND,
                                             replicas_replaced_alike=0)))


@pytest.mark.integration
def test_a_rollout_restarted_half_way_tells_the_replicas_of_each_make_apart() -> None:
    # Paused at three of six and then restarted: no pod is on the newest template,
    # so Kubernetes counts none as updated, and only three run what came before.
    half, both_halves = 3, 6
    platform = _a_platform_replacing(
        _a_deployment_behind(_a_template(annotations={THE_RESTART_ANNOTATION: SOME_RESTART}),
                             serving=both_halves, updated=0, paused=True),
        _a_replica_set(THE_OLDER_ONE, _a_template(image=AN_EARLIER_IMAGE), replicas=half),
        _a_replica_set(THE_NEWEST_ONE, _a_template(), replicas=half)
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.compared_rollout_of(SOME_APPLICATION).replicas_replaced_alike) \
        .then(the_answer_was(half))


@pytest.mark.integration
def test_a_replica_of_another_make_is_counted_however_the_reads_disagree() -> None:
    # The Deployment is read a moment before its ReplicaSets, which by then hold
    # more pods than it counted behind. One of another make was found, so at least
    # one of those behind is it.
    platform = _a_platform_replacing(
        _a_deployment_behind(_a_template(annotations={THE_RESTART_ANNOTATION: SOME_RESTART})),
        _a_replica_set(THE_OLDER_ONE, _a_template(image=AN_EARLIER_IMAGE), replicas=1),
        _a_replica_set(THE_NEWEST_ONE, _a_template(), replicas=THE_COUNT_BEHIND)
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.compared_rollout_of(SOME_APPLICATION).replicas_replaced_alike) \
        .then(the_answer_was(THE_COUNT_BEHIND - 1))


@pytest.mark.integration
@pytest.mark.parametrize(("annotations", "deployment"), [
    pytest.param({}, {}, id="neither-restarted-nor-written-by-argus"),
    pytest.param({THE_RESTART_ANNOTATION: SOME_RESTART}, {"updated": THE_COUNT_SERVING},
                 id="every-replica-updated"),
    pytest.param({THE_RESTART_ANNOTATION: SOME_RESTART},
                 {"metadata": {"generation": 5}, "observed": 4}, id="not-looked-at-yet")
])
def test_a_rollout_with_nothing_to_tell_apart_costs_no_read_beyond_the_deployment(
    annotations: dict[str, str], deployment: dict[str, Any]
) -> None:
    platform = _a_platform_replacing(
        _a_deployment_behind(_a_template(annotations=annotations), **deployment)
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.compared_rollout_of(SOME_APPLICATION).replicas_replaced_alike) \
        .then(all_of(the_answer_was(0),
                     lambda _: _only_these_were_asked(platform, [(GET, THE_RESOURCE)])))


@pytest.mark.integration
def test_how_far_a_restart_has_got_is_the_deployment_s_own_count() -> None:
    # What a wait for a change to arrive asks: every pod on the newest template,
    # whatever the ones before it were.
    template = _a_template(annotations={THE_RESTART_ANNOTATION: SOME_RESTART})
    platform = _a_platform_replacing(_a_deployment_behind(template)) \
        .answering(GET, THE_APPLICATION, _ok(_an_application()))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.rollout_of(SOME_APPLICATION)) \
        .then(all_of(the_answer_was(THE_PROGRESS_BEHIND),
                     lambda _: _only_these_were_asked(platform, [
                         (GET, THE_APPLICATION), (GET, THE_RESOURCE)
                     ])))


@pytest.mark.integration
def test_a_replica_set_with_pods_is_read_by_its_own_selectors() -> None:
    template = _a_template(annotations={THE_RESTART_ANNOTATION: SOME_RESTART})
    platform = _a_platform_replacing(
        _a_deployment_behind(template),
        _a_replica_set(THE_OLDER_ONE, _a_template(), replicas=THE_COUNT_BEHIND)
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.compared_rollout_of(SOME_APPLICATION)) \
        .then(lambda _: _the_last_request_was(platform, GET, THE_RESOURCE, query={
            **THE_DEPLOYMENT_SELECTORS, "kind": "ReplicaSet", "resourceName": THE_OLDER_ONE
        }))


@pytest.mark.integration
def test_only_the_replica_sets_of_the_deployment_that_have_pods_are_compared() -> None:
    # A Deployment keeps its last ten, empty, and an application may hold another
    # Deployment beside its own. Each of these differs, and none is being replaced.
    template = _a_template(annotations={THE_RESTART_ANNOTATION: SOME_RESTART})
    another_make = _a_template(image=AN_EARLIER_IMAGE)
    platform = _a_platform_replacing(
        _a_deployment_behind(template),
        _a_replica_set(THE_OLDER_ONE, _a_template(), replicas=THE_COUNT_BEHIND),
        _a_replica_set("io-shop-0000000001", another_make, replicas=0),
        # Its one pod is going, so the tree lists it and the ReplicaSet does not count it.
        _a_replica_set("io-shop-0000000002", another_make, replicas=0, pods_listed=1),
        _a_replica_set("io-shop-worker-0000000003", another_make, replicas=1,
                       of_deployment="io-shop-worker")
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.compared_rollout_of(SOME_APPLICATION).replicas_replaced_alike) \
        .then(the_answer_was(THE_COUNT_BEHIND))


@pytest.mark.integration
@pytest.mark.parametrize("found", ["nothing", "only-the-newest"])
def test_replicas_behind_that_no_replica_set_accounts_for_are_refused(found: str) -> None:
    # Told as a restart, a rollout of a new revision that finished between the two
    # reads would be one that never changed a thing.
    template = _a_template(annotations={THE_RESTART_ANNOTATION: SOME_RESTART})
    the_newest = _a_replica_set(THE_NEWEST_ONE, template, replicas=THE_COUNT_SERVING)
    platform = _a_platform_replacing(_a_deployment_behind(template),
                                     *([the_newest] if found == "only-the-newest" else []))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.compared_rollout_of(SOME_APPLICATION))) \
        .then(an_error_was_raised(DeploymentPlatformRefused))


@pytest.mark.integration
@pytest.mark.parametrize(("updated", "said"), [
    pytest.param(THE_COUNT_SERVING - 1, "1 replica not updated", id="one"),
    pytest.param(THE_COUNT_UPDATED, f"{THE_COUNT_BEHIND} replicas not updated", id="several")
])
def test_a_refusal_counts_the_replicas_nothing_accounts_for(updated: int, said: str) -> None:
    # A person and the model both read the sentence.
    template = _a_template(annotations={THE_RESTART_ANNOTATION: SOME_RESTART})
    platform = _a_platform_replacing(_a_deployment_behind(template, updated=updated))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.compared_rollout_of(SOME_APPLICATION))) \
        .then(the_error_mentioned(said))


@pytest.mark.integration
def test_a_replica_set_that_could_not_be_read_is_an_outage_and_not_a_restart() -> None:
    template = _a_template(annotations={THE_RESTART_ANNOTATION: SOME_RESTART})
    platform = _a_platform_replacing(
        _a_deployment_behind(template),
        _a_replica_set(THE_OLDER_ONE, _a_template(), replicas=THE_COUNT_BEHIND)
    ).answering(GET, THE_RESOURCE, httpx2.Response(503), named=THE_OLDER_ONE)

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.compared_rollout_of(SOME_APPLICATION))) \
        .then(an_error_was_raised(DeploymentPlatformUnavailable))


def _a_template(*,
                image: str = SOME_IMAGE,
                env: dict[str, str] | None = None,
                labels: dict[str, str] | None = None,
                annotations: dict[str, str] | None = None,
                node_selector: dict[str, str] | None = None) -> dict[str, Any]:
    """A Deployment's pod template, saying of each thing only what a case does."""
    container: dict[str, Any] = {"name": SOME_APPLICATION, "image": image}

    if env is not None:
        container["env"] = [{"name": name, "value": value} for name, value in env.items()]

    return {
        "metadata": {
            "labels": {"app": SOME_APPLICATION, **(labels or {})},
            **({} if annotations is None else {"annotations": annotations})
        },
        "spec": {
            "containers": [container],
            **({} if node_selector is None else {"nodeSelector": node_selector})
        }
    }


def _a_deployment_behind(template: dict[str, Any],
                         *,
                         serving: int = THE_COUNT_SERVING,
                         updated: int = THE_COUNT_UPDATED,
                         observed: int | None = None,
                         paused: bool = False,
                         metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    """A Deployment with some of its pods not on its newest template."""
    return {
        "metadata": metadata or {},
        "spec": {"replicas": serving, "paused": paused, "template": template},
        "status": {"replicas": serving, "updatedReplicas": updated,
                   **({} if observed is None else {"observedGeneration": observed})}
    }


@dataclass(frozen=True)
class _ReplicaSet:
    """One ReplicaSet: its node in the tree, the pods listed as its own, and its
    manifest."""

    name: str
    nodes: list[dict[str, Any]]
    manifest: dict[str, Any]


def _a_replica_set(name: str,
                   template: dict[str, Any],
                   *,
                   replicas: int,
                   pods_listed: int | None = None,
                   of_deployment: str = SOME_APPLICATION) -> _ReplicaSet:
    """A ReplicaSet made from `template`, which Kubernetes labels with the
    ReplicaSet's own hash."""
    def owned_by(kind: str, owner: str) -> list[dict[str, Any]]:
        return [{"group": "apps", "version": "v1", "kind": kind,
                 "namespace": SOME_NAMESPACE, "name": owner}]

    labels = {**template["metadata"]["labels"],
              "pod-template-hash": name.rpartition("-")[-1]}

    return _ReplicaSet(
        name=name,
        nodes=[
            {"group": "apps", "version": "v1", "kind": "ReplicaSet", "name": name,
             "namespace": SOME_NAMESPACE,
             "parentRefs": owned_by("Deployment", of_deployment)},
            *({**_a_pod_on(f"{name}-{number}", node=SOME_NODE, created_at=None),
               "parentRefs": owned_by("ReplicaSet", name)}
              for number in range(replicas if pods_listed is None else pods_listed))
        ],
        manifest={
            "metadata": {"name": name, "labels": labels},
            "spec": {"replicas": replicas, "template": {
                **template, "metadata": {**template["metadata"], "labels": labels}
            }},
            "status": {"replicas": replicas}
        }
    )


def _a_platform_replacing(deployment: dict[str, Any],
                          *replica_sets: _ReplicaSet) -> _Platform:
    """The platform holding `deployment` and `replica_sets`, each found by name."""
    platform = _Platform() \
        .answering(GET, THE_RESOURCE, _ok(_a_managed_resource(deployment)),
                   named=SOME_APPLICATION) \
        .answering(GET, THE_RESOURCE_TREE, _ok(_a_tree_of(
            *(node for one in replica_sets for node in one.nodes)
        )))

    for one in replica_sets:
        platform.answering(GET, THE_RESOURCE, _ok(_a_managed_resource(one.manifest)),
                           named=one.name)

    return platform


# ---------------------------------------------------------------------------
# A service the platform calls something else
# ---------------------------------------------------------------------------


# Everything the platform is asked of a service, by the service's own name.
EVERY_ASK_OF_THE_DECLARED_SERVICE = [
    pytest.param(lambda argo_cd: argo_cd.now(SOME_SERVICE), id="now"),
    pytest.param(lambda argo_cd: argo_cd.deployments_of(SOME_SERVICE), id="deployments"),
    pytest.param(lambda argo_cd: argo_cd.history_of(SOME_SERVICE), id="history"),
    pytest.param(lambda argo_cd: argo_cd.rollout_of(SOME_SERVICE), id="rollout"),
    pytest.param(lambda argo_cd: argo_cd.compared_rollout_of(SOME_SERVICE),
                 id="compared-rollout"),
    pytest.param(lambda argo_cd: argo_cd.placements_of(SOME_SERVICE), id="placements"),
    pytest.param(lambda argo_cd: argo_cd.scaling_of(SOME_SERVICE), id="scaling"),
    pytest.param(lambda argo_cd: argo_cd.newest_pod_started_at(SOME_SERVICE), id="newest-pod"),
    pytest.param(lambda argo_cd: argo_cd.sync_operations_of(SOME_SERVICE), id="syncs"),
    pytest.param(lambda argo_cd: argo_cd.is_syncing_itself(SOME_SERVICE), id="syncing-itself"),
    *[pytest.param(lambda argo_cd, kind=kind: argo_cd.mark_on(SOME_SERVICE, kind),
                   id=f"mark-on-the-{kind}") for kind in MarkedObject],
    pytest.param(lambda argo_cd: argo_cd.autoscaler_of(SOME_SERVICE), id="autoscaler"),
    pytest.param(lambda argo_cd: argo_cd.autoscaler_bounds(SOME_SERVICE, SOME_AUTOSCALER),
                 id="autoscaler-bounds"),
    pytest.param(lambda argo_cd: argo_cd.accelerator_pin_of(SOME_SERVICE), id="card"),
    pytest.param(lambda argo_cd: argo_cd.images_running(SOME_SERVICE), id="images-running"),
    pytest.param(lambda argo_cd: argo_cd.images_at(SOME_SERVICE, SOME_REVISION), id="images-at"),
    pytest.param(lambda argo_cd: argo_cd.suspend_sync(SOME_SERVICE, SOME_MARK), id="suspend"),
    pytest.param(lambda argo_cd: argo_cd.resume_sync(SOME_SERVICE, SOME_MARK), id="resume"),
    pytest.param(lambda argo_cd: argo_cd.scale(SOME_SERVICE, 6, SOME_MARK), id="scale"),
    pytest.param(lambda argo_cd: argo_cd.roll_back(SOME_SERVICE, SOME_HISTORY_ID), id="rollback"),
    pytest.param(lambda argo_cd: argo_cd.restart(SOME_SERVICE), id="restart"),
    pytest.param(lambda argo_cd: argo_cd.set_autoscaler_floor(SOME_SERVICE, SOME_AUTOSCALER, 5,
                                                              SOME_MARK), id="floor"),
    pytest.param(lambda argo_cd: argo_cd.set_accelerator_pin(SOME_SERVICE, SOME_CARD, SOME_MARK),
                 id="pin")
]

# And each of them that is about its Deployment.
EVERY_ASK_OF_THE_DECLARED_DEPLOYMENT = [
    pytest.param(lambda argo_cd: argo_cd.rollout_of(SOME_SERVICE), {}, id="rollout"),
    pytest.param(lambda argo_cd: argo_cd.mark_on(SOME_SERVICE, MarkedObject.DEPLOYMENT), {},
                 id="mark"),
    pytest.param(lambda argo_cd: argo_cd.accelerator_pin_of(SOME_SERVICE), {}, id="card"),
    pytest.param(lambda argo_cd: argo_cd.images_running(SOME_SERVICE), {}, id="images-running"),
    pytest.param(lambda argo_cd: argo_cd.scale(SOME_SERVICE, 6, SOME_MARK),
                 {"patchType": "application/merge-patch+json"}, id="scale"),
    pytest.param(lambda argo_cd: argo_cd.set_accelerator_pin(SOME_SERVICE, SOME_CARD, SOME_MARK),
                 {"patchType": "application/merge-patch+json"}, id="pin")
]


@pytest.mark.integration
@pytest.mark.parametrize("ask", EVERY_ASK_OF_THE_DECLARED_SERVICE)
def test_a_service_is_asked_about_by_the_application_it_is_declared_to_be(
    ask: Callable[[ArgoCdClient], object]
) -> None:
    # Asked by the service's name, the platform answers of another application, or that
    # there is none. What it answers here is nothing at all: where it was asked is the
    # claim.
    platform = _Platform()

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform, declaring=(SOME_DECLARED_SERVICE,))) \
        .when(attempting(lambda: ask(argo_cd))) \
        .then(lambda _: _only_this_application_was_asked_of(platform, THE_DECLARED_APPLICATION))


@pytest.mark.integration
@pytest.mark.parametrize(("ask", "beside"), EVERY_ASK_OF_THE_DECLARED_DEPLOYMENT)
def test_a_service_s_deployment_is_the_one_declared_in_the_namespace_declared(
    ask: Callable[[ArgoCdClient], object], beside: dict[str, str]
) -> None:
    platform = _Platform().answering(GET, THE_DECLARED_APPLICATION, _ok(_an_application()))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform, declaring=(SOME_DECLARED_SERVICE,))) \
        .when(attempting(lambda: ask(argo_cd))) \
        .then(lambda _: _the_last_request_was(
            platform, platform.asked[-1].method, f"{THE_DECLARED_APPLICATION}/resource",
            query={**THE_DECLARED_DEPLOYMENT_SELECTORS, **beside}
        ))


@pytest.mark.integration
def test_the_read_tier_reads_a_service_by_what_it_is_declared_to_be() -> None:
    # The two tiers are told the same, or a wait watches another Deployment than the one
    # that was changed.
    platform = _Platform().answering(GET, THE_DECLARED_APPLICATION, _ok(_an_application()))

    Scenario() \
        .given(argo_cd := _argo_cd_reads_over(platform, declaring=(SOME_DECLARED_SERVICE,))) \
        .when(attempting(lambda: argo_cd.rollout_of(SOME_SERVICE))) \
        .then(lambda _: _the_last_request_was(
            platform, GET, f"{THE_DECLARED_APPLICATION}/resource",
            query=THE_DECLARED_DEPLOYMENT_SELECTORS
        ))


@pytest.mark.integration
def test_a_service_that_declares_its_application_alone_keeps_its_name_and_the_namespace() -> None:
    # Its Deployment is still called what the service is, and is still read and restarted
    # in the namespace the setting says.
    platform = _Platform().answering(GET, THE_DECLARED_APPLICATION, _ok(_an_application()))
    only_its_application = DeployedService(service=SOME_SERVICE,
                                           application=THE_SERVICE_S_APPLICATION)

    def asked() -> list[tuple[str, str]]:
        attempting(lambda: argo_cd.rollout_of(SOME_SERVICE))()
        attempting(lambda: argo_cd.restart(SOME_SERVICE))()
        _, read, restarted = platform.asked
        ran = json.loads(restarted.content)

        return [(read.url.params["resourceName"], read.url.params["namespace"]),
                (ran["resourceName"], ran["namespace"])]

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform, declaring=(only_its_application,))) \
        .when(asked) \
        .then(the_answer_was([(SOME_SERVICE, SOME_NAMESPACE),
                              (SOME_SERVICE, SOME_NAMESPACE)]))


@pytest.mark.integration
def test_restarting_a_declared_service_restarts_the_deployment_it_is_declared_to_be() -> None:
    the_actions = f"{THE_DECLARED_APPLICATION}/resource/actions/v2"
    platform = _Platform().answering(POST, the_actions, _ok())

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform, declaring=(SOME_DECLARED_SERVICE,))) \
        .when(lambda: argo_cd.restart(SOME_SERVICE)) \
        .then(lambda _: _the_last_request_was(platform, POST, the_actions, body={
            "namespace": THE_SERVICE_S_NAMESPACE,
            "resourceName": THE_SERVICE_S_DEPLOYMENT,
            "group": "apps",
            "kind": "Deployment",
            "action": "restart"
        }))


@pytest.mark.integration
def test_rolling_back_a_declared_service_names_its_application_in_the_body_too() -> None:
    the_rollback = f"{THE_DECLARED_APPLICATION}/rollback"
    platform = _Platform().answering(POST, the_rollback, _ok())

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform, declaring=(SOME_DECLARED_SERVICE,))) \
        .when(lambda: argo_cd.roll_back(SOME_SERVICE, SOME_HISTORY_ID)) \
        .then(lambda _: _the_last_request_was(
            platform, POST, the_rollback,
            body={"name": THE_SERVICE_S_APPLICATION, "id": SOME_HISTORY_ID}
        ))


@pytest.mark.integration
def test_suspending_a_declared_service_s_sync_names_its_application_in_the_body_too() -> None:
    platform = _Platform().answering(PATCH, THE_DECLARED_APPLICATION, _ok())

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform, declaring=(SOME_DECLARED_SERVICE,))) \
        .when(lambda: argo_cd.suspend_sync(SOME_SERVICE, SOME_MARK)) \
        .then(lambda _: _the_last_request_was(
            platform, PATCH, THE_DECLARED_APPLICATION,
            body={**_a_sync_patch_setting_enabled_to(enabled=False),
                  "name": THE_SERVICE_S_APPLICATION}
        ))


@pytest.mark.integration
def test_the_images_a_revision_renders_for_a_declared_service_are_its_own_deployment_s() -> None:
    # Beside another Deployment, called what the service and its application are.
    platform = _Platform().answering(GET, f"{THE_DECLARED_APPLICATION}/manifests", _ok({
        "manifests": [
            json.dumps(_a_deployment_running(SOME_SERVICE, SOME_OTHER_IMAGES)),
            json.dumps(_a_deployment_running(THE_SERVICE_S_APPLICATION, SOME_OTHER_IMAGES)),
            json.dumps(_a_deployment_running(THE_SERVICE_S_DEPLOYMENT, THE_IMAGES))
        ]
    }))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform, declaring=(SOME_DECLARED_SERVICE,))) \
        .when(lambda: argo_cd.images_at(SOME_SERVICE, SOME_REVISION)) \
        .then(the_answer_was(THE_IMAGES))


@pytest.mark.integration
def test_a_revision_rendering_no_deployment_of_a_declared_service_says_which_is_missing() -> None:
    platform = _Platform().answering(GET, f"{THE_DECLARED_APPLICATION}/manifests",
                                     _ok({"manifests": []}))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform, declaring=(SOME_DECLARED_SERVICE,))) \
        .when(attempting(lambda: argo_cd.images_at(SOME_SERVICE, SOME_REVISION))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            the_error_mentioned(f"no Deployment named [{THE_SERVICE_S_DEPLOYMENT}]")
        ))


@pytest.mark.integration
def test_the_replicas_replaced_alike_are_told_by_the_declared_deployment_s_replica_sets() -> None:
    template = _a_template(annotations={THE_RESTART_ANNOTATION: SOME_RESTART})
    older = _a_replica_set(THE_OLDER_ONE, _a_template(), replicas=THE_COUNT_BEHIND,
                           of_deployment=THE_SERVICE_S_DEPLOYMENT)
    # Another Deployment's, called what the service is: a make of its own, and counted it
    # would be told as a new revision.
    somebody_else_s = _a_replica_set(THE_NEWEST_ONE, _a_template(image=AN_EARLIER_IMAGE),
                                     replicas=1, of_deployment=SOME_SERVICE)
    the_resource = f"{THE_DECLARED_APPLICATION}/resource"
    platform = _Platform() \
        .answering(GET, the_resource, _ok(_a_managed_resource(_a_deployment_behind(template))),
                   named=THE_SERVICE_S_DEPLOYMENT) \
        .answering(GET, f"{THE_DECLARED_APPLICATION}/resource-tree",
                   _ok(_a_tree_of(*older.nodes, *somebody_else_s.nodes))) \
        .answering(GET, the_resource, _ok(_a_managed_resource(older.manifest)),
                   named=older.name) \
        .answering(GET, the_resource, _ok(_a_managed_resource(somebody_else_s.manifest)),
                   named=somebody_else_s.name)

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform, declaring=(SOME_DECLARED_SERVICE,))) \
        .when(lambda: argo_cd.compared_rollout_of(SOME_SERVICE).replicas_replaced_alike) \
        .then(the_answer_was(THE_COUNT_BEHIND))


@pytest.mark.integration
def test_what_is_said_of_a_declared_service_names_the_service() -> None:
    # The platform's own name for it is nobody's above this file: a person told of it
    # would be told of something no alert and no page calls by that name.
    platform = _Platform().answering(GET, THE_DECLARED_APPLICATION,
                                     _ok({"status": {"history": "not-a-history"}}))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform, declaring=(SOME_DECLARED_SERVICE,))) \
        .when(attempting(lambda: argo_cd.deployments_of(SOME_SERVICE))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            the_error_mentioned(f"[{SOME_SERVICE}]'s deployment history"),
            the_error_left_out(THE_SERVICE_S_APPLICATION)
        ))


# ---------------------------------------------------------------------------
# Reconciliation
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize(
    ("automated", "expected"),
    [
        ({}, True),
        ({"enabled": True}, True),
        ({"enabled": False}, False),
        (None, False)
    ],
    ids=[
        "an empty automated object",
        "automated and enabled",
        "automated but switched off",
        "no automated object"
    ]
)
def test_whether_an_application_syncs_itself_is_read_as_argo_cd_reads_it(
    automated: dict[str, Any] | None, *, expected: bool
) -> None:
    # `SyncPolicy.IsAutomatedSyncEnabled`: the object present, and `enabled`
    # absent or true. An `automated` of `{}` is automated, and reading it as false
    # would leave an action to be refused by a server this had called compliant.
    platform = _Platform().answering(
        GET, THE_APPLICATION, _ok(_an_application(syncing=automated))
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.is_syncing_itself(SOME_APPLICATION)) \
        .then(the_answer_was(expected))


@pytest.mark.integration
def test_suspending_sync_merge_patches_the_switch_alone_beside_the_mark() -> None:
    # Not the spec route, which replaces the whole spec; and not an `automated`
    # object of Argus's own, which would replace the operator's prune and
    # selfHeal. The mark rides in the same patch, on the application's own
    # metadata, so the change and what says whose it was land together.
    platform = _Platform().answering(PATCH, THE_APPLICATION, _ok())

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.suspend_sync(SOME_APPLICATION, SOME_MARK)) \
        .then(lambda _: _the_last_request_was(
            platform, PATCH, THE_APPLICATION,
            body=_a_sync_patch_setting_enabled_to(enabled=False)
        ))


@pytest.mark.integration
def test_resuming_sync_removes_the_switch_beside_the_mark() -> None:
    # A merge patch's `null` removes the key, which the platform reads as on -
    # what was found, since an application syncing itself had it absent or true.
    platform = _Platform().answering(PATCH, THE_APPLICATION, _ok())

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.resume_sync(SOME_APPLICATION, SOME_MARK)) \
        .then(lambda _: _the_last_request_was(
            platform, PATCH, THE_APPLICATION,
            body=_a_sync_patch_setting_enabled_to(enabled=None)
        ))


# ---------------------------------------------------------------------------
# Changes
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_scaling_merge_patches_the_deployments_count_beside_the_mark() -> None:
    # A merge patch on the Deployment rather than the built-in `scale` action,
    # because an action's Lua writes only what it was written to and has no room
    # for the mark - and a write that cannot say whose it was is one nobody can
    # tell from a person's. The count is a number here: it is the manifest's own
    # field, not an action's parameter.
    some_replicas = 6
    platform = _Platform().answering(POST, THE_RESOURCE, _ok())

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.scale(SOME_APPLICATION, some_replicas, SOME_MARK)) \
        .then(lambda _: _the_last_request_was(
            platform, POST, THE_RESOURCE,
            query={
                **THE_DEPLOYMENT_SELECTORS,
                "patchType": "application/merge-patch+json"
            },
            body=json.dumps({
                "metadata": THE_MARKED_METADATA,
                "spec": {"replicas": some_replicas}
            })
        ))


@pytest.mark.integration
def test_scaling_asks_nothing_of_the_resource_actions() -> None:
    # One request, and the patch is it. A scale that still ran the action
    # beside the patch would make the change twice, once unmarked.
    some_replicas = 6
    platform = _Platform() \
        .answering(POST, THE_RESOURCE, _ok()) \
        .answering(POST, THE_RESOURCE_ACTIONS, _ok())

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.scale(SOME_APPLICATION, some_replicas, SOME_MARK)) \
        .then(lambda _: _only_these_were_asked(platform, [(POST, THE_RESOURCE)]))


@pytest.mark.integration
@pytest.mark.parametrize(
    "written_at",
    [
        SOME_MARK.written_at.replace(microsecond=999999),
        SOME_MARK.written_at.astimezone(timezone(timedelta(hours=2)))
    ],
    ids=["a moment late in its second", "a moment in another zone"]
)
def test_the_moment_a_write_was_made_is_said_in_utc_to_the_second(
    written_at: datetime
) -> None:
    # One spelling whichever moment it was handed: an annotation read beside
    # the platform's own timestamps, which are UTC to the second, and compared
    # by a person against them.
    platform = _Platform().answering(POST, THE_RESOURCE, _ok())

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.set_accelerator_pin(
            SOME_APPLICATION, SOME_CARD,
            Mark(action_id=SOME_MARK.action_id, written_at=written_at)
        )) \
        .then(lambda _: _the_last_request_was(
            platform, POST, THE_RESOURCE,
            body=json.dumps({
                "metadata": THE_MARKED_METADATA,
                "spec": {"template": {"spec": {"nodeSelector": {THE_CARD_LABEL: SOME_CARD}}}}
            })
        ))


@pytest.mark.integration
def test_restarting_runs_the_built_in_restart_action_on_the_services_deployment() -> None:
    # Addressed by the service, never a configured name: a fixed name carried
    # one deployment into every request and restarted the wrong thing.
    some_service = "io-pricing"
    the_services_actions = f"/api/v1/applications/{some_service}/resource/actions/v2"
    platform = _Platform().answering(POST, the_services_actions, _ok())

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.restart(some_service)) \
        .then(lambda _: _the_last_request_was(
            platform, POST, the_services_actions,
            body={
                "namespace": SOME_NAMESPACE,
                "resourceName": some_service,
                "group": "apps",
                "kind": "Deployment",
                "action": "restart"
            }
        ))


@pytest.mark.integration
def test_rolling_back_names_the_history_entry_to_return_to() -> None:
    some_history_id = 41
    platform = _Platform().answering(POST, THE_ROLLBACK, _ok())

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.roll_back(SOME_APPLICATION, some_history_id)) \
        .then(lambda _: _the_last_request_was(
            platform, POST, THE_ROLLBACK,
            body={"name": SOME_APPLICATION, "id": some_history_id}
        ))


@pytest.mark.integration
def test_the_newest_pod_is_the_one_serving() -> None:
    # A rollout has two pods in it for a while, and the older one is precisely the
    # process a restart has to be told apart from. Only pods: the Deployment and
    # the ReplicaSet were created when somebody declared them.
    platform = _Platform().answering(GET, THE_RESOURCE_TREE, _ok(_a_tree_of(
        {"kind": "Deployment", "createdAt": "2026-10-07T11:00:00Z"},
        {"kind": "Pod", "createdAt": "2026-10-07T09:00:00Z"},
        {"kind": "Pod", "createdAt": "2026-10-07T09:05:00Z"}
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.newest_pod_started_at(SOME_APPLICATION)) \
        .then(the_answer_was(datetime(2026, 10, 7, 9, 5, tzinfo=UTC).timestamp()))


@pytest.mark.integration
def test_nothing_running_is_no_start_time_at_all() -> None:
    # The absence of a reading, not a reading of no change - which is what the
    # restart's wait turns on.
    platform = _Platform().answering(GET, THE_RESOURCE_TREE, _ok(_a_tree_of(
        {"kind": "Deployment", "createdAt": "2026-10-07T11:00:00Z"}
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.newest_pod_started_at(SOME_APPLICATION)) \
        .then(the_answer_was(None))


@pytest.mark.integration
def test_a_pod_whose_start_cannot_be_read_is_passed_over() -> None:
    # A crash on one unparseable timestamp would report an unconfirmable restart
    # as a broken one.
    platform = _Platform().answering(GET, THE_RESOURCE_TREE, _ok(_a_tree_of(
        {"kind": "Pod", "createdAt": "not a moment"},
        {"kind": "Pod"},
        {"kind": "Pod", "createdAt": "2026-10-07T09:00:00Z"}
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.newest_pod_started_at(SOME_APPLICATION)) \
        .then(the_answer_was(datetime(2026, 10, 7, 9, 0, tzinfo=UTC).timestamp()))


@pytest.mark.integration
def test_a_pod_whose_start_cannot_be_read_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Passed over, so a restart can still be confirmed by the pods that can be
    # read - but a platform reporting a time this cannot read is one that has
    # changed its format, and every pod after it will be passed over too.
    platform = _Platform().answering(GET, THE_RESOURCE_TREE, _ok(_a_tree_of(
        {"kind": "Pod", "name": "unreadable", "createdAt": "not a moment"},
        {"kind": "Pod", "name": "readable", "createdAt": "2026-10-07T09:00:00Z"}
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.newest_pod_started_at(SOME_APPLICATION)) \
        .then(
            one_record_was_logged(caplog, "deployment_platform.argocd.client", logging.WARNING,
                                  "pod start time unreadable",
                                  values={"service": SOME_APPLICATION, "pod": "unreadable"})
        )


@pytest.mark.integration
def test_the_autoscaler_is_found_in_the_resource_tree() -> None:
    # Its name is whoever wrote the chart's, so it is read rather than configured.
    platform = _Platform().answering(GET, THE_RESOURCE_TREE, _ok(_a_tree_of(
        {"kind": "Deployment", "name": SOME_APPLICATION, "namespace": "dont-care"},
        {
            "kind": "HorizontalPodAutoscaler",
            "name": SOME_AUTOSCALER.name,
            "namespace": SOME_AUTOSCALER.namespace
        }
    ))).answering(GET, THE_RESOURCE,
                  _ok(_a_managed_resource(_an_autoscaler_sizing(SOME_APPLICATION))))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.autoscaler_of(SOME_APPLICATION)) \
        .then(the_answer_was(SOME_AUTOSCALER))


# A worker the same application runs beside the service, and what sizes it.
A_WORKER = "io-shop-worker"
THE_WORKER_S_AUTOSCALER = Autoscaler(name="io-shop-worker-hpa", namespace=SOME_NAMESPACE)


@pytest.mark.integration
@pytest.mark.parametrize(("listed", "found"), [
    pytest.param([THE_WORKER_S_AUTOSCALER, SOME_AUTOSCALER], SOME_AUTOSCALER,
                 id="both, the worker's first"),
    pytest.param([SOME_AUTOSCALER, THE_WORKER_S_AUTOSCALER], SOME_AUTOSCALER,
                 id="both, the service's first"),
    pytest.param([THE_WORKER_S_AUTOSCALER], None, id="the worker's alone")
])
def test_a_service_s_autoscaler_is_the_one_that_sizes_its_own_deployment(
    listed: list[Autoscaler], found: Autoscaler | None
) -> None:
    # An application may run several Deployments. A worker's autoscaler at its ceiling
    # says nothing of the service, and a floor raised on it holds the wrong one.
    platform = _Platform() \
        .answering(GET, THE_RESOURCE_TREE,
                   _ok(_a_tree_of(*map(_an_autoscaler_listed, listed)))) \
        .answering(GET, THE_RESOURCE,
                   _ok(_a_managed_resource(_an_autoscaler_sizing(SOME_APPLICATION))),
                   named=SOME_AUTOSCALER.name) \
        .answering(GET, THE_RESOURCE, _ok(_a_managed_resource(_an_autoscaler_sizing(A_WORKER))),
                   named=THE_WORKER_S_AUTOSCALER.name)

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.autoscaler_of(SOME_APPLICATION)) \
        .then(the_answer_was(found))


@pytest.mark.integration
@pytest.mark.parametrize(("autoscaler", "manifest"), [
    pytest.param(replace(SOME_AUTOSCALER, namespace="kuki-staging"),
                 _an_autoscaler_sizing(SOME_APPLICATION),
                 id="a deployment of the same name in another namespace"),
    pytest.param(SOME_AUTOSCALER, _an_autoscaler_sizing(SOME_APPLICATION, kind="StatefulSet"),
                 id="something of the same name that is no deployment")
])
def test_an_autoscaler_of_something_with_the_deployment_s_name_is_not_its_own(
    autoscaler: Autoscaler, manifest: dict[str, Any]
) -> None:
    platform = _Platform() \
        .answering(GET, THE_RESOURCE_TREE, _ok(_a_tree_of(_an_autoscaler_listed(autoscaler)))) \
        .answering(GET, THE_RESOURCE, _ok(_a_managed_resource(manifest)))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.autoscaler_of(SOME_APPLICATION)) \
        .then(the_answer_was(None))


@pytest.mark.integration
def test_an_autoscaler_that_says_nothing_of_what_it_sizes_is_refused() -> None:
    # Passed over, a service at its ceiling would read as one nothing sizes.
    platform = _Platform() \
        .answering(GET, THE_RESOURCE_TREE,
                   _ok(_a_tree_of(_an_autoscaler_listed(SOME_AUTOSCALER)))) \
        .answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
            "spec": {"minReplicas": 2, "maxReplicas": 10}
        })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.autoscaler_of(SOME_APPLICATION))) \
        .then(all_of(an_error_was_raised(DeploymentPlatformRefused),
                     the_error_mentioned("scaleTargetRef")))


@pytest.mark.integration
def test_a_service_declared_with_a_deployment_of_its_own_is_sized_by_that_one_s_autoscaler(
) -> None:
    its_autoscaler = Autoscaler(name="checkout-hpa", namespace=THE_SERVICE_S_NAMESPACE)
    platform = _Platform() \
        .answering(GET, f"{THE_DECLARED_APPLICATION}/resource-tree",
                   _ok(_a_tree_of(_an_autoscaler_listed(its_autoscaler)))) \
        .answering(GET, f"{THE_DECLARED_APPLICATION}/resource",
                   _ok(_a_managed_resource(_an_autoscaler_sizing(THE_SERVICE_S_DEPLOYMENT))))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform, declaring=(SOME_DECLARED_SERVICE,))) \
        .when(lambda: argo_cd.autoscaler_of(SOME_SERVICE)) \
        .then(the_answer_was(its_autoscaler))


@pytest.mark.integration
def test_an_application_with_no_autoscaler_has_none() -> None:
    platform = _Platform().answering(GET, THE_RESOURCE_TREE, _ok(_a_tree_of(
        {"kind": "Deployment", "name": SOME_APPLICATION, "namespace": "dont-care"}
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.autoscaler_of(SOME_APPLICATION)) \
        .then(the_answer_was(None))


@pytest.mark.integration
def test_the_autoscalers_bounds_are_read_from_its_live_manifest() -> None:
    platform = _Platform().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
        "spec": {"minReplicas": 2, "maxReplicas": 10}
    })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.autoscaler_bounds(SOME_APPLICATION, SOME_AUTOSCALER)) \
        .then(all_of(
            the_answer_was(AutoscalerBounds(floor=2, ceiling=10)),
            lambda _: _the_last_request_was(
                platform, GET, THE_RESOURCE, query=THE_AUTOSCALER_SELECTORS
            )
        ))


@pytest.mark.integration
def test_an_autoscaler_missing_a_bound_is_refused() -> None:
    # A guessed ceiling would hold a shop at a size nobody declared.
    platform = _Platform().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
        "spec": {"minReplicas": 2}
    })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(
            lambda: argo_cd.autoscaler_bounds(SOME_APPLICATION, SOME_AUTOSCALER)
        )) \
        .then(an_error_was_raised(DeploymentPlatformRefused))


@pytest.mark.integration
def test_raising_the_floor_merge_patches_the_floor_alone_as_text_beside_the_mark() -> None:
    # The resource route's patch is a JSON-encoded *string*, and of the spec it
    # says only the floor: a body carrying the ceiling would re-assert a human's
    # declaration as though Argus had decided it.
    some_floor = 10
    platform = _Platform().answering(POST, THE_RESOURCE, _ok())

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.set_autoscaler_floor(
            SOME_APPLICATION, SOME_AUTOSCALER, some_floor, SOME_MARK
        )) \
        .then(lambda _: _the_last_request_was(
            platform, POST, THE_RESOURCE,
            query={
                **THE_AUTOSCALER_SELECTORS,
                "patchType": "application/merge-patch+json"
            },
            body=json.dumps({
                "metadata": THE_MARKED_METADATA,
                "spec": {"minReplicas": some_floor}
            })
        ))


@pytest.mark.integration
def test_a_pod_s_start_said_with_no_zone_is_read_as_utc() -> None:
    # A placement is put either side of an onset, which has a zone - and a moment
    # that has none cannot be compared with one that does.
    platform = _Platform().answering(GET, THE_RESOURCE_TREE, _ok(_a_placed_tree(
        nodes=[_a_pod_on("io-shop-a", "gpu-1", "2026-10-07T09:00:00")],
        hosts=[_a_host("gpu-1", SOME_CARD)]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.placements_of(SOME_APPLICATION)) \
        .then(the_answer_was([
            PodPlacement(
                pod="io-shop-a",
                node="gpu-1",
                accelerator=SOME_CARD,
                started_at=datetime(2026, 10, 7, 9, 0, tzinfo=UTC)
            )
        ]))


@pytest.mark.integration
def test_each_pods_node_and_card_are_read_from_the_tree() -> None:
    # The node off the pod's own info, and the card off the host of that name:
    # the tree says the two things in two places, and only together do they say
    # what a replica is running on.
    platform = _Platform().answering(GET, THE_RESOURCE_TREE, _ok(_a_placed_tree(
        nodes=[
            {"kind": "Deployment", "name": SOME_APPLICATION, "namespace": "dont-care"},
            _a_pod_on("io-shop-a", "gpu-1", "2026-10-07T09:00:00Z"),
            _a_pod_on("io-shop-b", "gpu-2", "2026-10-07T21:40:30Z")
        ],
        hosts=[_a_host("gpu-1", SOME_CARD), _a_host("gpu-2", SOME_OTHER_CARD)]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.placements_of(SOME_APPLICATION)) \
        .then(all_of(
            the_answer_was([
                PodPlacement(
                    pod="io-shop-a",
                    node="gpu-1",
                    accelerator=SOME_CARD,
                    started_at=datetime(2026, 10, 7, 9, 0, tzinfo=UTC)
                ),
                PodPlacement(
                    pod="io-shop-b",
                    node="gpu-2",
                    accelerator=SOME_OTHER_CARD,
                    started_at=datetime(2026, 10, 7, 21, 40, 30, tzinfo=UTC)
                )
            ]),
            lambda _: _the_last_request_was(platform, GET, THE_RESOURCE_TREE)
        ))


@pytest.mark.integration
def test_a_node_the_platform_reports_no_card_for_has_none() -> None:
    # A platform not configured to report the label, or a node carrying no GPU,
    # says nothing about a card - and nothing is not a guess at one.
    platform = _Platform().answering(GET, THE_RESOURCE_TREE, _ok(_a_placed_tree(
        nodes=[_a_pod_on("io-shop-a", "general-0", "2026-10-07T09:00:00Z")],
        hosts=[_a_host("general-0", None)]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: [
            placement.accelerator
            for placement in argo_cd.placements_of(SOME_APPLICATION)
        ]) \
        .then(the_answer_was([None]))


@pytest.mark.integration
def test_a_tree_listing_no_hosts_reports_no_card_for_any_pod() -> None:
    platform = _Platform().answering(GET, THE_RESOURCE_TREE, _ok(_a_tree_of(
        _a_pod_on("io-shop-a", "gpu-1", "2026-10-07T09:00:00Z")
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: [
            (placement.node, placement.accelerator)
            for placement in argo_cd.placements_of(SOME_APPLICATION)
        ]) \
        .then(the_answer_was([("gpu-1", None)]))


@pytest.mark.integration
def test_a_pod_not_yet_placed_or_with_no_readable_start_is_passed_over() -> None:
    # A pod still pending has no node, and one whose start cannot be read cannot
    # be put either side of an onset - and either, read as something, would be a
    # replica placed somewhere nobody saw.
    platform = _Platform().answering(GET, THE_RESOURCE_TREE, _ok(_a_placed_tree(
        nodes=[
            _a_pod_on("pending", None, "2026-10-07T09:00:00Z"),
            _a_pod_on("unreadable", "gpu-1", "not a moment"),
            _a_pod_on("undated", "gpu-1", None),
            _a_pod_on("placed", "gpu-1", "2026-10-07T09:00:00Z")
        ],
        hosts=[_a_host("gpu-1", SOME_CARD)]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: [
            placement.pod for placement in argo_cd.placements_of(SOME_APPLICATION)
        ]) \
        .then(the_answer_was(["placed"]))


@pytest.mark.integration
def test_a_placed_pod_whose_start_cannot_be_read_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A pending pod is ordinary and says nothing. A placed one whose start
    # cannot be read is a replica the onset comparison never sees, and the
    # answer that comes back is short by it without saying so.
    platform = _Platform().answering(GET, THE_RESOURCE_TREE, _ok(_a_placed_tree(
        nodes=[
            _a_pod_on("pending", None, "2026-10-07T09:00:00Z"),
            _a_pod_on("unreadable", "gpu-1", "not a moment"),
            _a_pod_on("placed", "gpu-1", "2026-10-07T09:00:00Z")
        ],
        hosts=[_a_host("gpu-1", SOME_CARD)]
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.placements_of(SOME_APPLICATION)) \
        .then(
            one_record_was_logged(caplog, "deployment_platform.argocd.client", logging.WARNING,
                                  "pod start time unreadable",
                                  values={"service": SOME_APPLICATION, "pod": "unreadable"})
        )


@pytest.mark.integration
def test_the_card_a_deployment_is_pinned_to_is_read_off_its_live_selector() -> None:
    platform = _Platform().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
        "spec": {"template": {"spec": {"nodeSelector": {
            "kubernetes.io/os": "linux",
            THE_CARD_LABEL: SOME_CARD
        }}}}
    })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.accelerator_pin_of(SOME_APPLICATION)) \
        .then(all_of(
            the_answer_was(SOME_CARD),
            lambda _: _the_last_request_was(
                platform, GET, THE_RESOURCE, query=THE_DEPLOYMENT_SELECTORS
            )
        ))


@pytest.mark.integration
def test_a_deployment_selecting_no_card_is_pinned_to_none() -> None:
    # Other selectors are somebody else's and say nothing about a card.
    platform = _Platform().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
        "spec": {"template": {"spec": {"nodeSelector": {"kubernetes.io/os": "linux"}}}}
    })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.accelerator_pin_of(SOME_APPLICATION)) \
        .then(the_answer_was(None))


@pytest.mark.integration
def test_a_deployment_with_no_selector_at_all_is_pinned_to_none() -> None:
    platform = _Platform().answering(GET, THE_RESOURCE, _ok(_a_managed_resource({
        "spec": {"replicas": 3}
    })))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.accelerator_pin_of(SOME_APPLICATION)) \
        .then(the_answer_was(None))


@pytest.mark.integration
def test_the_images_running_are_read_off_the_live_deployments_template() -> None:
    # Every container the pods start, init containers too, by name: a `kubectl
    # set image` can change any of them, and a put-back compares all of them
    # with what the revision renders.
    platform = _Platform().answering(GET, THE_RESOURCE, _ok(_a_managed_resource(
        _a_deployment_running(SOME_APPLICATION, THE_IMAGES)
    )))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.images_running(SOME_APPLICATION)) \
        .then(all_of(
            the_answer_was(THE_IMAGES),
            lambda _: _the_last_request_was(
                platform, GET, THE_RESOURCE, query=THE_DEPLOYMENT_SELECTORS
            )
        ))


@pytest.mark.integration
def test_the_images_a_revision_renders_are_read_off_its_manifests() -> None:
    # Argo CD's `ManifestResponse` carries each manifest the revision renders as
    # text. The application's own Deployment is the one of that kind and name;
    # a Service beside it, or another chart's Deployment, says nothing about it.
    some_revision = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
    another_deployment = "io-shop-worker"
    platform = _Platform().answering(GET, THE_MANIFESTS, _ok({"manifests": [
        json.dumps({"kind": "Service", "metadata": {"name": SOME_APPLICATION}}),
        json.dumps(_a_deployment_running(another_deployment, SOME_OTHER_IMAGES)),
        json.dumps(_a_deployment_running(SOME_APPLICATION, THE_IMAGES))
    ]}))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.images_at(SOME_APPLICATION, some_revision)) \
        .then(all_of(
            the_answer_was(THE_IMAGES),
            lambda _: _the_last_request_was(
                platform, GET, THE_MANIFESTS, query={"revision": some_revision}
            )
        ))


@pytest.mark.integration
def test_a_revision_rendering_no_deployment_of_the_application_is_refused() -> None:
    # Answered as no images at all, a put-back would compare the images running
    # with nothing and call Argus's own rollback somebody else's.
    dont_care_revision = "544cef3"
    platform = _Platform().answering(GET, THE_MANIFESTS, _ok({"manifests": [
        json.dumps({"kind": "Service", "metadata": {"name": SOME_APPLICATION}})
    ]}))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.images_at(SOME_APPLICATION, dont_care_revision))) \
        .then(an_error_was_raised(DeploymentPlatformRefused))


@pytest.mark.integration
def test_pinning_merge_patches_the_card_label_alone_as_text_beside_the_mark() -> None:
    # The template's selector and, of it, only the card. A patch carrying the
    # whole selector would replace selectors somebody else declared.
    platform = _Platform().answering(POST, THE_RESOURCE, _ok())

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.set_accelerator_pin(SOME_APPLICATION, SOME_CARD, SOME_MARK)) \
        .then(lambda _: _the_last_request_was(
            platform, POST, THE_RESOURCE,
            query={
                **THE_DEPLOYMENT_SELECTORS,
                "patchType": "application/merge-patch+json"
            },
            body=json.dumps({
                "metadata": THE_MARKED_METADATA,
                "spec": {"template": {"spec": {"nodeSelector": {THE_CARD_LABEL: SOME_CARD}}}}
            })
        ))


@pytest.mark.integration
def test_releasing_a_pin_removes_the_card_label_with_a_null_beside_the_mark() -> None:
    # RFC 7386's own way of deleting a key, which is what an undo of a pin onto a
    # deployment that had none has to send. The undo is a write of Argus's as
    # much as the pin was, and is marked as one.
    platform = _Platform().answering(POST, THE_RESOURCE, _ok())

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.set_accelerator_pin(SOME_APPLICATION, None, SOME_MARK)) \
        .then(lambda _: _the_last_request_was(
            platform, POST, THE_RESOURCE,
            body=json.dumps({
                "metadata": THE_MARKED_METADATA,
                "spec": {"template": {"spec": {"nodeSelector": {THE_CARD_LABEL: None}}}}
            })
        ))


# ---------------------------------------------------------------------------
# The platform's clock, and Argus's marks
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize(
    "date",
    [THE_IMF_FIXDATE, THE_OBSOLETE_RFC_850_DATE, THE_ASCTIME_DATE],
    ids=["IMF-fixdate", "obsolete RFC 850", "asctime"]
)
def test_the_platforms_clock_is_read_off_the_date_the_application_is_served_with(
    date: str
) -> None:
    # The platform's own moment rather than Argus's, so that a change it records
    # is put either side of a moment on the same clock. Off the application's
    # route, a read the adapter makes already. RFC 9110 (5.6.7) has a recipient
    # accept all three of its formats, and these are its own spellings of one
    # moment.
    platform = _Platform().answering(
        GET, THE_APPLICATION, _ok_dated(date, _an_application())
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.now(SOME_APPLICATION)) \
        .then(all_of(
            the_answer_was(THE_MOMENT_RFC_9110_SPELLS),
            lambda _: _only_these_were_asked(platform, [(GET, THE_APPLICATION)])
        ))


@pytest.mark.integration
@pytest.mark.parametrize(
    "date", [None, "not a moment", A_DATE_PAST_ANY_MOMENT],
    ids=["no date", "a date that is not one", "a year no moment holds"]
)
def test_an_answer_that_does_not_say_when_it_was_given_is_refused(
    date: str | None
) -> None:
    # Argus's own clock in its place would be a moment a change the platform
    # recorded could fall the wrong side of. Refused rather than unreachable,
    # because the platform answered - and a read, so nothing was changed.
    platform = _Platform().answering(
        GET, THE_APPLICATION, _ok_dated(date, _an_application())
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.now(SOME_APPLICATION))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            _it_was_known_not_applied(expected=True)
        ))


@pytest.mark.integration
@pytest.mark.parametrize(
    ("kind", "asked", "selectors"),
    [
        (MarkedObject.APPLICATION, [(GET, THE_APPLICATION)], {}),
        (MarkedObject.DEPLOYMENT, [(GET, THE_RESOURCE)], THE_DEPLOYMENT_SELECTORS),
        (
            MarkedObject.AUTOSCALER,
            # Its manifest once for what it sizes, and once for the mark.
            [(GET, THE_RESOURCE_TREE), (GET, THE_RESOURCE), (GET, THE_RESOURCE)],
            THE_AUTOSCALER_SELECTORS
        )
    ],
    ids=["the application", "the deployment", "the autoscaler"]
)
def test_the_mark_on_an_object_is_read_off_its_own_metadata(
    kind: MarkedObject, asked: list[tuple[str, str]], selectors: dict[str, str]
) -> None:
    # Where each write puts it: the application's on its own route, the
    # Deployment's and the autoscaler's on their live manifests - the autoscaler
    # addressed as the tree names it, as its pin is. What comes back is the
    # action it was made for and the moment it says it was written, read from
    # beside somebody else's annotations.
    platform = _a_platform_where(kind, _metadata_annotated({
        **SOMEBODY_ELSES_ANNOTATIONS, **THE_MARKED_METADATA["annotations"]
    }))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.mark_on(SOME_APPLICATION, kind)) \
        .then(all_of(
            the_answer_was(MarkFound(action_id=SOME_MARK.action_id,
                                     written_at=THE_MOMENT_THE_MARK_SAYS)),
            lambda _: _only_these_were_asked(platform, asked),
            lambda _: _the_last_request_was(platform, GET, asked[-1][1], query=selectors)
        ))


@pytest.mark.integration
@pytest.mark.parametrize(
    "kind",
    [MarkedObject.APPLICATION, MarkedObject.DEPLOYMENT, MarkedObject.AUTOSCALER],
    ids=["the application", "the deployment", "the autoscaler"]
)
@pytest.mark.parametrize(
    "annotations",
    [None, SOMEBODY_ELSES_ANNOTATIONS],
    ids=["no annotations", "somebody else's alone"]
)
def test_an_object_carrying_no_mark_has_none(
    kind: MarkedObject, annotations: dict[str, str] | None
) -> None:
    # An object Argus never wrote carries no mark, and may carry no annotations
    # at all - `omitempty` in Kubernetes' own `ObjectMeta`. Either is an
    # ordinary answer: nothing on it says Argus changed it.
    platform = _a_platform_where(kind, _metadata_annotated(annotations))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.mark_on(SOME_APPLICATION, kind)) \
        .then(the_answer_was(None))


@pytest.mark.integration
def test_a_sync_asked_and_not_yet_run_is_read_off_the_application_s_operation() -> None:
    # Argo CD records a sync - a rollback is one - in the application's
    # `operation` the moment it answers the request, before the controller has
    # started it, so there is no state of its run yet.
    platform = _Platform().answering(GET, THE_APPLICATION, _ok({
        **_an_application(),
        "operation": {"sync": {"revision": SOME_REVISION},
                      "initiatedBy": {"username": SOME_ACCOUNT}}
    }))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.sync_operations_of(SOME_APPLICATION)) \
        .then(the_answer_was(SyncOperations(
            requested=RequestedSync(revision=SOME_REVISION, initiated_by=SOME_ACCOUNT,
                                    made_by_argus=SOME_ACCOUNT_IS_ARGUS_S),
            last_run=None
        )))


@pytest.mark.integration
@pytest.mark.parametrize(("argus", "started_by", "whether_it_was_argus"),
                         EVERY_WAY_WHOSE_A_CHANGE_IS_TOLD)
def test_whether_argus_asked_for_a_sync_is_told_as_whether_it_started_a_deployment(
    argus: str,
    started_by: str | None,
    *, whether_it_was_argus: bool | None
) -> None:
    # The write tier reads whose a sync is off the request and off the run, as
    # the read tier reads whose a deployment is: one rule, the adapter's.
    asked_by = {} if started_by is None else {"username": started_by}
    operation = {"sync": {"revision": SOME_REVISION}, "initiatedBy": asked_by}
    platform = _Platform().answering(GET, THE_APPLICATION, _ok({
        **_an_application(),
        "operation": operation,
        "status": {"operationState": {"operation": operation, "phase": "Running",
                                      "startedAt": SOME_SYNC_START}}
    }))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform, argus=argus)) \
        .when(lambda: argo_cd.sync_operations_of(SOME_APPLICATION)) \
        .then(_whose_each_sync_is(expected=whether_it_was_argus))


@pytest.mark.integration
@pytest.mark.parametrize(
    ("phase", "read_as"),
    [("Running", SyncPhase.RUNNING), ("Succeeded", SyncPhase.SUCCEEDED),
     ("Failed", SyncPhase.FAILED), ("Error", SyncPhase.ERROR),
     ("Terminating", SyncPhase.TERMINATING)]
)
def test_the_last_sync_run_is_read_off_the_application_s_operation_state(
    phase: str, read_as: SyncPhase
) -> None:
    # The controller's own account of the last sync it ran: what it was to and
    # who asked, when it started, and where it stands - in Argo CD's words for
    # the last, read as Argus's.
    platform = _Platform().answering(GET, THE_APPLICATION, _ok({
        **_an_application(),
        "status": {"operationState": {
            "operation": {"sync": {"revision": SOME_REVISION},
                          "initiatedBy": {"username": SOME_ACCOUNT}},
            "phase": phase,
            "startedAt": SOME_SYNC_START
        }}
    }))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.sync_operations_of(SOME_APPLICATION)) \
        .then(the_answer_was(SyncOperations(
            requested=None,
            last_run=SyncRun(revision=SOME_REVISION, initiated_by=SOME_ACCOUNT,
                             started_at=THE_SYNC_START_READ, phase=read_as,
                             made_by_argus=SOME_ACCOUNT_IS_ARGUS_S)
        )))


@pytest.mark.integration
def test_a_sync_s_start_said_with_no_zone_is_read_as_utc() -> None:
    # The rollback's check compares it with the moment its plan was read, which
    # has a zone - and a moment that has none cannot be compared with one that
    # does.
    dont_care_phase, read_as = "Running", SyncPhase.RUNNING
    platform = _Platform().answering(GET, THE_APPLICATION, _ok({
        **_an_application(),
        "status": {"operationState": {
            "operation": {"sync": {"revision": SOME_REVISION},
                          "initiatedBy": {"username": SOME_ACCOUNT}},
            "phase": dont_care_phase,
            "startedAt": SOME_SYNC_START.removesuffix("Z")
        }}
    }))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.sync_operations_of(SOME_APPLICATION)) \
        .then(the_answer_was(SyncOperations(
            requested=None,
            last_run=SyncRun(revision=SOME_REVISION, initiated_by=SOME_ACCOUNT,
                             started_at=THE_SYNC_START_READ, phase=read_as,
                             made_by_argus=SOME_ACCOUNT_IS_ARGUS_S)
        )))


@pytest.mark.integration
@pytest.mark.parametrize(
    ("phase", "message", "read_as"),
    [
        pytest.param("Failed", THE_TERMINATED_RUN_S_MESSAGE, SyncPhase.TERMINATED,
                     id="terminated"),
        pytest.param("Error", THE_ERRED_TERMINATION_S_MESSAGE, SyncPhase.TERMINATED,
                     id="termination-had-errors"),
        pytest.param("Error", THE_UNREAD_HOOK_S_MESSAGE, SyncPhase.TERMINATED,
                     id="termination-could-not-read-a-hook"),
        pytest.param("Failed", A_FAILED_RUN_S_MESSAGE, SyncPhase.FAILED,
                     id="failed-of-itself"),
        pytest.param("Error", AN_ERRORED_RUN_S_MESSAGE, SyncPhase.ERROR,
                     id="errored-of-itself")
    ]
)
def test_a_run_somebody_terminated_is_read_apart_from_one_that_failed_of_itself(
    phase: str, message: str, read_as: SyncPhase
) -> None:
    # A terminated run finishes failed or errored, as one that failed of itself
    # does - its message is all that tells the two apart, and only the adapter
    # knows the words. Terminated is somebody's stop; failed is nobody's.
    platform = _Platform().answering(GET, THE_APPLICATION, _ok({
        **_an_application(),
        "status": {"operationState": {
            "operation": {"sync": {"revision": SOME_REVISION},
                          "initiatedBy": {"username": SOME_ACCOUNT}},
            "phase": phase,
            "message": message,
            "startedAt": SOME_SYNC_START
        }}
    }))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.sync_operations_of(SOME_APPLICATION)) \
        .then(the_answer_was(SyncOperations(
            requested=None,
            last_run=SyncRun(revision=SOME_REVISION, initiated_by=SOME_ACCOUNT,
                             started_at=THE_SYNC_START_READ, phase=read_as,
                             made_by_argus=SOME_ACCOUNT_IS_ARGUS_S)
        )))


@pytest.mark.integration
def test_an_application_with_no_sync_asked_or_run_says_neither() -> None:
    # The demo's stand-in keeps no state of its runs, and an application
    # nobody has synced has none either: an ordinary answer, and a caller has
    # the history alone.
    platform = _Platform().answering(GET, THE_APPLICATION, _ok(_an_application()))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.sync_operations_of(SOME_APPLICATION)) \
        .then(the_answer_was(SyncOperations(requested=None, last_run=None)))


@pytest.mark.integration
def test_a_sync_asked_by_the_platform_itself_names_nobody() -> None:
    # An automated sync carries `initiatedBy.automated` and no username.
    platform = _Platform().answering(GET, THE_APPLICATION, _ok({
        **_an_application(),
        "operation": {"sync": {"revision": SOME_REVISION},
                      "initiatedBy": {"automated": True}}
    }))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.sync_operations_of(SOME_APPLICATION)) \
        .then(the_answer_was(SyncOperations(
            requested=RequestedSync(revision=SOME_REVISION, initiated_by=None),
            last_run=None
        )))


@pytest.mark.integration
def test_a_sync_naming_a_source_of_its_own_says_what_it_applies() -> None:
    # A rollback is a sync naming the revision and the source of the entry it
    # returns to, and the platform's request and its run both carry them - read
    # as an entry's are, which is what tells a rollback's own sync from anybody
    # else's. An ordinary sync names no source, and says nothing it applies.
    operation = {"sync": {"revision": SOME_REVISION, "source": SOME_SOURCE},
                 "initiatedBy": {"username": SOME_ACCOUNT}}
    platform = _Platform().answering(GET, THE_APPLICATION, _ok({
        **_an_application(),
        "operation": operation,
        "status": {"operationState": {"operation": operation, "phase": "Running",
                                      "startedAt": SOME_SYNC_START}}
    }))
    what_it_applies = Applied(revision=SOME_REVISION,
                              source=json.dumps(SOME_SOURCE, sort_keys=True))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.sync_operations_of(SOME_APPLICATION)) \
        .then(the_answer_was(SyncOperations(
            requested=RequestedSync(revision=SOME_REVISION, initiated_by=SOME_ACCOUNT,
                                    made_by_argus=SOME_ACCOUNT_IS_ARGUS_S,
                                    applied=what_it_applies),
            last_run=SyncRun(revision=SOME_REVISION, initiated_by=SOME_ACCOUNT,
                             started_at=THE_SYNC_START_READ, phase=SyncPhase.RUNNING,
                             made_by_argus=SOME_ACCOUNT_IS_ARGUS_S,
                             applied=what_it_applies)
        )))


@pytest.mark.integration
def test_a_rollback_refused_while_another_operation_is_in_progress_may_yet_land() -> None:
    # Argo CD answers a rollback asked while a sync is still being run with a
    # 400 - and that sync may be the very rollback asked a moment before, whose
    # answer was lost. Refused, but nothing says the change will not land.
    platform = _Platform().answering(POST, THE_ROLLBACK, httpx2.Response(
        400, json={"error": ANOTHER_OPERATION_IN_PROGRESS,
                   "message": ANOTHER_OPERATION_IN_PROGRESS, "code": FAILED_PRECONDITION}
    ))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.roll_back(SOME_APPLICATION, SOME_HISTORY_ID))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            _it_was_known_not_applied(expected=False)
        ))


@pytest.mark.integration
def test_a_refusal_is_said_with_no_more_than_the_beginning_of_its_body() -> None:
    # What a proxy in front of Argo CD answers with is a page. Whole, it goes into the
    # incident's record, the log and what the model reads.
    the_beginning = "k" * 200
    a_page = the_beginning + "u" * 5_800
    platform = _Platform().answering(GET, THE_APPLICATION, httpx2.Response(502, text=a_page))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.sync_operations_of(SOME_APPLICATION))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformUnavailable),
            the_error_mentioned(f"[502]: {the_beginning}"),
            the_logged_error_left_out(f"{the_beginning}u")
        ))


@pytest.mark.integration
def test_a_mark_on_the_pod_template_is_not_the_deployments() -> None:
    # Argus marks the Deployment's own metadata and never its pod template's,
    # which would roll every pod. A mark found in the template is not one Argus
    # wrote there, and says nothing about whose the Deployment's change was.
    deployment = _a_deployment_running(SOME_APPLICATION, THE_IMAGES)
    deployment["spec"]["template"]["metadata"] = THE_MARKED_METADATA
    platform = _Platform().answering(
        GET, THE_RESOURCE, _ok(_a_managed_resource(deployment))
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.mark_on(SOME_APPLICATION, MarkedObject.DEPLOYMENT)) \
        .then(the_answer_was(None))


@pytest.mark.integration
def test_an_application_with_no_autoscaler_has_no_mark_on_one() -> None:
    # Not every application has an autoscaler, and one that has none has no
    # mark on one - an ordinary answer, read off the tree alone, with no
    # manifest asked for an object nobody could name.
    platform = _a_platform_with_no_autoscaler()

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.mark_on(SOME_APPLICATION, MarkedObject.AUTOSCALER)) \
        .then(all_of(
            the_answer_was(None),
            lambda _: _only_these_were_asked(platform, [(GET, THE_RESOURCE_TREE)])
        ))


# ---------------------------------------------------------------------------
# Failures
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize(
    "failure",
    [httpx2.ConnectError("connection refused"), httpx2.ReadTimeout("timed out")],
    ids=["refused", "timed out"]
)
def test_a_platform_that_never_answered_is_unreachable(failure: Exception) -> None:
    def never_answering(request: httpx2.Request) -> httpx2.Response:
        raise failure

    Scenario() \
        .given(argo_cd := _argo_cd_over(never_answering)) \
        .when(attempting(lambda: argo_cd.suspend_sync(SOME_APPLICATION, SOME_MARK))) \
        .then(an_error_was_raised(DeploymentPlatformUnavailable))


@pytest.mark.integration
def test_a_platform_whose_host_cannot_be_spelled_is_unreachable() -> None:
    # A deployment's typo: a host with an empty label. The client takes the URL, and
    # fails to encode the host only as it dials - so nothing stands in for the
    # platform here, and nothing is reached.
    Scenario() \
        .given(argo_cd := _argo_cd_reads_over(None, base_url="http://argocd..invalid")) \
        .when(attempting(lambda: argo_cd.deployments_of(SOME_APPLICATION))) \
        .then(an_error_was_raised(DeploymentPlatformUnavailable))


@pytest.mark.integration
@pytest.mark.parametrize("asking", [
    pytest.param(lambda argo_cd: argo_cd.is_syncing_itself(SOME_APPLICATION), id="a-read"),
    pytest.param(lambda argo_cd: argo_cd.suspend_sync(SOME_APPLICATION, SOME_MARK), id="a-write")
])
def test_a_platform_whose_answer_cannot_be_decoded_is_unreachable(
    asking: Callable[[ArgoCdClient], object]
) -> None:
    # A proxy's doing: a body that is not what its `Content-Encoding` says. The HTTP
    # library fails on it by an error of its own, which no caller of the port expects.
    Scenario() \
        .given(argo_cd := _argo_cd_over(_answering_what_cannot_be_decoded)) \
        .when(attempting(lambda: asking(argo_cd))) \
        .then(an_error_was_raised(DeploymentPlatformUnavailable))


@pytest.mark.integration
def test_a_change_whose_answer_cannot_be_decoded_may_have_been_applied() -> None:
    # The platform took the request and answered it; what it answered is what is lost.
    Scenario() \
        .given(argo_cd := _argo_cd_over(_answering_what_cannot_be_decoded)) \
        .when(attempting(lambda: argo_cd.suspend_sync(SOME_APPLICATION, SOME_MARK))) \
        .then(_it_was_known_not_applied(expected=False))


def _answering_what_cannot_be_decoded(request: httpx2.Request) -> httpx2.Response:
    """A body that says it is compressed and is not. Handed over as a stream, as the
    network hands one over: whole, it would fail here rather than where it is read."""
    return httpx2.Response(200, headers={"Content-Encoding": "gzip"},
                           content=iter([b"not compressed"]))


@pytest.mark.integration
@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_a_platform_reporting_its_own_fault_is_unreachable(status: int) -> None:
    # Which of these arrives is a fact about how the platform is fronted; what
    # they share is the server saying the failure is its own.
    platform = _Platform().answering(PATCH, THE_APPLICATION, httpx2.Response(status))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.suspend_sync(SOME_APPLICATION, SOME_MARK))) \
        .then(an_error_was_raised(DeploymentPlatformUnavailable))


@pytest.mark.integration
@pytest.mark.parametrize("status", [400, 401, 403, 404, 409])
def test_a_platform_rejecting_the_request_refused_it(status: int) -> None:
    # The platform read what was asked and said no, which is the platform
    # working. Read as unreachable it would pass over every action through it.
    platform = _Platform().answering(PATCH, THE_APPLICATION, httpx2.Response(status))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.suspend_sync(SOME_APPLICATION, SOME_MARK))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            _it_was_not(DeploymentPlatformUnavailable)
        ))


@pytest.mark.integration
@pytest.mark.parametrize("body", [
    pytest.param("<html>login</html>", id="a-page"),
    # Lists inside lists, past what the parser follows, which it says by no `ValueError`.
    pytest.param("[" * 100_000, id="nested-too-deep-to-parse")
])
def test_an_answer_that_is_not_json_is_refused_not_unreachable(body: str) -> None:
    # A bug of Argus's own reading an answer it did not expect is the failure
    # worth guarding: read as unreachability it would pass over five actions
    # because a parse went wrong here.
    platform = _Platform().answering(GET, THE_APPLICATION, httpx2.Response(200, text=body))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(on_a_small_stack(lambda: argo_cd.is_syncing_itself(SOME_APPLICATION)))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            _it_was_not(DeploymentPlatformUnavailable)
        ))


@pytest.mark.integration
def test_an_answer_that_is_not_utf_8_is_refused_without_what_it_held() -> None:
    # An answer may carry a secret, and the refusal is logged. By its `repr`, a
    # failed decoding holds every byte it was given.
    some_held_secret = "kuki-secret"
    platform = _Platform().answering(
        GET, THE_APPLICATION,
        httpx2.Response(200, content=f'{{"held": "{some_held_secret}'.encode() + b'\xff"}')
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.is_syncing_itself(SOME_APPLICATION))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            the_error_mentioned("does not say what was asked: UnicodeDecodeError:"),
            the_error_left_out(some_held_secret)
        ))


@pytest.mark.integration
@pytest.mark.parametrize(
    "failure",
    [
        httpx2.ConnectError("connection refused"),
        httpx2.ConnectTimeout("timed out connecting"),
        httpx2.PoolTimeout("no connection free")
    ],
    ids=["refused", "connect timed out", "pool timed out"]
)
def test_a_change_that_never_left_the_process_is_known_not_applied(
    failure: Exception
) -> None:
    # No connection was had, so nothing was sent and nothing was done - and a
    # caller that knows so can say the estate is as it was.
    def never_connecting(request: httpx2.Request) -> httpx2.Response:
        raise failure

    Scenario() \
        .given(argo_cd := _argo_cd_over(never_connecting)) \
        .when(attempting(lambda: argo_cd.suspend_sync(SOME_APPLICATION, SOME_MARK))) \
        .then(_it_was_known_not_applied(expected=True))


@pytest.mark.integration
@pytest.mark.parametrize(
    "failure",
    [
        httpx2.ReadTimeout("timed out"),
        httpx2.WriteTimeout("timed out sending"),
        httpx2.RemoteProtocolError("server disconnected")
    ],
    ids=["read timed out", "write timed out", "disconnected"]
)
def test_a_change_whose_answer_was_lost_may_have_been_applied(failure: Exception) -> None:
    # The request went out and no answer came back to say what became of it.
    # The platform may be doing it this second, and a caller told otherwise
    # would record an estate that has moved as one nothing touched.
    def losing_the_answer(request: httpx2.Request) -> httpx2.Response:
        raise failure

    Scenario() \
        .given(argo_cd := _argo_cd_over(losing_the_answer)) \
        .when(attempting(lambda: argo_cd.suspend_sync(SOME_APPLICATION, SOME_MARK))) \
        .then(_it_was_known_not_applied(expected=False))


@pytest.mark.integration
@pytest.mark.parametrize("status", [400, 404, 409, 503])
def test_a_change_the_platform_answered_it_did_not_handle_is_known_not_applied(
    status: int
) -> None:
    # A 4xx is a request read and rejected. A 503 is the server saying it could
    # not handle the request at all (RFC 9110, 15.6.4) - which is also what the
    # demo's platform answers every change with when it is staged as down.
    platform = _Platform().answering(PATCH, THE_APPLICATION, httpx2.Response(status))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.suspend_sync(SOME_APPLICATION, SOME_MARK))) \
        .then(_it_was_known_not_applied(expected=True))


@pytest.mark.integration
@pytest.mark.parametrize("status", [500, 502, 504])
def test_a_change_the_platform_failed_part_way_may_have_been_applied(status: int) -> None:
    # A server that faulted while handling the request, or a gateway that lost
    # the answer from behind it: neither says the change was not made.
    platform = _Platform().answering(PATCH, THE_APPLICATION, httpx2.Response(status))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.suspend_sync(SOME_APPLICATION, SOME_MARK))) \
        .then(_it_was_known_not_applied(expected=False))


@pytest.mark.integration
@pytest.mark.parametrize(
    "answer",
    [httpx2.ReadTimeout("timed out"), httpx2.Response(500)],
    ids=["timed out", "faulted"]
)
def test_a_read_that_failed_applied_nothing(answer: Exception | httpx2.Response) -> None:
    # A read changes nothing however its answer went missing, so a failure to
    # read is always one the estate is untouched by.
    def answering(request: httpx2.Request) -> httpx2.Response:
        if isinstance(answer, Exception):
            raise answer

        return answer

    Scenario() \
        .given(argo_cd := _argo_cd_over(answering)) \
        .when(attempting(lambda: argo_cd.is_syncing_itself(SOME_APPLICATION))) \
        .then(_it_was_known_not_applied(expected=True))


@pytest.mark.integration
def test_a_read_whose_answer_could_not_be_read_applied_nothing() -> None:
    # Refused rather than unreachable, and still a read: what went wrong is
    # Argus's reading of the answer, and nothing was asked to change.
    platform = _Platform().answering(
        GET, THE_APPLICATION, httpx2.Response(200, text="<html>login</html>")
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.is_syncing_itself(SOME_APPLICATION))) \
        .then(_it_was_known_not_applied(expected=True))


@pytest.mark.integration
@pytest.mark.parametrize(("asked", "route", "said"), [
    pytest.param(lambda argo_cd: argo_cd.deployments_of(SOME_APPLICATION), THE_APPLICATION,
                 f"{THE_APPLICATION}]", id="with-no-query"),
    pytest.param(lambda argo_cd: argo_cd.compared_rollout_of(SOME_APPLICATION), THE_RESOURCE,
                 f"{THE_RESOURCE}?", id="with-the-resource-it-asked-for")
])
def test_an_answer_that_could_not_be_read_is_said_without_the_address_s_password(
    asked: Callable[[ArgoCdReads], object], route: str, said: str
) -> None:
    some_password = "kuki-password"
    platform = _a_platform_answering_every_read().answering(
        GET, route, httpx2.Response(200, text="<html>login</html>")
    )

    Scenario() \
        .given(argo_cd := _argo_cd_reads_over(
            platform, read_token="", base_url=f"http://bobi:{some_password}@argocd.invalid"
        )) \
        .when(attempting(lambda: asked(argo_cd))) \
        .then(all_of(
            the_error_mentioned(f"[http://argocd.invalid{said}"),
            the_logged_error_left_out(some_password)
        ))


@pytest.mark.integration
def test_a_refusal_is_said_without_the_address_s_password() -> None:
    some_password = "kuki-password"
    platform = _a_platform_answering_every_read().answering(
        GET, THE_APPLICATION, httpx2.Response(401)
    )

    Scenario() \
        .given(argo_cd := _argo_cd_reads_over(
            platform, read_token="", base_url=f"http://bobi:{some_password}@argocd.invalid"
        )) \
        .when(attempting(lambda: argo_cd.deployments_of(SOME_APPLICATION))) \
        .then(all_of(
            the_error_mentioned("401"),
            the_logged_error_left_out(some_password)
        ))


def _a_platform_whose_deployment_starts(container: dict[str, Any]) -> _Platform:
    """The live Deployment and the one a revision renders, each starting
    `container` alone."""
    deployment = {
        "kind": "Deployment",
        "metadata": {"name": SOME_APPLICATION},
        "spec": {"template": {"spec": {"containers": [container]}}}
    }

    return _Platform() \
        .answering(GET, THE_RESOURCE, _ok(_a_managed_resource(deployment))) \
        .answering(GET, THE_MANIFESTS, _ok({"manifests": [json.dumps(deployment)]}))


def _a_platform_deployed(entry: dict[str, Any]) -> _Platform:
    return _Platform().answering(GET, THE_APPLICATION, _ok(_an_application(history=[entry])))


def _a_platform_made_of(*nodes: dict[str, Any]) -> _Platform:
    return _Platform().answering(GET, THE_RESOURCE_TREE, _ok(_a_tree_of(*nodes)))


SOME_ENTRY = {"id": SOME_HISTORY_ID, "revision": SOME_REVISION,
              "deployedAt": SOME_MOMENT_AN_ENTRY_LANDED}
SOME_CONTAINER = {"name": SOME_APPLICATION, "image": THE_IMAGES[SOME_APPLICATION]}
DONT_CARE_REVISION = SOME_REVISION
AN_AUTOSCALER_NODE = {"kind": "HorizontalPodAutoscaler", "name": SOME_AUTOSCALER.name,
                      "namespace": SOME_AUTOSCALER.namespace}

# Each answer with a null where a name, a revision or a moment belongs, the read
# that asks for it, and the place it is in by the vendor's own names.
EVERY_NULL_WHERE_A_WORD_BELONGS = [
    pytest.param(_a_platform_deployed({**SOME_ENTRY, "revision": None}),
                 lambda argo_cd: argo_cd.history_of(SOME_APPLICATION),
                 "status.history.0.revision", id="an entry's revision, as a rollback reads it"),
    pytest.param(_a_platform_deployed({**SOME_ENTRY, "revision": None}),
                 lambda argo_cd: argo_cd.deployments_of(SOME_APPLICATION),
                 "status.history.0.revision", id="an entry's revision, as a reader is told it"),
    pytest.param(_a_platform_deployed({**SOME_ENTRY, "deployedAt": None}),
                 lambda argo_cd: argo_cd.history_of(SOME_APPLICATION),
                 "status.history.0.deployedAt", id="when an entry landed"),
    pytest.param(_a_platform_whose_deployment_starts({**SOME_CONTAINER, "image": None}),
                 lambda argo_cd: argo_cd.images_running(SOME_APPLICATION),
                 "spec.template.spec.containers.0.image", id="an image running"),
    pytest.param(_a_platform_whose_deployment_starts({**SOME_CONTAINER, "name": None}),
                 lambda argo_cd: argo_cd.images_running(SOME_APPLICATION),
                 "spec.template.spec.containers.0.name", id="a container running"),
    pytest.param(_a_platform_whose_deployment_starts({**SOME_CONTAINER, "image": None}),
                 lambda argo_cd: argo_cd.images_at(SOME_APPLICATION, DONT_CARE_REVISION),
                 "spec.template.spec.containers.0.image", id="an image a revision renders"),
    pytest.param(_a_platform_made_of({**AN_AUTOSCALER_NODE, "name": None}),
                 lambda argo_cd: argo_cd.autoscaler_of(SOME_APPLICATION),
                 "name", id="the autoscaler's name"),
    pytest.param(_a_platform_made_of({**AN_AUTOSCALER_NODE, "namespace": None}),
                 lambda argo_cd: argo_cd.autoscaler_of(SOME_APPLICATION),
                 "namespace", id="the autoscaler's namespace"),
    pytest.param(_a_platform_made_of({**_a_pod_on("dont-care", SOME_NODE,
                                                  SOME_MOMENT_AN_ENTRY_LANDED), "name": None}),
                 lambda argo_cd: argo_cd.placements_of(SOME_APPLICATION),
                 "name", id="a placed pod's name")
]


@pytest.mark.integration
@pytest.mark.parametrize(("platform", "read", "place"), EVERY_NULL_WHERE_A_WORD_BELONGS)
def test_a_null_where_a_word_belongs_is_refused_by_its_place_and_never_read_as_one(
    platform: _Platform, read: Callable[[ArgoCdClient], object], place: str
) -> None:
    # Read as text, a null is the word "None": a revision a rollback would weigh,
    # an image no container starts, a namespace a write would be sent to.
    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: read(argo_cd))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            the_error_mentioned(f"at {place}"),
            _it_was_known_not_applied(expected=True)
        ))


# An answer that is not what Argo CD documents, and each read that asks for it.
AN_APPLICATION_OF_NO_SHAPE = {"spec": None, "status": {"history": None}}
A_TREE_OF_NO_SHAPE = {"nodes": None}
EVERY_ANSWER_OF_NO_SHAPE = [
    pytest.param(THE_APPLICATION, AN_APPLICATION_OF_NO_SHAPE,
                 lambda argo_cd: argo_cd.is_syncing_itself(SOME_APPLICATION),
                 id="whether it syncs itself"),
    pytest.param(THE_APPLICATION, AN_APPLICATION_OF_NO_SHAPE,
                 lambda argo_cd: argo_cd.deployments_of(SOME_APPLICATION), id="its deployments"),
    pytest.param(THE_APPLICATION, AN_APPLICATION_OF_NO_SHAPE,
                 lambda argo_cd: argo_cd.history_of(SOME_APPLICATION), id="its history"),
    pytest.param(THE_RESOURCE_TREE, A_TREE_OF_NO_SHAPE,
                 lambda argo_cd: argo_cd.newest_pod_started_at(SOME_APPLICATION),
                 id="its newest pod"),
    pytest.param(THE_RESOURCE_TREE, A_TREE_OF_NO_SHAPE,
                 lambda argo_cd: argo_cd.autoscaler_of(SOME_APPLICATION), id="its autoscaler")
]


@pytest.mark.integration
@pytest.mark.parametrize(("route", "answer", "read"), EVERY_ANSWER_OF_NO_SHAPE)
def test_an_answer_of_no_shape_the_platform_documents_is_the_platform_s_failure(
    route: str, answer: dict[str, Any], read: Callable[[ArgoCdClient], object]
) -> None:
    # Whoever asks catches the port's failure alone, so any other error would
    # leave through every handler written for a platform that cannot be read.
    platform = _Platform().answering(GET, route, _ok(answer))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: read(argo_cd))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            _it_was_known_not_applied(expected=True)
        ))


@pytest.mark.integration
@pytest.mark.parametrize(("manifest", "place"), [
    pytest.param({"spec": {"replicas": -1}}, "spec.replicas", id="wanted"),
    pytest.param({"spec": {"replicas": 3}, "status": {"replicas": -1, "updatedReplicas": 3}},
                 "replicas", id="serving"),
    pytest.param({"spec": {"replicas": 3}, "status": {"replicas": 3, "updatedReplicas": -1}},
                 "updatedReplicas", id="updated")
])
def test_a_negative_count_is_refused_rather_than_compared(
    manifest: dict[str, Any], place: str
) -> None:
    # Whether a rollout converged is one count held against another, and a
    # count of less than nothing would answer it all the same.
    platform = _a_platform_syncing_nothing() \
        .answering(GET, THE_RESOURCE, _ok(_a_managed_resource(manifest)))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.rollout_of(SOME_APPLICATION))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            the_error_mentioned(f"at {place}")
        ))


@pytest.mark.integration
def test_what_a_refused_answer_held_is_not_quoted_in_its_traceback() -> None:
    # A caller logs the refusal with its traceback, and a live manifest may carry
    # a secret somebody wrote into it.
    some_secret = "kuki-db-password"
    platform = _a_platform_whose_deployment_starts(
        {**SOME_CONTAINER, "image": {"password": some_secret}}
    )

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(attempting(lambda: argo_cd.images_running(SOME_APPLICATION))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            _its_traceback_does_not_say(some_secret)
        ))


@pytest.mark.integration
def test_another_object_the_revision_renders_may_be_named_by_a_number() -> None:
    # Nothing has held a rendered manifest to Kubernetes' types yet, and what a
    # chart calls another object says nothing about the application's Deployment.
    platform = _Platform().answering(GET, THE_MANIFESTS, _ok({"manifests": [
        json.dumps({"kind": "Service", "metadata": {"name": 123}}),
        json.dumps(_a_deployment_running(SOME_APPLICATION, THE_IMAGES))
    ]}))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.images_at(SOME_APPLICATION, DONT_CARE_REVISION)) \
        .then(the_answer_was(THE_IMAGES))


@pytest.mark.integration
def test_a_connection_lost_without_a_word_is_said_by_what_it_was() -> None:
    # A transport's own error may say nothing at all, and "got no answer:" with
    # nothing after it tells a reader less than its name does.
    def losing_the_answer(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("")

    Scenario() \
        .given(argo_cd := _argo_cd_over(losing_the_answer)) \
        .when(attempting(lambda: argo_cd.is_syncing_itself(SOME_APPLICATION))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformUnavailable),
            the_error_mentioned("got no answer: ReadTimeout")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(
    "failure", [DeploymentPlatformUnavailable, DeploymentPlatformRefused],
    ids=["unavailable", "refused"]
)
def test_either_failure_is_a_deployment_platform_error(
    failure: type[DeploymentPlatformError]
) -> None:
    # A reader that only needs to know the platform did not answer what was
    # asked - the read tier - catches one name rather than two.
    Scenario() \
        .given(failure) \
        .when(lambda: issubclass(failure, DeploymentPlatformError)) \
        .then(the_answer_was(expected=True))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _a_history_entry(history_id: int, deployed_at: str) -> dict[str, Any]:
    return {"id": history_id, "revision": f"rev-{history_id}", "deployedAt": deployed_at}


def _a_sync_patch_setting_enabled_to(*, enabled: bool | None) -> dict[str, Any]:
    """`ApplicationPatchRequest`: the patch travels as a JSON-encoded string, and
    carries the mark on the application's own metadata beside the switch."""
    return {
        "name": SOME_APPLICATION,
        "patch": json.dumps({
            "metadata": THE_MARKED_METADATA,
            "spec": {"syncPolicy": {"automated": {"enabled": enabled}}}
        }),
        "patchType": "merge"
    }


def _the_last_request_named_the_application(platform: _Platform, as_encoded: str) -> bool:
    """The address as it left the process: read decoded, a `/` in a name is no
    different from one between two parts of the route."""
    asked = platform.asked[-1].url.raw_path.decode()
    expected = f"/api/v1/applications/{as_encoded}"

    if asked != expected:
        raise AssertionError(f"Expected the platform asked for [{expected}], got [{asked}].")

    return True


def _the_last_request_was(platform: _Platform,
                          method: str,
                          path: str,
                          query: dict[str, str] | None = None,
                          body: Any = None) -> bool:
    """The request as it left the process: every part the case names, compared.

    `query` and `body` are compared only where given, so a case about the route
    does not also fix the body and the reverse. A patch carried as text is
    compared as what it says (`_alike`), so the order its keys are written in -
    which no server reads - is not pinned.
    """
    if not platform.asked:
        raise AssertionError(
            f"Expected a {method} to [{path}], and the platform was asked nothing."
        )

    request = platform.asked[-1]
    wrong = []

    if (request.method, request.url.path) != (method, path):
        wrong.append(f"went {request.method} to [{request.url.path}]")

    if query is not None and dict(request.url.params) != query:
        wrong.append(f"carried the query {dict(request.url.params)}")

    if body is not None and not _alike(json.loads(request.content), body):
        wrong.append(f"carried the body {request.content.decode()}")

    if wrong:
        raise AssertionError(
            f"Expected a {method} to [{path}]"
            f"{f' with the query {query}' if query is not None else ''}"
            f"{f' and the body {body!r}' if body is not None else ''}, "
            f"and the request {'; '.join(wrong)}."
        )

    return True


def _alike(sent: Any, expected: Any) -> bool:
    """Whether `sent` is `expected`, text that encodes JSON compared as what it
    encodes - and only ever against text: a patch sent as an object where the
    route takes a string is still a different body."""
    if isinstance(sent, str) and isinstance(expected, str):
        try:
            return bool(json.loads(sent) == json.loads(expected))
        except ValueError:
            return sent == expected

    if isinstance(sent, dict) and isinstance(expected, dict):
        return sent.keys() == expected.keys() and all(
            _alike(sent[key], expected[key]) for key in expected
        )

    return bool(sent == expected)


def _only_this_application_was_asked_of(platform: _Platform, route: str) -> bool:
    """Whether every request, and one at least, went to `route` or to a route under it."""
    asked = [request.url.path for request in platform.asked]
    elsewhere = [path for path in asked if path != route and not path.startswith(f"{route}/")]

    if not asked or elsewhere:
        raise AssertionError(f"Expected the platform asked of [{route}] alone, got {asked}.")

    return True


def _only_these_were_asked(platform: _Platform, expected: list[tuple[str, str]]) -> bool:
    asked = [(request.method, request.url.path) for request in platform.asked]

    if asked != expected:
        raise AssertionError(f"Expected the platform asked only {expected}, got {asked}.")

    return True


def _the_last_request_carried(platform: _Platform, header: str, value: str) -> bool:
    carried = platform.asked[-1].headers.get(header)

    if carried != value:
        raise AssertionError(
            f"Expected the request to carry [{header}: {value}], and it carried "
            f"[{carried}]."
        )

    return True


def _asked_alike(platform: _Platform, other: _Platform) -> bool:
    """Whether both platforms were asked the same requests - method, path and
    query, in order - whatever credential each carried."""
    def asked(of: _Platform) -> list[tuple[str, str, str]]:
        return [(request.method, request.url.path, str(request.url.query))
                for request in of.asked]

    if asked(platform) != asked(other):
        raise AssertionError(
            f"Expected the same requests, and one was asked {asked(platform)} where "
            f"the other was asked {asked(other)}."
        )

    return True


def _the_last_request_carried_no(platform: _Platform, header: str) -> bool:
    if header in platform.asked[-1].headers:
        raise AssertionError(
            f"Expected no [{header}] header, and the request carried "
            f"[{platform.asked[-1].headers[header]}]."
        )

    return True


def _it_was_known_not_applied(*, expected: bool) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if not isinstance(error, DeploymentPlatformError):
            raise AssertionError(
                f"Expected the platform's failure, and what was raised was {error!r}."
            )

        if error.known_not_applied is not expected:
            raise AssertionError(
                f"Expected the failure to say the request was "
                f"{'known not to have been' if expected else 'perhaps'} applied, "
                f"and it said known_not_applied={error.known_not_applied}: [{error}]."
            )

        return True

    return assertion


def _its_traceback_does_not_say(unwanted: str) -> Assertion[BaseException | None]:
    def assertion(error: BaseException | None) -> bool:
        written = "" if error is None else "".join(traceback.format_exception(error))

        if unwanted in written:
            raise AssertionError(
                f"Expected the error's traceback not to say [{unwanted}], got [{written}]."
            )

        return True

    return assertion


def _whose_each_sync_is(*, expected: bool | None) -> Assertion[SyncOperations]:
    """The sync asked and the last one run, both said `expected` of."""
    def assertion(operations: SyncOperations) -> bool:
        said = (None if operations.requested is None else operations.requested.made_by_argus,
                None if operations.last_run is None else operations.last_run.made_by_argus)

        if said != (expected, expected):
            raise AssertionError(
                f"Expected the sync asked and the sync run both said made_by_argus="
                f"{expected}, and they were said {said[0]} and {said[1]}."
            )

        return True

    return assertion


def _it_was_not(failure: type[Exception]) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if isinstance(error, failure):
            raise AssertionError(
                f"Expected anything but [{failure.__name__}], and that is what was "
                f"raised: [{error}]."
            )

        return True

    return assertion


# A count a write asks for, which no case here reads.
DONT_CARE_COUNT = 6

# Each write that makes a change Argus records a way back for, with the route it
# is sent to - asked of the client, for the cases about when the platform says
# it was made.
EVERY_WRITE_ARGUS_PUTS_BACK = [
    pytest.param(POST, THE_ROLLBACK,
                 lambda argo_cd: argo_cd.roll_back(SOME_APPLICATION, SOME_HISTORY_ID),
                 id="rollback"),
    pytest.param(POST, THE_RESOURCE,
                 lambda argo_cd: argo_cd.scale(SOME_APPLICATION, DONT_CARE_COUNT, SOME_MARK),
                 id="scale-out"),
    pytest.param(POST, THE_RESOURCE,
                 lambda argo_cd: argo_cd.set_autoscaler_floor(SOME_APPLICATION, SOME_AUTOSCALER,
                                                              DONT_CARE_COUNT, SOME_MARK),
                 id="autoscaler-floor"),
    pytest.param(POST, THE_RESOURCE,
                 lambda argo_cd: argo_cd.set_accelerator_pin(SOME_APPLICATION, SOME_CARD,
                                                             SOME_MARK),
                 id="card-pin")
]


@pytest.mark.integration
@pytest.mark.parametrize(("method", "route", "write"), EVERY_WRITE_ARGUS_PUTS_BACK)
def test_a_write_answers_with_the_moment_the_platform_dated_its_answer(
        method: str, route: str, write: Callable[[ArgoCdClient], datetime | None]) -> None:
    # What the change's way back is dated by, on the platform's own clock - the
    # clock a later look at its record compares with - and read off the answer
    # to the write itself, which needs no read of its own.
    platform = _Platform().answering(method, route, _ok_dated(THE_IMF_FIXDATE))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: write(argo_cd)) \
        .then(the_answer_was(THE_MOMENT_RFC_9110_SPELLS))


@pytest.mark.integration
@pytest.mark.parametrize(("method", "route", "write"), EVERY_WRITE_ARGUS_PUTS_BACK)
@pytest.mark.parametrize(
    "date", [None, "not a moment", A_DATE_PAST_ANY_MOMENT],
    ids=["no date", "a date that is not one", "a year no moment holds"]
)
def test_a_write_whose_answer_does_not_say_when_answers_with_no_moment(
        method: str, route: str, write: Callable[[ArgoCdClient], datetime | None],
        date: str | None) -> None:
    # The change was made, so refusing here would report a change that landed
    # as one that did not. Nor is Argus's clock a stand-in for the platform's:
    # absent says nobody knows when, which is what a reader asks of it.
    platform = _Platform().answering(method, route, _ok_dated(date))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: write(argo_cd)) \
        .then(the_answer_was(None))


@pytest.mark.integration
@pytest.mark.parametrize("date", [None, "not a moment"],
                         ids=["no date", "a date that is not one"])
def test_a_write_whose_answer_does_not_say_when_is_logged_as_a_warning(
        date: str | None, caplog: pytest.LogCaptureFixture) -> None:
    # Whoever later reads that this change could not be put back needs to know why, and
    # the header nobody could read is the one thing that says.
    platform = _Platform().answering(POST, THE_RESOURCE, _ok_dated(date))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.scale(SOME_APPLICATION, DONT_CARE_COUNT, SOME_MARK)) \
        .then(one_record_was_logged(caplog, "deployment_platform.argocd.client",
                                    logging.WARNING, "write answered undated",
                                    values={"service": SOME_APPLICATION, "date": date}))


@pytest.mark.integration
@pytest.mark.parametrize(
    "kind",
    [MarkedObject.APPLICATION, MarkedObject.DEPLOYMENT, MarkedObject.AUTOSCALER],
    ids=["the application", "the deployment", "the autoscaler"]
)
@pytest.mark.parametrize(
    "the_moment_as_found",
    [
        pytest.param({}, id="absent"),
        pytest.param({THE_WRITTEN_AT_ANNOTATION: AN_UNREADABLE_MOMENT}, id="unreadable")
    ]
)
def test_a_mark_whose_moment_cannot_be_read_still_names_its_claim(
    kind: MarkedObject, the_moment_as_found: dict[str, str]
) -> None:
    # A walk resumed after its worker died dates a change it finds made by the
    # moment the claim's mark says it was written - the only record of when. So
    # a mark is read back whole, and whose the change is does not wait on when:
    # the claim is read, and a moment absent or not a time is said to be
    # unknown rather than made up.
    platform = _a_platform_where(kind, _metadata_annotated({
        THE_ACTION_ANNOTATION: SOME_MARK.action_id, **the_moment_as_found
    }))

    Scenario() \
        .given(argo_cd := _argo_cd_over(platform)) \
        .when(lambda: argo_cd.mark_on(SOME_APPLICATION, kind)) \
        .then(the_answer_was(MarkFound(action_id=SOME_MARK.action_id, written_at=None)))


# ---------------------------------------------------------------------------
# What a change leaves the server holding, on `argocd_double` in-process
# ---------------------------------------------------------------------------

# The account the platform records Argus's syncs under: the account Argus is
# configured to recognise as its own, spelled in another case - which is the
# drift telling them apart exists to survive.
AS_THE_PLATFORM_RECORDS_IT = THE_ACCOUNT_ARGUS_SIGNS_IN_AS.lower()
NO_SUCH_APPLICATION = "kuki-shop"

# The server's clock, read to the millisecond so that a moment said to the
# second is seen to be cut there - and that moment, cut, and as the server
# spells one it records.
SOME_MOMENT = datetime(2026, 11, 25, 9, 30, 15, 417000, tzinfo=UTC)
THE_MOMENT_TO_THE_SECOND = SOME_MOMENT.replace(microsecond=0)
THE_MOMENT_AS_RECORDED = "2026-11-25T09:30:15Z"

# Two revisions, the earlier one deployed first, and what each renders.
SOME_EARLIER_REVISION = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
THE_REVISION_RUNNING = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"
SOME_REPOSITORY = "https://github.com/ohadraz/io-shop"
SOME_PATH = "deploy/io-shop"
THE_EARLIER_ENTRY = HistoryEntry(history_id=8, revision=SOME_EARLIER_REVISION,
                                 deployed_at="2026-11-25T08:05:00Z",
                                 repo_url=SOME_REPOSITORY, path=SOME_PATH,
                                 initiated_by=SOMEBODY_ELSE)
THE_ENTRY_RUNNING = HistoryEntry(history_id=9, revision=THE_REVISION_RUNNING,
                                 deployed_at="2026-11-25T09:05:00Z",
                                 repo_url=SOME_REPOSITORY, path=SOME_PATH,
                                 initiated_by=SOMEBODY_ELSE)
THE_IMAGES_RUNNING = {SOME_APPLICATION: "io-shop:0d8e826",
                      "migrate": "io-shop-migrations:0d8e826"}
THE_EARLIER_IMAGES = {SOME_APPLICATION: "io-shop:544cef3",
                      "migrate": "io-shop-migrations:544cef3"}
# What the earlier entry applied, as the client reads it off the server: its
# revision, and the source it was synced from with its keys sorted.
WHAT_THE_EARLIER_ENTRY_APPLIED = Applied(
    revision=SOME_EARLIER_REVISION,
    source=json.dumps({"repoURL": SOME_REPOSITORY, "path": SOME_PATH}, sort_keys=True)
)
# One the repository has, whose manifests hold no Deployment of the application's.
A_REVISION_RENDERING_NOTHING = "26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2"
# One the repository does not have.
NO_SUCH_REVISION = "4c810f22894e612ced87f5ee3f3062dfeb785050"
SOME_RENDERINGS = (
    Rendering(revision=SOME_EARLIER_REVISION, containers=(
        Container(name=SOME_APPLICATION, image=THE_EARLIER_IMAGES[SOME_APPLICATION]),
        Container(name="migrate", image=THE_EARLIER_IMAGES["migrate"], init=True)
    )),
    Rendering(revision=THE_REVISION_RUNNING, containers=(
        Container(name=SOME_APPLICATION, image=THE_IMAGES_RUNNING[SOME_APPLICATION]),
        Container(name="migrate", image=THE_IMAGES_RUNNING["migrate"], init=True)
    )),
    Rendering(revision=A_REVISION_RENDERING_NOTHING, containers=())
)
# What somebody set on the Deployment by hand, over what the revision renders.
SOME_IMAGES_SET_BY_HAND = {SOME_APPLICATION: "io-shop:hotfix-1",
                           "migrate": "io-shop-migrations:hotfix-1"}
SOME_CONTAINERS_SET_BY_HAND = (
    Container(name=SOME_APPLICATION, image=SOME_IMAGES_SET_BY_HAND[SOME_APPLICATION]),
    Container(name="migrate", image=SOME_IMAGES_SET_BY_HAND["migrate"], init=True)
)

# Nodes, one carrying a card and one carrying none, and the pod serving.
SOME_NODES = (Node(name=SOME_NODE, card=SOME_CARD), Node(name="cpu-node-1"))
DONT_CARE_WHEN_THE_POD_SERVING_STARTED = datetime(2026, 11, 25, 9, 6, 2, tzinfo=UTC)

# The autoscaler of the application the server holds, in the namespace its resources are
# in (`framework.argocd_in_process`).
THE_AUTOSCALER_HELD = Autoscaler(name="io-shop-hpa", namespace="production")
# An autoscaler the server does not hold, beside the one it does, and bounds
# with a floor between them, so that a floor written as the ceiling, or as the
# ceiling too, is seen.
SOME_OTHER_AUTOSCALER = Autoscaler(name="kuki-hpa", namespace=THE_AUTOSCALER_HELD.namespace)
SOME_BOUNDS = AutoscalerBounds(floor=2, ceiling=8)
SOME_FLOOR = 5
SOME_COUNT = 3
SOME_OTHER_COUNT = 6

# `SOME_MARK` as the server reads it back, and another claim's mark.
THE_MARK_FOUND = MarkFound(action_id=SOME_MARK.action_id, written_at=THE_MOMENT_THE_MARK_SAYS)
SOME_OTHER_MARK = Mark(action_id="6f1c1d2e-0000-4000-8000-0000000000a2",
                       written_at=datetime(2026, 11, 18, 13, 5, 9, tzinfo=UTC))


@dataclass(frozen=True)
class _Held:
    """The write tier's client on a server of its own, and how to tell the
    server to finish what it was asked."""

    client: ArgoCdClient
    finished: Callable[[], None]


def _a_client_on(state: PlatformState, *, unreachable: bool = False) -> _Held:
    """The write tier's client, recognising `THE_ACCOUNT_ARGUS_SIGNS_IN_AS` as
    Argus's, on a server holding `state` whose clock stands at `SOME_MOMENT`."""
    argo_cd = argo_cd_holding(state, clock=lambda: SOME_MOMENT, unreachable=unreachable)

    return _Held(client=ArgoCdClient(argo_cd_settings(THE_ACCOUNT_ARGUS_SIGNS_IN_AS),
                                     _deployed_as(),
                                     transport=argo_cd.transport),
                 finished=argo_cd.finished)


# Every write the server answers with when it answered, on its own clock, and
# the read that asks it the time.
EVERY_DATED_ASK = [
    pytest.param(lambda client: client.scale(SOME_APPLICATION, SOME_COUNT, SOME_MARK),
                 id="scale"),
    pytest.param(lambda client: client.set_accelerator_pin(SOME_APPLICATION, SOME_CARD,
                                                           SOME_MARK),
                 id="pin"),
    pytest.param(lambda client: client.set_autoscaler_floor(SOME_APPLICATION, THE_AUTOSCALER_HELD,
                                                            SOME_FLOOR, SOME_MARK),
                 id="floor"),
    pytest.param(lambda client: client.roll_back(SOME_APPLICATION,
                                                 THE_EARLIER_ENTRY.history_id),
                 id="rollback"),
    pytest.param(lambda client: client.now(SOME_APPLICATION), id="now")
]


@pytest.mark.integration
def test_the_images_running_are_the_running_revision_s_init_containers_among_them() -> None:
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application()))) \
        .when(lambda: a_held.client.images_running(SOME_APPLICATION)) \
        .then(the_answer_was(THE_IMAGES_RUNNING))


@pytest.mark.integration
def test_images_set_by_hand_are_what_runs_whatever_the_revision_renders() -> None:
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application(
            running=SOME_CONTAINERS_SET_BY_HAND
        )))) \
        .when(lambda: a_held.client.images_running(SOME_APPLICATION)) \
        .then(the_answer_was(SOME_IMAGES_SET_BY_HAND))


@pytest.mark.integration
def test_the_images_at_a_revision_are_what_the_server_renders_it_as() -> None:
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application()))) \
        .when(lambda: a_held.client.images_at(SOME_APPLICATION, SOME_EARLIER_REVISION)) \
        .then(the_answer_was(THE_EARLIER_IMAGES))


@pytest.mark.integration
def test_suspended_and_resumed_the_server_stops_and_starts_syncing_itself_marked() -> None:
    def suspended_then_resumed() -> tuple[bool, bool, MarkFound | None]:
        a_held.client.suspend_sync(SOME_APPLICATION, SOME_OTHER_MARK)
        after_suspending = a_held.client.is_syncing_itself(SOME_APPLICATION)
        a_held.client.resume_sync(SOME_APPLICATION, SOME_MARK)

        return (after_suspending,
                a_held.client.is_syncing_itself(SOME_APPLICATION),
                a_held.client.mark_on(SOME_APPLICATION, MarkedObject.APPLICATION))

    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application()))) \
        .when(suspended_then_resumed) \
        .then(the_answer_was((False, True, THE_MARK_FOUND)))


@pytest.mark.integration
@pytest.mark.parametrize("syncs_itself", [
    pytest.param(True, id="syncing itself"),
    pytest.param(False, id="with no policy of syncing itself")
])
def test_whether_the_server_syncs_an_application_itself_is_as_it_holds_it(
    *, syncs_itself: bool
) -> None:
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application(
            syncs_itself=syncs_itself
        )))) \
        .when(lambda: a_held.client.is_syncing_itself(SOME_APPLICATION)) \
        .then(the_answer_was(syncs_itself))


@pytest.mark.integration
def test_a_scale_is_the_count_the_deployment_is_then_asked_for_marked() -> None:
    def scaled() -> tuple[int, MarkFound | None]:
        a_held.client.scale(SOME_APPLICATION, SOME_OTHER_COUNT, SOME_MARK)

        return (a_held.client.rollout_of(SOME_APPLICATION).replicas_wanted,
                a_held.client.mark_on(SOME_APPLICATION, MarkedObject.DEPLOYMENT))

    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application(
            replicas=SOME_COUNT
        )))) \
        .when(scaled) \
        .then(the_answer_was((SOME_OTHER_COUNT, THE_MARK_FOUND)))


@pytest.mark.integration
def test_a_pin_holds_the_pods_to_a_card_and_its_release_to_none_marked() -> None:
    def pinned_then_released() -> tuple[str | None, str | None, MarkFound | None]:
        a_held.client.set_accelerator_pin(SOME_APPLICATION, SOME_CARD, SOME_OTHER_MARK)
        pinned = a_held.client.accelerator_pin_of(SOME_APPLICATION)
        a_held.client.set_accelerator_pin(SOME_APPLICATION, None, SOME_MARK)

        return (pinned,
                a_held.client.accelerator_pin_of(SOME_APPLICATION),
                a_held.client.mark_on(SOME_APPLICATION, MarkedObject.DEPLOYMENT))

    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application(
            accelerator_pin=SOME_OTHER_CARD
        )))) \
        .when(pinned_then_released) \
        .then(the_answer_was((SOME_CARD, None, THE_MARK_FOUND)))


@pytest.mark.integration
def test_a_floor_raises_the_autoscaler_s_and_nothing_else_of_it_marked() -> None:
    def floor_raised() -> tuple[AutoscalerBounds, MarkFound | None]:
        a_held.client.set_autoscaler_floor(SOME_APPLICATION, THE_AUTOSCALER_HELD, SOME_FLOOR,
                                         SOME_MARK)

        return (a_held.client.autoscaler_bounds(SOME_APPLICATION, THE_AUTOSCALER_HELD),
                a_held.client.mark_on(SOME_APPLICATION, MarkedObject.AUTOSCALER))

    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application(
            autoscaler=AutoscalerState(autoscaler=THE_AUTOSCALER_HELD, bounds=SOME_BOUNDS)
        )))) \
        .when(floor_raised) \
        .then(the_answer_was((AutoscalerBounds(floor=SOME_FLOOR, ceiling=SOME_BOUNDS.ceiling),
                              THE_MARK_FOUND)))


@pytest.mark.integration
@pytest.mark.parametrize("dated", EVERY_DATED_ASK)
def test_the_server_answers_with_when_it_answered_by_its_own_clock_to_the_second(
    dated: Callable[[ArgoCdClient], datetime | None]
) -> None:
    # What a change's way back is dated by. A server that does not sync the
    # application itself, so that a rollback is answered rather than refused.
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application(
            syncs_itself=False,
            autoscaler=AutoscalerState(autoscaler=THE_AUTOSCALER_HELD, bounds=SOME_BOUNDS)
        )))) \
        .when(lambda: dated(a_held.client)) \
        .then(the_answer_was(THE_MOMENT_TO_THE_SECOND))


@pytest.mark.integration
@pytest.mark.parametrize("kind", list(MarkedObject))
def test_an_object_nobody_marked_carries_no_mark(kind: MarkedObject) -> None:
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application(
            autoscaler=AutoscalerState(autoscaler=THE_AUTOSCALER_HELD, bounds=SOME_BOUNDS)
        )))) \
        .when(lambda: a_held.client.mark_on(SOME_APPLICATION, kind)) \
        .then(the_answer_was(None))


@pytest.mark.integration
def test_an_application_with_no_autoscaler_has_no_mark_on_one_after_its_deployment_is_marked(
) -> None:
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application(autoscaler=None))),
               calling(lambda: a_held.client.scale(SOME_APPLICATION, SOME_COUNT, SOME_MARK))) \
        .when(lambda: a_held.client.mark_on(SOME_APPLICATION, MarkedObject.AUTOSCALER)) \
        .then(the_answer_was(None))


@pytest.mark.integration
@pytest.mark.parametrize(("seeded", "found"), [
    pytest.param(AutoscalerState(autoscaler=THE_AUTOSCALER_HELD, bounds=SOME_BOUNDS),
                 THE_AUTOSCALER_HELD, id="one"),
    pytest.param(None, None, id="none")
])
def test_an_application_s_autoscaler_is_the_one_the_server_holds(
    seeded: AutoscalerState | None, found: Autoscaler | None
) -> None:
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application(
            autoscaler=seeded
        )))) \
        .when(lambda: a_held.client.autoscaler_of(SOME_APPLICATION)) \
        .then(the_answer_was(found))


@pytest.mark.integration
def test_an_application_never_deployed_has_no_autoscaler() -> None:
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application(history=(),
                                                                            pods=())))) \
        .when(lambda: a_held.client.autoscaler_of(SOME_APPLICATION)) \
        .then(the_answer_was(None))


@pytest.mark.integration
def test_a_rollback_while_the_server_syncs_the_application_itself_is_refused() -> None:
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application(
            syncs_itself=True
        )))) \
        .when(attempting(lambda: a_held.client.roll_back(SOME_APPLICATION,
                                                       THE_EARLIER_ENTRY.history_id))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            _it_was_known_not_applied(expected=True)
        ))


@pytest.mark.integration
def test_a_rollback_to_an_entry_the_history_does_not_hold_is_refused() -> None:
    no_such_entry = THE_ENTRY_RUNNING.history_id + 100

    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application(
            syncs_itself=False
        )))) \
        .when(attempting(lambda: a_held.client.roll_back(SOME_APPLICATION, no_such_entry))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            _it_was_known_not_applied(expected=True)
        ))


@pytest.mark.integration
def test_a_finished_rollback_is_recorded_as_argus_s_and_runs_what_it_returned_to() -> None:
    # Recorded under the account Argus signs in as, spelled as the server
    # spells it - which is still told as Argus's. What was set by hand is
    # rendered over by the revision returned to.
    def rolled_back() -> tuple[DeploymentRecord, dict[str, str]]:
        a_held.client.suspend_sync(SOME_APPLICATION, SOME_MARK)
        a_held.client.roll_back(SOME_APPLICATION, THE_EARLIER_ENTRY.history_id)
        a_held.finished()

        return (a_held.client.deployments_of(SOME_APPLICATION)[-1],
                a_held.client.images_running(SOME_APPLICATION))

    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(
            _a_seeded_application(syncs_itself=True, running=SOME_CONTAINERS_SET_BY_HAND),
            signed_in_as=AS_THE_PLATFORM_RECORDS_IT
        ))) \
        .when(rolled_back) \
        .then(the_answer_was((
            DeploymentRecord(revision=SOME_EARLIER_REVISION,
                             deployed_at=parse_iso(THE_MOMENT_AS_RECORDED),
                             applied=WHAT_THE_EARLIER_ENTRY_APPLIED,
                             repo_url=SOME_REPOSITORY,
                             path=SOME_PATH,
                             initiated_by=AS_THE_PLATFORM_RECORDS_IT,
                             made_by_argus=True),
            THE_EARLIER_IMAGES
        )))


@pytest.mark.integration
def test_a_finished_rollback_is_the_last_sync_run_argus_s_and_succeeded() -> None:
    # Nothing is asked for any more once it has run.
    def rolled_back() -> SyncOperations:
        a_held.client.roll_back(SOME_APPLICATION, THE_EARLIER_ENTRY.history_id)
        a_held.finished()

        return a_held.client.sync_operations_of(SOME_APPLICATION)

    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(
            _a_seeded_application(syncs_itself=False), signed_in_as=AS_THE_PLATFORM_RECORDS_IT
        ))) \
        .when(rolled_back) \
        .then(the_answer_was(SyncOperations(requested=None, last_run=SyncRun(
            revision=SOME_EARLIER_REVISION,
            initiated_by=AS_THE_PLATFORM_RECORDS_IT,
            started_at=THE_MOMENT_TO_THE_SECOND,
            phase=SyncPhase.SUCCEEDED,
            made_by_argus=True,
            applied=WHAT_THE_EARLIER_ENTRY_APPLIED
        ))))


@pytest.mark.integration
def test_a_rollback_asked_applies_what_the_entry_it_returns_to_applied() -> None:
    # The choreography tells this rollback's own sync - asked and not yet run,
    # running, or done - from anybody else's by what it applies, held against
    # what the entry it returns to applied. So the server's request and the
    # history it serves read alike: the entry's revision and source, copied onto
    # the sync a rollback to it asks for.
    def asked() -> tuple[Applied | None, Applied]:
        a_held.client.roll_back(SOME_APPLICATION, THE_EARLIER_ENTRY.history_id)
        requested = a_held.client.sync_operations_of(SOME_APPLICATION).requested
        returned_to = next(entry for entry in a_held.client.history_of(SOME_APPLICATION)
                           if entry.id == THE_EARLIER_ENTRY.history_id)

        return (None if requested is None else requested.applied), returned_to.applied

    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(
            _a_seeded_application(syncs_itself=False), signed_in_as=AS_THE_PLATFORM_RECORDS_IT
        ))) \
        .when(asked) \
        .then(the_answer_was((WHAT_THE_EARLIER_ENTRY_APPLIED, WHAT_THE_EARLIER_ENTRY_APPLIED)))


@pytest.mark.integration
def test_a_change_to_an_application_the_server_does_not_hold_is_refused_as_never_applied(
) -> None:
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application()))) \
        .when(attempting(lambda: a_held.client.scale(NO_SUCH_APPLICATION, SOME_COUNT,
                                                   SOME_MARK))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            _it_was_known_not_applied(expected=True)
        ))


@pytest.mark.integration
def test_a_change_to_a_server_nothing_reaches_is_unreachable_and_applied_nothing() -> None:
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application()),
                                    unreachable=True)) \
        .when(attempting(lambda: a_held.client.scale(SOME_APPLICATION, SOME_COUNT,
                                                   SOME_MARK))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformUnavailable),
            _it_was_known_not_applied(expected=True)
        ))


@pytest.mark.integration
def test_a_revision_the_server_renders_no_deployment_of_is_refused() -> None:
    # Compared with nothing, every image running would read as somebody else's.
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application()))) \
        .when(attempting(lambda: a_held.client.images_at(SOME_APPLICATION,
                                                       A_REVISION_RENDERING_NOTHING))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            _it_was_known_not_applied(expected=True)
        ))


@pytest.mark.integration
def test_a_revision_the_repository_does_not_have_is_unreachable_and_applied_nothing() -> None:
    # The server failing to render it, which is no refusal of what was asked.
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application()))) \
        .when(attempting(lambda: a_held.client.images_at(SOME_APPLICATION, NO_SUCH_REVISION))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformUnavailable),
            _it_was_known_not_applied(expected=True)
        ))


@pytest.mark.integration
@pytest.mark.parametrize("asked", [
    pytest.param(lambda client: client.autoscaler_bounds(SOME_APPLICATION,
                                                         SOME_OTHER_AUTOSCALER),
                 id="its bounds"),
    pytest.param(lambda client: client.set_autoscaler_floor(SOME_APPLICATION,
                                                            SOME_OTHER_AUTOSCALER,
                                                            SOME_FLOOR, SOME_MARK),
                 id="its floor")
])
def test_an_autoscaler_the_server_does_not_hold_is_refused(
    asked: Callable[[ArgoCdClient], Any]
) -> None:
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application(
            autoscaler=AutoscalerState(autoscaler=THE_AUTOSCALER_HELD, bounds=SOME_BOUNDS)
        )))) \
        .when(attempting(lambda: asked(a_held.client))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            _it_was_known_not_applied(expected=True)
        ))


@pytest.mark.integration
def test_a_server_at_rest_has_no_sync_asked_for_or_run() -> None:
    Scenario() \
        .given(a_held := _a_client_on(_a_server_holding(_a_seeded_application()))) \
        .when(lambda: a_held.client.sync_operations_of(SOME_APPLICATION)) \
        .then(the_answer_was(SyncOperations(requested=None, last_run=None)))


def _a_seeded_application(**changed: Any) -> ApplicationState:
    """`SOME_APPLICATION` as the server holds it, running `THE_REVISION_RUNNING`
    - with whatever a case says differently."""
    return ApplicationState(**{
        "name": SOME_APPLICATION,
        "history": (THE_EARLIER_ENTRY, THE_ENTRY_RUNNING),
        "renderings": SOME_RENDERINGS,
        "replicas": SOME_COUNT,
        "pods": (Pod(name="io-shop-1", node=SOME_NODE,
                     started_at=DONT_CARE_WHEN_THE_POD_SERVING_STARTED),),
        **changed
    })


def _a_server_holding(*applications: ApplicationState,
                      signed_in_as: str | None = THE_ACCOUNT_ARGUS_SIGNS_IN_AS
                      ) -> PlatformState:
    return PlatformState(applications=applications, nodes=SOME_NODES,
                         signed_in_as=signed_in_as)
