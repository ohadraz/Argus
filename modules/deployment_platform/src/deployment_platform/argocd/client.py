"""The deployment platform, as an Argo CD server answers for it.

The only place in Argus that knows Argo CD's wire shape: its routes, the selectors
a managed resource is addressed by, the bodies its actions and patches take, and
where in each answer the fact asked about lives. Everything above the port asks
for what it wants and gets Argus's own values back.

And the only place that knows what the platform calls a service. Everything above
asks by the service's own name, and here alone it becomes the application and the
Deployment that service is deployed as (`deployed.DeployedAs`). Neither is ever
answered with: what is said of a service names the service.

One client, built once, carries what every request shares - where the server is,
the credential, and how long to wait - so none of the three can be forgotten on a
request or spelled differently on two. The routes are templates, because the
demo's stand-in and a real server are one set of settings with two sets of values.

Two clients over the one wire: `ArgoCdReads`, the read tier's adapter, under a
credential that can change nothing, and `ArgoCdClient`, under the one that rolls
back - the server the write tier's adapter (`platform.ArgoCd`) makes its changes
through. The read tier's settings have no field for the write tier's credential.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPMethod
from typing import Annotated, Any, Final, Self, assert_never
from urllib.parse import quote

import httpx2
from core import (
    AUTHORIZATION_HEADER,
    BEARER_SCHEME,
    UNREADABLE,
    AdapterSettings,
    AddressStr,
    a_route_over,
    parse_iso,
    refuse_two_credentials,
    said_in_its_words,
    said_with_its_type,
    where_out_of_shape,
    without_a_password,
)
from evidence_contract import (
    PlatformSync,
    PodPlacement,
    RolloutProgress,
    RolloutStanding,
    ServiceScaling,
)
from http_applying import (
    DATE_HEADER,
    known_not_applied,
    open_client,
    raise_for_status,
    the_date_on,
)
from pydantic import AfterValidator, Field, JsonValue, ValidationError, model_validator

from deployment_platform.argocd.served import (
    ACCELERATOR_LABEL,
    ACTION_ANNOTATION,
    ANNOTATIONS,
    AUTOMATED,
    ENABLED,
    GROUP,
    KIND,
    LABELS,
    METADATA,
    MIN_REPLICAS,
    NAMESPACE,
    NODE_SELECTOR,
    REPLICAS,
    RESTARTED_AT_ANNOTATION,
    SPEC,
    SYNC_POLICY,
    TEMPLATE,
    TEMPLATE_HASH_LABEL,
    VERSION,
    WRITTEN_AT_ANNOTATION,
    AddressedNode,
    AskedOperation,
    BoundedAutoscaler,
    DeployedApplication,
    Initiator,
    Landed,
    LandedFrom,
    ManifestAnswer,
    ManifestsAnswer,
    MarkableObject,
    NamedNode,
    NumberedEntry,
    OperationRun,
    OwnedNode,
    PinnedDeployment,
    PlacedPodNode,
    PlacedTree,
    PodNode,
    ReconciledApplication,
    RenderedManifest,
    RolloutStatus,
    ServedShape,
    SizedDeployment,
    SourceAddress,
    StartedDeployment,
    SyncedApplication,
    TargetedAutoscaler,
    TemplatedDeployment,
    TemplatedReplicaSet,
    Tree,
)
from deployment_platform.argocd.server import (
    Autoscaler,
    AutoscalerBounds,
    HistoryEntry,
    MarkedObject,
    MarkFound,
    RequestedSync,
    SyncOperations,
    SyncPhase,
    SyncRun,
)
from deployment_platform.deployed import DeployedAsOf
from deployment_platform.failures import DeploymentPlatformRefused, DeploymentPlatformUnavailable
from deployment_platform.port import Applied, ComparedRollout, DeploymentRecord, Mark

logger = logging.getLogger(__name__)

# The fields of `ApplicationPatchRequest`, the body of
# `PATCH /api/v1/applications/{name}` (bound with `body: "*"`). The patch itself
# travels as a JSON-encoded string and is applied to the whole application.
PATCH_REQUEST_NAME: Final = "name"
PATCH_REQUEST_PATCH: Final = "patch"
PATCH_REQUEST_TYPE: Final = "patchType"
# The fields of `ApplicationRollbackRequest`: the application, and the history entry it is
# to go back to.
ROLLBACK_REQUEST_NAME: Final = "name"
ROLLBACK_REQUEST_ID: Final = "id"
# The field of a request to run a resource action that says which.
RESOURCE_ACTION_NAME: Final = "action"
# That route's name for an RFC 7386 merge patch. Not the resource route's
# `application/merge-patch+json`: the two routes spell the same kind of patch
# differently, and one constant for both would send one of them a type it refuses.
APPLICATION_MERGE_PATCH: Final = "merge"
# The resource route's spelling. The `+` in it is the documented trap on that
# route, and the reason the type travels in `params` rather than in a url
# assembled here: httpx2 percent-encodes a query value, where a hand-built query
# string carries the `+` through to a server that reads it as a space and refuses
# a patch type it has never heard of.
RESOURCE_MERGE_PATCH: Final = "application/merge-patch+json"

# How an application synced from its repository's root names the directory.
_THE_ROOT: Final = "."

# The manifests route's query parameter naming the revision to render.
_REVISION_PARAMETER: Final = "revision"

# How a mark's moment is spelled: UTC to the second, as the platform spells its own.
_WRITTEN_AT_FORMAT: Final = "%Y-%m-%dT%H:%M:%SZ"

# What Kubernetes says of a Deployment's condition, by its type.
_CONDITION_TRUE: Final = "True"
_CONDITION_FALSE: Final = "False"
# Pods the ReplicaSet could not create - a quota, most often - reported at once.
_REPLICA_FAILURE: Final = "ReplicaFailure"
# At `False` once the Deployment has made no progress within the deadline it
# declares. Never `False` while paused: the platform reports `Unknown` then.
_PROGRESSING: Final = "Progressing"

# What a process is, in the tree. Everything else it reports - the Deployment, the
# ReplicaSet, the Service - was created when somebody declared it.
POD_KIND: Final = "Pod"
# The info item of a pod that names the node it runs on.
NODE_INFO_ITEM: Final = "Node"

# The built-in resource action a restart is, by the name Argo CD registers it
# under, and what it is run against: Argo CD dispatches its Lua by group and kind,
# and it is written for `apps/Deployment` - which is also what a patch of the
# Deployment addresses.
RESTART_ACTION: Final = "restart"
DEPLOYMENT_GROUP: Final = "apps"
DEPLOYMENT_VERSION: Final = "v1"
DEPLOYMENT_KIND: Final = "Deployment"
# The resource route's name for the object a request is about. Not `name`, which is the
# application's.
_RESOURCE_NAME: Final = "resourceName"
# What a Deployment keeps its pods in: one for each pod template it was given, in the
# Deployment's own API group and version.
REPLICA_SET_KIND: Final = "ReplicaSet"

# Where in a pod template each thing is that says nothing of what the pods run: the
# label telling one ReplicaSet's from another's, the moment of a restart, and the card
# the pods are held to.
_THE_HASH: Final = (METADATA, LABELS, TEMPLATE_HASH_LABEL)
_THE_RESTART: Final = (METADATA, ANNOTATIONS, RESTARTED_AT_ANNOTATION)
_THE_CARD: Final = (SPEC, NODE_SELECTOR, ACCELERATOR_LABEL)

# What an autoscaler is, for addressing it on the resource route. The name and the
# namespace are the tree's; these are what was asked for rather than what was found.
AUTOSCALER_GROUP: Final = "autoscaling"
AUTOSCALER_VERSION: Final = "v2"
AUTOSCALER_KIND: Final = "HorizontalPodAutoscaler"

REQUEST_TIMEOUT_SECONDS: Final = 10.0

# Argo CD's `OperationPhase` values, as Argus names them.
_FAILED: Final = "Failed"
_ERROR: Final = "Error"
_PHASES: Final = {
    "Running": SyncPhase.RUNNING,
    "Succeeded": SyncPhase.SUCCEEDED,
    _FAILED: SyncPhase.FAILED,
    _ERROR: SyncPhase.ERROR,
    "Terminating": SyncPhase.TERMINATING
}
# What the controller says a run ended with where it was terminated - by
# somebody, or by the controller itself where `controller.sync.timeout.seconds`
# is set and the run outlasts it, or its operation state outgrows the size
# limit (controller/appcontroller.go); a timeout's stop taking more than one
# pass ends in "Operation terminated" as a person's does - from
# gitops-engine's `syncContext.Terminate()` (pkg/sync/sync_context.go):
# `setOperationPhase(common.OperationFailed, "Operation terminated")` once every
# hook is stopped, `setOperationPhase(common.OperationError, "Operation
# termination had errors")` where one would not stop, and
# `setOperationPhase(common.OperationError, fmt.Sprintf("Failed to get hook
# health: %v", err))` where a hook's health could not be read on the way. The
# last is written nowhere else in that file - `Sync`'s own health failure is a
# resource's result, lower-cased, never the operation's message - so its prefix
# alone says termination. Once the controller is done the run reads only
# `Failed` or `Error`, and these words are all that tell it from a run that
# failed of itself - so a run carrying any of them is `SyncPhase.TERMINATED`,
# and nothing above the port reads the words.
RUN_TERMINATED_MESSAGE: Final = "Operation terminated"
RUN_TERMINATION_ERRED_MESSAGE: Final = "Operation termination had errors"
RUN_TERMINATION_HOOK_HEALTH_PREFIX: Final = "Failed to get hook health: "
_ENDED_BY_TERMINATION: Final = {(_FAILED, RUN_TERMINATED_MESSAGE),
                                (_ERROR, RUN_TERMINATION_ERRED_MESSAGE)}
# What the platform answers a sync - a rollback among them - asked while
# another is still being run (`FailedPrecondition`, served as a 400).
ANOTHER_OPERATION_IN_PROGRESS: Final = "another operation is already in progress"

# The lowest status a server uses to say the failure is its own rather than the
# request's. Below it the platform has read what was asked and rejected it, which
# is the platform working.
_THE_SERVERS_OWN_FAULT: Final = 500


# What a setting that holds one of Argo CD's routes is declared as.
type _ApplicationRoute = Annotated[str, AfterValidator(a_route_over("application"))]


class ArgoCdServerSettings(AdapterSettings):
    """Where the Argo CD server is, and the routes a read goes to - what both
    tiers share, and no credential.

    The routes are templates over the application, and default to Argo CD's own. A
    stand-in that serves the same requests somewhere else is named here and nowhere
    else; a path carrying no placeholder is formatted to itself.
    """

    argocd_base_url: AddressStr = Field(default=..., min_length=1)
    # The name the platform records Argus's own actions under - the account the
    # write tier's credential belongs to, which Argo CD writes on each history
    # entry as `initiatedBy.username`. The counterpart of the flag provider's
    # `UNLEASH_ACTOR`, for the same reason: a rollback Argus made lands in the
    # deploy history a later round reads, and kept there it is offered as the
    # change to undo. Empty switches the filtering off, the honest setting where
    # the credential is shared - and leaves every rollback put-back to a person,
    # since whether a rollback is still Argus's is asked by this name.
    argocd_actor: str = "Argus"
    argocd_application_path: _ApplicationRoute = "/api/v1/applications/{application}"
    # Where the platform says what is actually *running*, and where an autoscaler
    # is patched - the only place a live replica count can be read, since the
    # values file says what git asks for and the two differ the moment anybody
    # scales.
    argocd_resource_path: _ApplicationRoute = "/api/v1/applications/{application}/resource"
    # What an application is made of: its pods, and its autoscaler's own name. A
    # pod's creation time is what confirms a restart landed, and it is per
    # application - restarting a dependency is confirmed by looking at the
    # dependency.
    argocd_resource_tree_path: _ApplicationRoute = (
        "/api/v1/applications/{application}/resource-tree"
    )
    # Which namespace a service's Deployment lives in, where the service declares
    # none of its own (`DEPLOYED_SERVICES`): the one it is read, scaled and restarted
    # in. One for all three, since a dependency in somebody else's namespace is
    # restarted there only once its own entry says so.
    argocd_namespace: str = "production"


class ArgoCdReadSettings(ArgoCdServerSettings):
    """The server, and the credential the read tier asks it under.

    Read by the read tier's root. These settings hold no field for the write
    tier's credential: a read tier handed one could roll back under it, whatever
    its port is typed as.
    """

    # An account that can read the platform and change nothing on it. Empty
    # means no credential is sent at all, rather than an invented one a real
    # server would reject as meaningless; the demo's stand-in answers reads
    # without one.
    argocd_read_token: str = ""

    @model_validator(mode="after")
    def _one_credential_at_most(self) -> Self:
        refuse_two_credentials(self.argocd_base_url, self.argocd_read_token,
                               address_in="ARGOCD_BASE_URL", token_in="ARGOCD_READ_TOKEN")

        return self


class ArgoCdSettings(ArgoCdServerSettings):
    """The server, the write tier's credential, and the routes a change goes to.

    One set for every request the write tier makes, its reads among them, where
    there used to be one per action each redeclaring the server and the
    credential. Read by the write tier's root alone. No read token: the write
    tier's reads go under the credential that makes its writes.

    The autoscaler's address is not among them, because it is read from the tree
    rather than configured.
    """

    # Empty means no credential is sent at all, rather than an invented one a
    # real server would reject as meaningless. The demo's stand-in answers
    # reads without one and refuses a rollback that carries no token it issued.
    argocd_auth_token: str = ""
    # Where a resource action is run, which is what a restart is and no other
    # change here: a scale-out and a pin patch the resource. v2 rather than the
    # original, which takes the same fields as query parameters and is deprecated
    # since Argo CD 3.1. Named for the endpoint rather than for the
    # restart, because the action is told apart by the name in the body.
    argocd_resource_action_path: _ApplicationRoute = (
        "/api/v1/applications/{application}/resource/actions/v2"
    )
    # Where a rollback is asked for.
    #
    # A rollback is three requests, not one - the application is read for which
    # entry is running and whether the platform is reconciling it,
    # reconciliation is suspended because a real server refuses a rollback while
    # it is on, and only then is the rollback asked for. The first two go to
    # the application path: the suspension is a merge patch of the application
    # itself (`PATCH /api/v1/applications/{application}`, Argo CD 3.1 or later),
    # never a write to its spec route, which replaces the whole spec with
    # whatever it is sent.
    argocd_rollback_path: _ApplicationRoute = "/api/v1/applications/{application}/rollback"
    # What the platform renders an application as at a revision - what git ships,
    # where the resource route says what is running. A put-back of a rollback
    # compares the two's images, because a `kubectl set image` leaves no history
    # entry to find it by.
    argocd_manifests_path: _ApplicationRoute = "/api/v1/applications/{application}/manifests"

    @model_validator(mode="after")
    def _one_credential_at_most(self) -> Self:
        refuse_two_credentials(self.argocd_base_url, self.argocd_auth_token,
                               address_in="ARGOCD_BASE_URL", token_in="ARGOCD_AUTH_TOKEN")

        return self


class _OneServer[S: ArgoCdServerSettings]:
    """What the read tier's adapter and the write tier's client share: one
    client configured for the server, under the credential the tier holds,
    and every read the read tier asks.

    A class because everything here shares one configured client, and every
    request is a method on it. Each is asked by a service's own name, and
    `deployed_as` says what the platform calls it. `transport` is where a test puts
    the platform; left out, requests go over the network.
    """

    def __init__(self,
                 settings: S,
                 credential: str,
                 deployed_as: DeployedAsOf,
                 transport: httpx2.BaseTransport | None) -> None:
        self._settings = settings
        self._deployed_as = deployed_as
        self._client = open_client(
            base_url=settings.argocd_base_url,
            headers=_headers_for(credential),
            timeout=REQUEST_TIMEOUT_SECONDS,
            transport=transport
        )

    def close(self) -> None:
        """Closes the client every request here is made through."""
        self._client.close()

    def deployments_of(self, service: str, /) -> list[DeploymentRecord]:
        """Every deployment recorded, in the order the platform serves them.

        `history` is `omitempty` in Argo CD's own type, so an application that has
        never deployed has no such key - an ordinary answer, not a malformed one.
        An entry whose moment is no time is one: the history is refused.
        """
        served = self._history_served(service, DeployedApplication[LandedFrom])

        return _parsed(
            lambda: [_a_record_of(entry, self._settings.argocd_actor) for entry in served],
            f"[{service}]'s deployment history"
        )

    def _history_served[E: Landed](self,
                                   service: str,
                                   shape: type[DeployedApplication[E]]) -> list[E]:
        """The application's history as the platform serves it, each entry read
        for as much of it as `shape` asks."""
        return _read_as(
            shape, self._application(service), f"[{service}]'s deployment history"
        ).status.history

    def rollout_of(self, service: str, /) -> RolloutProgress:
        """How far the running Deployment has got, read from the live resource.

        Asked for by the Deployment's own selectors, as every read of it is: the
        platform finds a live resource by group, kind, namespace and name, and
        refuses a request that leaves them out.

        A manifest naming no generation and carrying no rollout status, or an empty
        one, reads as converged, and that is a decision rather than a fallback:
        nothing in it says any replica is lagging. In any other, a number left out
        of the status is zero, which is how Kubernetes writes one.

        A status of a generation before the Deployment's own says nothing of the
        change made since: it is reported as it stands, and as awaiting the platform.
        So is the empty one of a Deployment the platform has never looked at.
        A manifest that does not say how many replicas it was asked for is refused,
        because a guessed count is how a rollout nobody can read becomes one
        reported as converged.

        How the application's last sync stands is said beside the counts, and changes
        none of them: a rollback is answered as it is accepted, and until the sync
        applies it the Deployment is still the one it replaces. The application is read
        before the Deployment, because a sync that finished between the two reads the
        other way round would leave the Deployment before it looking like its result.
        """
        application = _read_as(SyncedApplication, self._application(service),
                               f"[{service}]'s syncs")

        return _the_progress_of(service, self._the_live_deployment(service),
                                last_sync=_how_the_last_sync_stands(application))

    def compared_rollout_of(self, service: str, /) -> ComparedRollout:
        """The rollout, and how many of the replicas still to be replaced run what the
        ones replacing them run.

        Told by what the templates say and never by who wrote them: a restart and a
        hold to a card are looked past, being known to change nothing the pods run,
        and any other difference is another make of pod.

        The ReplicaSets are read only where some replica is behind and the Deployment
        shows that a restart or a write of Argus's may be why. Every other rollout is
        answered from the Deployment alone.

        A sync under way is not read, and so never said. One with later waves or a
        PostSync hook keeps its `operation` through the rollout, so an answer that
        waited for it to end would hide the counts of a rollout half way. Nor would the
        two together tell a sync not yet applied from a finished one: an operation
        exists and the counts say converged while a PostSync hook runs after the
        rollout as well.
        """
        live = self._the_live_deployment(service)
        progress = _the_progress_of(service, live, last_sync=None)

        if progress.standing is not RolloutStanding.CONVERGING:
            return ComparedRollout(progress=progress, replicas_replaced_alike=0)

        deployment = _read_as(TemplatedDeployment, live, f"[{service}]'s running Deployment")

        if not _may_be_making_the_same_pods(deployment):
            return ComparedRollout(progress=progress, replicas_replaced_alike=0)

        return ComparedRollout(
            progress=progress,
            replicas_replaced_alike=self._those_replaced_alike(
                service, deployment.spec.template,
                behind=progress.replicas_serving - progress.replicas_updated
            )
        )

    def _those_replaced_alike(self,
                              service: str,
                              template: dict[str, JsonValue],
                              *,
                              behind: int) -> int:
        """How many of the `behind` replicas not on `template` differ from it in
        nothing that changes what they run.

        `behind` is the Deployment's own count, and the ReplicaSets are read a moment
        after it. So theirs are used only where some differ and some do not, and never
        to say that none of those behind does, where one was found.

        Refused where no ReplicaSet with pods is an older one: the replicas behind are
        then of a make nobody can see, and a new revision that finished between the
        two reads would be told as a restart.
        """
        made_from = _without(template, *_THE_HASH)
        what_they_run = _what_its_pods_run(template)
        older = [one for one in self._replica_sets_with_pods(service)
                 if _without(one.spec.template, *_THE_HASH) != made_from]
        alike = [one for one in older
                 if _what_its_pods_run(one.spec.template) == what_they_run]

        if not older:
            raise DeploymentPlatformRefused(
                f"[{service}] has {behind} replica{'' if behind == 1 else 's'} not "
                f"updated, and no ReplicaSet of "
                f"its Deployment says what they were made from",
                known_not_applied=True
            )

        if len(alike) == len(older):
            return behind

        return min(sum(one.status.replicas for one in alike), behind - 1)

    def _replica_sets_with_pods(self, service: str) -> list[TemplatedReplicaSet]:
        """The ReplicaSets of the application's own Deployment that have pods.

        Found by the pods the tree lists, because a Deployment keeps its last ten
        ReplicaSets with none, and read whole, because the tree says nothing of a
        template. One whose every pod is going has none left to replace.
        """
        what = f"[{service}]'s resource tree"
        tree = _read_as(Tree, self._tree(service), what)
        owners_of_pods = {
            (parent.namespace, parent.name)
            for node in _of_kind(POD_KIND, tree)
            for parent in _read_as(OwnedNode, node, what).parents
            if parent.kind == REPLICA_SET_KIND
        }
        its_deployment = self._deployed_as(service).deployment
        found = []

        for node in _of_kind(REPLICA_SET_KIND, tree):
            replica_set = _read_as(OwnedNode, node, what)
            of_the_deployment = any(
                parent.kind == DEPLOYMENT_KIND and parent.name == its_deployment
                for parent in replica_set.parents
            )

            if of_the_deployment and (replica_set.namespace, replica_set.name) in owners_of_pods:
                found.append(self._the_replica_set(service, replica_set))

        return [one for one in found if one.status.replicas > 0]

    def _the_replica_set(self, service: str, node: OwnedNode) -> TemplatedReplicaSet:
        selected = {
            **self._the_deployment_of(service),
            _RESOURCE_NAME: node.name,
            NAMESPACE: node.namespace,
            KIND: REPLICA_SET_KIND
        }

        return _read_as(TemplatedReplicaSet, self._manifest(service, selected),
                        f"[{service}]'s ReplicaSet [{node.name}]")

    def placements_of(self, service: str, /) -> list[PodPlacement]:
        """Each pod's node off its own info, and that node's card off the host of
        the same name.

        The tree says the two things in two places, and only together do they say
        what a replica runs on. A pod with no `Node` item has not been placed, and
        one whose `createdAt` cannot be read cannot be put either side of an onset,
        so both are left out. A tree listing no hosts, or a host without the
        label, says nothing about a card - a platform not allow-listing the label
        and a node with no GPU look the same here, and neither is a guess.
        """
        what = f"[{service}]'s resource tree"
        tree = _read_as(PlacedTree, self._tree(service), what)
        cards = {
            host.name: host.labels.card if host.labels is not None else None
            for host in tree.hosts or []
        }
        placed = []

        for node in _of_kind(POD_KIND, tree):
            pod = _read_as(PlacedPodNode, node, what)
            on = _the_node_named_in(pod)

            if on is None:
                continue

            started_at = _when_it_was_created(pod.created_at)

            if started_at is None:
                logger.warning("pod start time unreadable", extra={
                    "service": service, "pod": pod.name
                })
                continue

            placed.append(
                PodPlacement(
                    pod=_read_as(NamedNode, node, what).name,
                    node=on,
                    accelerator=cards.get(on),
                    started_at=started_at
                )
            )

        return placed

    def scaling_of(self, service: str, /) -> ServiceScaling:
        """The count the live Deployment asks for, and the ceiling of the autoscaler that
        sizes it, `None` where none does."""
        wanted = _the_progress_of(service, self._the_live_deployment(service),
                                  last_sync=None).replicas_wanted
        autoscaler = self.autoscaler_of(service)

        return ServiceScaling(
            replicas_wanted=wanted,
            ceiling=(None if autoscaler is None
                     else self.autoscaler_bounds(service, autoscaler).ceiling)
        )

    def autoscaler_of(self, service: str, /) -> Autoscaler | None:
        """The autoscaler in the tree that sizes the service's own Deployment.

        An application may run several Deployments, each with one of its own, and the
        tree says of an autoscaler only its name and where it is: what it sizes is in its
        live manifest. Kubernetes looks for that in the autoscaler's own namespace, so
        one in another is passed over unread.

        Matched on kind alone in the tree: a version would refuse a cluster serving
        `v2beta2` for a reason that has nothing to do with whether it can be pinned.
        """
        what = f"[{service}]'s autoscaler"
        tree = _read_as(Tree, self._tree(service), f"[{service}]'s resource tree")
        its_deployment = self._the_deployment_of(service)

        for listed in _of_kind(AUTOSCALER_KIND, tree):
            node = _read_as(AddressedNode, listed, what)

            if node.namespace != its_deployment[NAMESPACE]:
                continue

            autoscaler = Autoscaler(name=node.name, namespace=node.namespace)
            sizes = _read_as(TargetedAutoscaler,
                             self._manifest(service, _addressing(autoscaler)), what).spec.target

            if (sizes.kind, sizes.name) == (DEPLOYMENT_KIND, its_deployment[_RESOURCE_NAME]):
                return autoscaler

        return None

    def autoscaler_bounds(self,
                          service: str,
                          autoscaler: Autoscaler,
                          /) -> AutoscalerBounds:
        bounds = _read_as(
            BoundedAutoscaler,
            self._manifest(service, _addressing(autoscaler)),
            f"[{service}]'s autoscaler bounds"
        ).spec

        return AutoscalerBounds(floor=bounds.min_replicas, ceiling=bounds.max_replicas)

    def _the_deployment_of(self, service: str) -> dict[str, str]:
        """The application's own Deployment, as the resource route selects it.

        The namespace the service declares, or the one configured
        (`argocd_namespace`), because it is the same Deployment a resize is written
        to.
        """
        deployed = self._deployed_as(service)

        return {
            _RESOURCE_NAME: deployed.deployment,
            NAMESPACE: deployed.namespace or self._settings.argocd_namespace,
            GROUP: DEPLOYMENT_GROUP,
            VERSION: DEPLOYMENT_VERSION,
            KIND: DEPLOYMENT_KIND
        }

    def _the_live_deployment(self, service: str) -> JsonValue:
        return self._manifest(service, self._the_deployment_of(service))

    def _manifest(self,
                  service: str,
                  params: dict[str, str]) -> JsonValue:
        """A managed resource's live manifest, parsed out of its text wrapper."""
        what = f"[{service}]'s live manifest"
        answer = _read_as(
            ManifestAnswer,
            self._get(self._settings.argocd_resource_path, service, params),
            what
        )

        return _parsed(lambda: _json_in(answer.manifest), what)

    def _application(self, service: str) -> JsonValue:
        return self._get(self._settings.argocd_application_path, service)

    def _tree(self, service: str) -> JsonValue:
        return self._get(self._settings.argocd_resource_tree_path, service)

    def _get(self,
             route: str,
             service: str,
             params: dict[str, str] | None = None) -> JsonValue:
        """One read's answer, parsed and not yet read for what it says."""
        response = self._send(HTTPMethod.GET, route, service, params=params)

        return _parsed(lambda: _json_in(response.content),
                       f"the answer from [{_said_of(response.request.url)}]")

    def _send(self,
              method: HTTPMethod,
              route: str,
              service: str,
              params: dict[str, str] | None = None,
              body: Any = None) -> httpx2.Response:
        """One request, its failure said as one of the two kinds a caller tells apart.

        A status of the platform's own rather than a list of them: `502` and `503`
        are the same outage seen at different hops, `504` is it seen through a
        proxy that waited, and which arrives is a fact about how the platform is
        fronted.

        Sent to the application the service is deployed as, its name quoted whole: a
        `#`, `?` or `/` left in it would ask of another application, or of none.
        """
        application = self._deployed_as(service).application
        path = route.format(application=quote(application, safe=""))

        try:
            response = self._client.request(method, path, params=params, json=body)
            raise_for_status(response)
        # Every way of getting no answer that can be read, one that cannot be decoded
        # among them; and `ValueError`, since a host no name can be spelled as fails to
        # encode only as it is dialled.
        except (httpx2.RequestError, ValueError) as error:
            raise DeploymentPlatformUnavailable(
                f"{method} [{path}] got no answer: {said_in_its_words(error)}",
                known_not_applied=known_not_applied(method, error)
            ) from error
        except httpx2.HTTPStatusError as error:
            failure = (
                DeploymentPlatformUnavailable
                if error.response.status_code >= _THE_SERVERS_OWN_FAULT
                else DeploymentPlatformRefused
            )
            # Refused, and not for want of anything: a change asked again while
            # the first asking is still being run says nothing of whether that
            # first one will land.
            already_running = ANOTHER_OPERATION_IN_PROGRESS in error.response.text
            raise failure(
                f"{method} [{path}] was answered "
                f"[{error.response.status_code}]: {error.response.text:.200}",
                known_not_applied=known_not_applied(method, error) and not already_running
            ) from error

        return response


class ArgoCdReads(_OneServer[ArgoCdReadSettings]):
    """The read tier's deployment-platform port, answered by an Argo CD server
    under the read tier's own credential.

    Holds no write and no credential that could make one: the read server is
    built with this, and a rollback made under the token it holds would be one
    the read tier made.
    """

    def __init__(self,
                 settings: ArgoCdReadSettings,
                 deployed_as: DeployedAsOf,
                 transport: httpx2.BaseTransport | None = None) -> None:
        super().__init__(settings, settings.argocd_read_token, deployed_as, transport)


class ArgoCdClient(_OneServer[ArgoCdSettings]):
    """`ArgoCdServer`, answered by one Argo CD server under the write tier's
    credential - its reads included, made while it writes.

    Built by `ArgoCd` alone, which answers the port's intents through it; the
    read tier's is `ArgoCdReads`.
    """

    def __init__(self,
                 settings: ArgoCdSettings,
                 deployed_as: DeployedAsOf,
                 transport: httpx2.BaseTransport | None = None) -> None:
        super().__init__(settings, settings.argocd_auth_token, deployed_as, transport)

    def now(self, service: str, /) -> datetime:
        """The `Date` the application's own route is answered with.

        Every format RFC 9110 (5.6.7) has a recipient accept, the obsolete two
        among them; the asctime one names no zone, and HTTP's dates are UTC. An
        answer with no readable `Date` is refused rather than dated by this
        process's clock, which a change the platform recorded could fall the
        wrong side of.
        """
        answered = self._send(HTTPMethod.GET, self._settings.argocd_application_path, service)
        what = f"the date [{service}] was served with"
        served_at = _parsed(lambda: the_date_on(answered), what)

        if served_at is None:
            raise DeploymentPlatformRefused(f"{what} does not say what was asked: there is none",
                                            known_not_applied=True)

        return served_at

    def history_of(self, service: str, /) -> list[HistoryEntry]:
        """Every entry recorded, in the order the platform serves them, each
        with its `id` and what it applied as well as what `deployments_of`
        reads of it."""
        return [
            _an_entry_of(entry, self._settings.argocd_actor)
            for entry in self._history_served(service, DeployedApplication[NumberedEntry])
        ]

    def sync_operations_of(self, service: str, /) -> SyncOperations:
        """The application's `operation` and its `status.operationState`.

        The first is set the moment a sync is asked for and cleared only once it
        finishes; the second appears when the controller starts running it. A
        platform that keeps neither - the demo's stand-in keeps no state of its
        runs - answers with neither, and a caller has the history alone.
        """
        what = f"[{service}]'s syncs"
        served = _read_as(SyncedApplication, self._application(service), what)
        run = None if served.status is None else served.status.operation_state
        argus = self._settings.argocd_actor

        return SyncOperations(
            requested=None if served.operation is None else _a_request_of(served.operation, argus),
            last_run=None if run is None else _parsed(lambda: _a_run_of(run, argus), what)
        )

    def mark_on(self, service: str, kind: MarkedObject, /) -> MarkFound | None:
        """The mark on the object's own metadata, never on a pod template's:
        Argus writes its mark on the object, and one found in a template is not
        one Argus wrote.

        Each object is read where its write is sent - the application on its own
        route, the Deployment and the autoscaler as live manifests, the
        autoscaler addressed as the tree names it. An application with no
        autoscaler has no mark on one. A mark whose moment is absent, or is not
        spelled as Argus spells one, still names its action; the moment is then
        unknown rather than made up.
        """
        match kind:
            case MarkedObject.APPLICATION:
                found = self._application(service)
            case MarkedObject.DEPLOYMENT:
                found = self._the_live_deployment(service)
            case MarkedObject.AUTOSCALER:
                autoscaler = self.autoscaler_of(service)

                if autoscaler is None:
                    return None

                found = self._manifest(service, _addressing(autoscaler))
            case _:
                assert_never(kind)

        marked = _read_as(MarkableObject, found, f"the mark on [{service}]'s {kind}")
        annotations = None if marked.metadata is None else marked.metadata.annotations

        if annotations is None or annotations.action is None:
            return None

        return MarkFound(action_id=annotations.action,
                         written_at=_when_it_was_marked(annotations.written_at))

    def is_syncing_itself(self, service: str, /) -> bool:
        """Read exactly as Argo CD's own `SyncPolicy.IsAutomatedSyncEnabled` reads it.

        An `automated` object whose `enabled` is absent or true. The presence of
        the object is a lookup for a key and not a truthiness test - an `automated`
        of `{}` means automated, and reading it as false would leave an action to
        be refused by a server this had just called compliant. And
        `enabled: false` means configured and not syncing.
        """
        served = _read_as(ReconciledApplication, self._application(service),
                          f"[{service}]'s sync policy")
        policy = served.spec.sync_policy
        automated = None if policy is None else policy.automated

        return automated is not None and automated.enabled is not False

    def suspend_sync(self, service: str, mark: Mark, /) -> None:
        self._set_sync(service, reconciling=False, mark=mark)

    def resume_sync(self, service: str, mark: Mark, /) -> None:
        self._set_sync(service, reconciling=True, mark=mark)

    def scale(self, service: str, replicas: int, mark: Mark, /) -> datetime | None:
        """A merge patch of the Deployment's count, beside the mark, answered
        with the answer's `Date` - see `roll_back`.

        Not the built-in `scale` action: its Lua writes the count and nothing
        else, so a resize made through it could not say whose it was. The count
        is a number here, being the manifest's own field.
        """
        return self._a_write_dated(
            HTTPMethod.POST,
            self._settings.argocd_resource_path,
            service,
            params={
                **self._the_deployment_of(service),
                PATCH_REQUEST_TYPE: RESOURCE_MERGE_PATCH
            },
            body=json.dumps({**_marked(mark), SPEC: {REPLICAS: replicas}})
        )

    def roll_back(self, service: str, to_entry: int, /) -> datetime | None:
        """The rollback route, answered with the answer's `Date`.

        Read as `now` reads it, off the answer to the write itself, so dating
        the change costs no read of its own. `None` where the answer carries no
        readable `Date`: the change landed, so it is never refused for that,
        and this process's clock is no stand-in for the platform's.
        """
        return self._a_write_dated(
            HTTPMethod.POST,
            self._settings.argocd_rollback_path,
            service,
            body={ROLLBACK_REQUEST_NAME: self._deployed_as(service).application,
                  ROLLBACK_REQUEST_ID: to_entry}
        )

    def restart(self, service: str, /) -> None:
        """Runs the built-in `restart` action on the service's own Deployment.

        v2 rather than the original, which carries the same fields as query
        parameters and is deprecated since Argo CD 3.1. The Deployment is the one
        this service is deployed as, never one name for all: that carried one
        deployment into every request, and restarted the wrong thing when a
        dependency was meant.
        """
        deployed = self._deployed_as(service)

        self._send(
            HTTPMethod.POST,
            self._settings.argocd_resource_action_path,
            service,
            body=self._a_deployment_action(
                RESTART_ACTION, deployed.namespace or self._settings.argocd_namespace,
                deployed.deployment
            )
        )

    def newest_pod_started_at(self, service: str, /) -> float | None:
        """The newest pod's `createdAt`, as epoch seconds.

        The *newest*, because a rollout has two pods in it for a while and the
        older one is precisely the process a restart has to be told apart from. A
        pod whose creation time cannot be read is passed over: a crash on one
        unparseable timestamp would report an unconfirmable restart as a broken
        one.
        """
        what = f"[{service}]'s resource tree"
        readable: list[float] = []

        for node in _of_kind(POD_KIND, _read_as(Tree, self._tree(service), what)):
            pod = _read_as(PodNode, node, what)
            came_up = _when_it_was_created(pod.created_at)

            if came_up is None:
                logger.warning("pod start time unreadable", extra={
                    "service": service, "pod": pod.name
                })
                continue

            readable.append(came_up.timestamp())

        return max(readable) if readable else None

    def set_autoscaler_floor(self,
                             service: str,
                             autoscaler: Autoscaler,
                             floor: int,
                             mark: Mark,
                             /) -> datetime | None:
        """A merge patch of the floor alone, beside the mark, as the resource
        route carries one - answered with the answer's `Date`, as `roll_back` is.

        A JSON-encoded *string* rather than an object - the vendor's own shape for
        this body, and the mirror of the manifest arriving as text from the same
        route. One field of the spec, because a merge patch says only what
        changes: a body carrying the ceiling would re-assert a human's
        declaration as though Argus had decided it.
        """
        return self._a_write_dated(
            HTTPMethod.POST,
            self._settings.argocd_resource_path,
            service,
            params={**_addressing(autoscaler), PATCH_REQUEST_TYPE: RESOURCE_MERGE_PATCH},
            body=json.dumps({**_marked(mark), SPEC: {MIN_REPLICAS: floor}})
        )

    def accelerator_pin_of(self, service: str, /) -> str | None:
        """The card the live Deployment's pod template selects, read off the
        resource the platform is running rather than the values file."""
        deployment = _read_as(PinnedDeployment, self._the_live_deployment(service),
                              f"[{service}]'s node selector")
        template = deployment.spec.template
        pod = None if template is None else template.spec
        selector = None if pod is None else pod.node_selector

        return None if selector is None else selector.card

    def images_running(self, service: str, /) -> dict[str, str]:
        """The images the live Deployment's pod template starts, read off the
        resource the platform is running rather than the values file.

        Every container, init containers too: a `kubectl set image` can change
        any of them, and none of it leaves an entry in the platform's history.
        """
        return _the_images_in(_read_as(
            StartedDeployment, self._the_live_deployment(service),
            f"[{service}]'s running images"
        ))

    def images_at(self, service: str, revision: str, /) -> dict[str, str]:
        """The images the application's own Deployment starts as the platform
        renders `revision`.

        Argo CD's `ManifestResponse` carries every manifest the revision renders,
        each as text. The application's Deployment is the one of that kind and
        name; a Service beside it, or another chart's Deployment, says nothing
        about it. A revision rendering none is refused rather than answered as no
        images: compared with nothing, every image running would read as
        somebody else's.
        """
        what = f"[{service}]'s manifests at [{revision}]"
        answer = _read_as(
            ManifestsAnswer,
            self._get(self._settings.argocd_manifests_path, service,
                      {_REVISION_PARAMETER: revision}),
            what
        )

        its_deployment = self._deployed_as(service).deployment

        def its_own_deployment() -> JsonValue:
            deployments = [
                manifest
                for manifest in [_json_in(text) for text in answer.manifests]
                if _is_the_deployment_named(its_deployment,
                                            RenderedManifest.model_validate(manifest))
            ]

            if not deployments:
                raise ValueError(f"no Deployment named [{its_deployment}] is rendered")

            return deployments[0]

        return _the_images_in(_read_as(StartedDeployment, _parsed(its_own_deployment, what), what))

    def set_accelerator_pin(self,
                            service: str,
                            accelerator: str | None,
                            mark: Mark,
                            /) -> datetime | None:
        """A merge patch of the card label alone, on the pod template's selector,
        beside the mark on the Deployment's own metadata - answered with the
        answer's `Date`, as `roll_back` is.

        The label and nothing else of the template, because a merge patch says
        only what changes: a body carrying the whole selector would replace
        selectors somebody else declared. A `None` is sent as a null, which RFC
        7386 reads as removing the key - how a pin onto a deployment that had
        none is let go.
        """
        return self._a_write_dated(
            HTTPMethod.POST,
            self._settings.argocd_resource_path,
            service,
            params={
                **self._the_deployment_of(service),
                PATCH_REQUEST_TYPE: RESOURCE_MERGE_PATCH
            },
            body=json.dumps({
                **_marked(mark),
                SPEC: {TEMPLATE: {SPEC: {NODE_SELECTOR: {ACCELERATOR_LABEL: accelerator}}}}
            })
        )

    def _set_sync(self, service: str, *, reconciling: bool, mark: Mark) -> None:
        """A merge patch of the switch alone, beside the mark, on the application
        route.

        Not the spec route: that takes its body as the *whole* spec and replaces
        the application's with it. And not an `automated` object of Argus's own:
        the one the operator declared carries their `prune` and `selfHeal`. Off is
        `enabled: false`; back on is a `null`, which a merge patch reads as removing
        the key and the platform reads as on.
        """
        switch = None if reconciling else False

        self._send(
            HTTPMethod.PATCH,
            self._settings.argocd_application_path,
            service,
            body={
                PATCH_REQUEST_NAME: self._deployed_as(service).application,
                PATCH_REQUEST_PATCH: json.dumps(
                    {**_marked(mark), SPEC: {SYNC_POLICY: {AUTOMATED: {ENABLED: switch}}}}
                ),
                PATCH_REQUEST_TYPE: APPLICATION_MERGE_PATCH
            }
        )

    def _a_deployment_action(self,
                             action: str,
                             namespace: str,
                             name: str) -> dict[str, Any]:
        return {
            NAMESPACE: namespace,
            _RESOURCE_NAME: name,
            GROUP: DEPLOYMENT_GROUP,
            KIND: DEPLOYMENT_KIND,
            RESOURCE_ACTION_NAME: action
        }

    def _a_write_dated(self,
                       method: HTTPMethod,
                       route: str,
                       service: str,
                       params: dict[str, str] | None = None,
                       body: Any = None) -> datetime | None:
        """One write, answered with its answer's `Date` where it carries a
        readable one and `None` where it does not."""
        answered = self._send(method, route, service, params=params, body=body)

        try:
            written_at = the_date_on(answered)
        except ValueError:
            written_at = None

        if written_at is None:
            logger.warning("write answered undated",
                           extra={"service": service, "date": answered.headers.get(DATE_HEADER)})

        return written_at


def _marked(mark: Mark) -> dict[str, Any]:
    """The part of a merge patch that marks the object as Argus's: both
    annotations on its own metadata, the moment in UTC to the second."""
    return {
        METADATA: {
            ANNOTATIONS: {
                ACTION_ANNOTATION: mark.action_id,
                WRITTEN_AT_ANNOTATION: mark.written_at.astimezone(UTC).strftime(
                    _WRITTEN_AT_FORMAT
                )
            }
        }
    }


def _when_it_was_marked(written_at: object) -> datetime | None:
    """A mark's moment read back as `_marked` spells it, or `None` where it is
    absent or spelled otherwise."""
    if not isinstance(written_at, str):
        return None

    try:
        return datetime.strptime(written_at, _WRITTEN_AT_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        return None


def _is_the_deployment_named(name: str, manifest: RenderedManifest) -> bool:
    named = None if manifest.metadata is None else manifest.metadata.name

    return manifest.kind == DEPLOYMENT_KIND and named == name


def _the_images_in(deployment: StartedDeployment) -> dict[str, str]:
    """Each container's image in a Deployment's pod template, by container name,
    init containers among them."""
    pod = deployment.spec.template.spec

    return {
        container.name: container.image
        for container in [*(pod.init_containers or []), *pod.containers]
    }


def _headers_for(auth_token: str) -> dict[str, str]:
    return {AUTHORIZATION_HEADER: f"{BEARER_SCHEME} {auth_token}"} if auth_token else {}


def _addressing(autoscaler: Autoscaler) -> dict[str, str]:
    """Which of the application's resources a request is about, as selectors.

    One spelling for the read and the write, because it is one resource: a read
    addressed at the autoscaler and a patch addressed at anything else would
    report one thing and change another. `resourceName` rather than `name`, which
    is the field a real Argo CD reads.
    """
    return {
        _RESOURCE_NAME: autoscaler.name,
        NAMESPACE: autoscaler.namespace,
        GROUP: AUTOSCALER_GROUP,
        VERSION: AUTOSCALER_VERSION,
        KIND: AUTOSCALER_KIND
    }


def _a_request_of(operation: AskedOperation, argus: str) -> RequestedSync:
    asked_by = _who_asked_for(operation)

    return RequestedSync(
        revision=_the_revision_synced_by(operation),
        initiated_by=asked_by,
        made_by_argus=_whether_argus_started(asked_by, argus),
        applied=_what_a_sync_applies(operation)
    )


def _a_run_of(run: OperationRun, argus: str) -> SyncRun:
    asked_by = _who_asked_for(run.operation)

    return SyncRun(
        revision=_the_revision_synced_by(run.operation),
        initiated_by=asked_by,
        started_at=parse_iso(run.started_at),
        phase=_the_phase_of(run),
        made_by_argus=_whether_argus_started(asked_by, argus),
        applied=_what_a_sync_applies(run.operation)
    )


def _the_revision_synced_by(operation: AskedOperation) -> str | None:
    """The revision an operation syncs to, or `None` where it names none."""
    return None if operation.sync is None else operation.sync.revision


def _the_phase_of(run: OperationRun) -> SyncPhase:
    """Where a run the controller ran stands - `TERMINATED` where it ended
    failed or errored in the words the controller ends a terminated run with,
    since only those words tell it from a run that failed of itself."""
    message = run.message or ""

    if (run.phase, message) in _ENDED_BY_TERMINATION or (
            run.phase == _ERROR and message.startswith(RUN_TERMINATION_HOOK_HEALTH_PREFIX)):
        return SyncPhase.TERMINATED

    return _PHASES[run.phase]


def _who_asked_for(operation: AskedOperation) -> str | None:
    """The account an operation was asked for by, or `None` where it names none
    - the platform's own sync."""
    return _the_account_of(operation.initiated_by) or None


def _the_account_of(initiated_by: Initiator | None) -> str | None:
    return None if initiated_by is None else initiated_by.username


def _what_a_sync_applies(operation: AskedOperation) -> Applied | None:
    """What a sync applies, as `HistoryEntry.applied` holds it - or `None`
    where it names no source of its own, an ordinary sync of whatever the
    application declares."""
    sync = operation.sync

    if sync is None or not sync.source:
        return None

    return _what_was_applied(sync.revision, sync.source)


def _what_was_applied(revision: str | None, source: dict[str, JsonValue] | None) -> Applied:
    """What an entry or a sync applies, in the two parts the platform compares
    to tell whether one sync is already made: the revision, and the whole
    source (`alreadyAttemptedSync`, controller/appcontroller.go). Each in one
    spelling - an empty field as an absent one, since to the platform's own
    types the two are one value, and the source's keys sorted - so two compare
    equal exactly where the platform's test does.

    One source, because an application with several is one this adapter cannot
    read the history of: the platform records its deployments with no single
    revision."""
    return Applied(revision=revision or "", source=json.dumps(source or {}, sort_keys=True))


def _an_entry_of(entry: NumberedEntry, argus: str) -> HistoryEntry:
    initiated_by = _the_account_of(entry.initiated_by)

    return HistoryEntry(
        id=entry.id,
        revision=entry.revision,
        deployed_at=entry.deployed_at,
        applied=_what_was_applied(entry.revision, entry.source),
        initiated_by=initiated_by,
        made_by_argus=_whether_argus_started(initiated_by, argus)
    )


def _a_record_of(entry: LandedFrom, argus: str) -> DeploymentRecord:
    came_from = entry.came_from or SourceAddress()
    initiated_by = _the_account_of(entry.initiated_by)

    return DeploymentRecord(
        revision=entry.revision,
        deployed_at=parse_iso(entry.deployed_at),
        applied=_what_was_applied(entry.revision, entry.source),
        # Argo CD always writes a source, and one it does not know - an entry of
        # an application with several sources - as an empty address.
        repo_url=came_from.repo_url or None,
        # The root is no directory within the repository, and "." is only
        # Argo CD's way of saying it.
        path=None if came_from.path == _THE_ROOT else came_from.path,
        initiated_by=initiated_by,
        made_by_argus=_whether_argus_started(initiated_by, argus)
    )


def _whether_argus_started(initiated_by: str | None, argus: str) -> bool | None:
    """Whether the account a deployment or a sync was started by is the one
    Argus signs in as. The one place either tier learns whose a change is: the
    read tier from a deployment's `made_by_argus`, the write tier from a
    deployment's and a sync's alike.

    Without regard to case. The account is seeded in the Target Environment's
    repository and named again in Argus's configuration, and case drifting
    between the two would quietly make Argus's own changes somebody else's.

    `None` where either is missing. With no account configured as Argus's,
    Argus shares its credential with people and nothing can tell them apart;
    with no account recorded, nobody is named. Reading either as "not Argus"
    would be acting on a guess - and in the one direction that matters, since a
    rollback Argus made, read as somebody else's, is a deployment it would then
    propose rolling back.
    """
    if not argus or not initiated_by:
        return None

    return initiated_by.casefold() == argus.casefold()


def _how_the_last_sync_stands(application: SyncedApplication) -> PlatformSync | None:
    """Under way from the moment it is asked for until the controller has ended it, and
    not applied where it ended failed, errored or stopped, which are the same two
    phases. The run on the application is the one before it until the controller has
    begun the one asked for, so the asking is read first."""
    if application.operation is not None:
        return PlatformSync.UNDER_WAY

    run = None if application.status is None else application.status.operation_state

    return (PlatformSync.NOT_APPLIED if run is not None and run.phase in (_FAILED, _ERROR)
            else None)


def _the_progress_of(service: str,
                     live: JsonValue,
                     *,
                     last_sync: PlatformSync | None) -> RolloutProgress:
    """How far the live Deployment has got, by what it says of itself - and how its
    application's last sync stands, `None` from a caller that read none."""
    what = f"[{service}]'s running Deployment"
    deployment = _read_as(SizedDeployment, live, what)
    wanted = deployment.spec.replicas
    is_paused = bool(deployment.spec.paused)
    generation = deployment.metadata.generation if deployment.metadata is not None else None

    if not deployment.status and generation is None:
        return RolloutProgress(
            replicas_wanted=wanted,
            replicas_serving=wanted,
            replicas_updated=wanted,
            is_paused=is_paused,
            last_sync=last_sync
        )

    status = _read_as(RolloutStatus, deployment.status, f"{what}'s status")

    return RolloutProgress(
        replicas_wanted=wanted,
        replicas_serving=status.replicas,
        replicas_updated=status.updated_replicas,
        replicas_unavailable=status.unavailable_replicas,
        is_paused=is_paused,
        has_failed=_cannot_finish(status),
        is_awaiting_the_platform=_is_behind(status, generation),
        last_sync=last_sync
    )


def _may_be_making_the_same_pods(deployment: TemplatedDeployment) -> bool:
    """Whether the Deployment shows a restart, or a write of Argus's.

    Argus's mark as well as the restart, because letting pods go from a card leaves
    nothing on the template to see. Both stay on for good, so they say only that the
    pods may be the same.
    """
    pods = deployment.spec.restarted.metadata
    itself = deployment.metadata
    restarted = (pods is not None and pods.annotations is not None
                 and pods.annotations.restarted_at is not None)
    written_by_argus = (itself is not None and itself.annotations is not None
                        and itself.annotations.action is not None)

    return restarted or written_by_argus


def _what_its_pods_run(template: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """A pod template without the three things known to say nothing of what its
    pods run. Anything else stays, so a field nobody thought of is a difference."""
    for path in (_THE_HASH, _THE_RESTART, _THE_CARD):
        template = _without(template, *path)

    return template


def _without(held: dict[str, JsonValue], first: str, *rest: str) -> dict[str, JsonValue]:
    """`held` without the field at the path, and without any object on the way to it
    that is then empty: Kubernetes takes an empty one and none for the same."""
    within = held.get(first)

    if rest and not isinstance(within, dict):
        return held

    others = {field: value for field, value in held.items() if field != first}
    left = _without(within, *rest) if rest and isinstance(within, dict) else {}

    return {**others, first: left} if left else others


def _is_behind(status: RolloutStatus, generation: int | None) -> bool:
    """Whether the status describes a generation before the Deployment's own.
    Where the Deployment names none, nothing says the status is old."""
    return generation is not None and status.observed_generation < generation


def _cannot_finish(status: RolloutStatus) -> bool:
    """Whether the Deployment's own conditions say it cannot finish.

    A condition absent reads as nothing having failed, for the reason a status
    absent reads as converged - the platform says when it has a problem.
    """
    stated = {condition.type: condition.status for condition in status.conditions}

    return (
        stated.get(_REPLICA_FAILURE) == _CONDITION_TRUE
        or stated.get(_PROGRESSING) == _CONDITION_FALSE
    )


def _when_it_was_created(created_at: str | None) -> datetime | None:
    """One `createdAt` as a moment, or `None` where it is not one."""
    if created_at is None:
        return None

    try:
        return parse_iso(created_at)
    except ValueError:
        return None


def _the_node_named_in(pod: PlacedPodNode) -> str | None:
    """The node a pod's info says it runs on, or `None` where it says none."""
    for item in pod.info or []:
        if item.name == NODE_INFO_ITEM and item.value:
            return item.value

    return None


def _of_kind(kind: str, tree: Tree) -> list[dict[str, JsonValue]]:
    """The tree's nodes of one kind, each still to be read."""
    return [node for node in tree.nodes if node.get(KIND) == kind]


def _said_of(url: httpx2.URL) -> str:
    """The address one request went to, for a failure to say, with what it asked for."""
    asked_for = f"?{url.query.decode()}" if url.query else ""

    return without_a_password(str(url.copy_with(query=None)),
                              configured_in="ARGOCD_BASE_URL") + asked_for


def _json_in(text: str | bytes) -> JsonValue:
    parsed: JsonValue = json.loads(text)
    return parsed


def _read_as[S: ServedShape](shape: type[S], answer: JsonValue, what: str) -> S:
    """An answer, or a part of one, read in the shape its vendor documents."""
    return _parsed(lambda: shape.model_validate(answer), what)


def _parsed[T](read: Callable[[], T], what: str) -> T:
    """`read()`, with an answer that does not say what was asked refused.

    Refused rather than unreachable: the platform answered. A parse gone wrong
    here read as an outage would pass over every action through a platform that
    is perfectly well.

    Known not to have applied anything: only a read's answer is parsed, and a
    read changes nothing however its answer reads.
    """
    try:
        parsed = read()
    except ValidationError as error:
        raise DeploymentPlatformRefused(
            f"{what} does not say what was asked: not in the documented shape at "
            f"{where_out_of_shape(error, 'answer')}",
            known_not_applied=True
        ) from error
    except UNREADABLE as error:
        raise DeploymentPlatformRefused(
            f"{what} does not say what was asked: {said_with_its_type(error)}",
            known_not_applied=True
        ) from error

    return parsed
