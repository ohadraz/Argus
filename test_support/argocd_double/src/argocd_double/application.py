"""One application, as Argo CD keeps it and as it serves it.

The live Deployment and autoscaler are held as the manifests Kubernetes keeps,
and the application's spec and annotations as Argo CD does, so a merge patch
lands on the whole object it was sent to.

A merge patch of a live resource keeps only the fields its kind has. Argo CD
sends one with no field validation (`PatchResource`, gitops-engine
pkg/utils/kube/ctl.go), so Kubernetes drops a field the kind does not have and
says so in a warning nobody reads: a misspelt field is written and never read
back. The kinds are known as deep as Argus writes them, a pod's spec at most;
below that a patch lands whole. A `status` in one is dropped too, since it is
written through its own subresource.

How an application is served, read in Argo CD's source at v3.6.7
(pkg/apis/application/v1alpha1/types.go):
- An entry's `source` and `initiatedBy` are always there, empty where nothing
  is known: both are Go structs, which `omitempty` never leaves out, and a
  source's `repoURL` is not `omitempty` either. So an entry with no source of
  its own says `{"repoURL": ""}`.
- A history, a list of nodes or a list of hosts with nothing in it is left out,
  and so are a host's labels where it has none Argo CD may report.
- `hosts` is the nodes the application's own pods run on, and no others.
- A pod waiting for a node still has its `Node` item, with no value
  (controller/cache/info.go).
- The spec's source is the one declared. A sync to another revision, a rollback
  among them, changes the history and not the spec.
- Every moment is UTC, to the second.
- A node names what owns it in `parentRefs`: a pod its ReplicaSet, a ReplicaSet
  its Deployment. A ReplicaSet is found and read as any live resource is.

A ReplicaSet's pod template is its Deployment's as it stood when the ReplicaSet
was made, and the label `pod-template-hash` (`getNewReplicaSet`,
pkg/controller/deployment/sync.go, read in Kubernetes' source at v1.34.0).

Left out on purpose:
- An application's sync status, its health and its summary.
- A tree's Services, and `createdAt` on anything but a pod.
- A Deployment's `status` beyond what a case stages: it does not follow a scale.
- What a rollout does to the ReplicaSets: they are the ones a case stages, and a
  pod whose ReplicaSet no case names has no owner in the tree.
- What a sync resets beside the images: a count or a card set by hand stays, and
  no pod is replaced.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Final
from uuid import NAMESPACE_URL, uuid5

DEPLOYMENT: Final = "Deployment"
REPLICA_SET: Final = "ReplicaSet"
AUTOSCALER: Final = "HorizontalPodAutoscaler"
POD: Final = "Pod"

# Where an application's own resources live, and the project it is in.
DEFAULT_NAMESPACE: Final = "production"
_PROJECT: Final = "default"
# Where the application itself is kept, which is Argo CD's own namespace.
ARGO_CD_S_NAMESPACE: Final = "argocd"
_THE_CLUSTER: Final = "https://kubernetes.default.svc"

# How many entries a history keeps where the application does not say.
_HISTORY_LIMIT: Final = 10

_CONTAINERS: Final = "containers"
# The label a Deployment selects its pods by, Kubernetes' recommended one for an
# application's name. A Deployment with no selector is one Kubernetes refuses,
# and so is an autoscaler naming nothing it scales: both are required fields.
_NAME_LABEL: Final = "app.kubernetes.io/name"
_INIT_CONTAINERS: Final = "initContainers"
# The label Kubernetes tells one ReplicaSet's pods from another's by.
_HASH_LABEL: Final = "pod-template-hash"
# The API group and version a Deployment and a ReplicaSet are in.
_APPS_GROUP: Final = "apps"
_APPS_VERSION: Final = "v1"
_APPS: Final = f"{_APPS_GROUP}/{_APPS_VERSION}"

_MOMENT_FORMAT: Final = "%Y-%m-%dT%H:%M:%SZ"

# Every field of the two kinds Argus patches, as deep as it patches them: `None`
# where whatever is below is kept. Read from Kubernetes' API reference at 1.33
# (ObjectMeta, DeploymentSpec, PodTemplateSpec, PodSpec,
# HorizontalPodAutoscalerSpec in autoscaling/v2).
_OBJECT_META: Final = dict.fromkeys((
    "annotations", "creationTimestamp", "deletionGracePeriodSeconds", "deletionTimestamp",
    "finalizers", "generateName", "generation", "labels", "managedFields", "name",
    "namespace", "ownerReferences", "resourceVersion", "selfLink", "uid"
))
_POD_SPEC: Final = dict.fromkeys((
    "activeDeadlineSeconds", "affinity", "automountServiceAccountToken", "containers",
    "dnsConfig", "dnsPolicy", "enableServiceLinks", "ephemeralContainers", "hostAliases",
    "hostIPC", "hostNetwork", "hostPID", "hostUsers", "hostname", "imagePullSecrets",
    "initContainers", "nodeName", "nodeSelector", "os", "overhead", "preemptionPolicy",
    "priority", "priorityClassName", "readinessGates", "resourceClaims", "resources",
    "restartPolicy", "runtimeClassName", "schedulerName", "schedulingGates",
    "securityContext", "serviceAccount", "serviceAccountName", "setHostnameAsFQDN",
    "shareProcessNamespace", "subdomain", "terminationGracePeriodSeconds", "tolerations",
    "topologySpreadConstraints", "volumes"
))
_PATCHABLE: Final[dict[str, dict[str, Any]]] = {
    DEPLOYMENT: {
        "apiVersion": None, "kind": None, "metadata": _OBJECT_META,
        "spec": {
            **dict.fromkeys(("minReadySeconds", "paused", "progressDeadlineSeconds",
                             "replicas", "revisionHistoryLimit", "selector", "strategy")),
            "template": {"metadata": _OBJECT_META, "spec": _POD_SPEC}
        }
    },
    AUTOSCALER: {
        "apiVersion": None, "kind": None, "metadata": _OBJECT_META,
        "spec": dict.fromkeys(("behavior", "maxReplicas", "metrics", "minReplicas",
                               "scaleTargetRef"))
    }
}


@dataclass(frozen=True)
class Source:
    """Where an application's manifests come from."""

    repo_url: str
    path: str | None = None
    target_revision: str | None = None


@dataclass(frozen=True)
class Deployed:
    """One entry of an application's history. `source` is `None` where the entry
    carries none of its own, and `by` where nobody is named."""

    id: int
    revision: str
    deployed_at: datetime
    source: Source | None = None
    by: str | None = None
    started_at: datetime | None = None


@dataclass(frozen=True)
class Container:
    """One container the Deployment's pods start, and whether it runs before the
    ones serving."""

    name: str
    image: str
    init: bool = False


@dataclass(frozen=True)
class Pod:
    """One pod: the node it runs on, `None` where it waits for one, when it was
    created, and the name of the ReplicaSet that owns it, `None` where the case
    does not say."""

    name: str
    node: str | None
    created_at: datetime
    replica_set: str | None = None


@dataclass(frozen=True)
class ReplicaSet:
    """One ReplicaSet of the application's Deployment: what its pods start, how
    many there are, and what its pod template says beside the containers."""

    name: str
    containers: Sequence[Container]
    replicas: int
    annotations: Mapping[str, str] = field(default_factory=dict)
    node_selector: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Autoscaler:
    """An autoscaler as a case declares it."""

    name: str
    floor: int
    ceiling: int
    namespace: str = DEFAULT_NAMESPACE


@dataclass(frozen=True)
class Host:
    """A node of the cluster's, and the labels Argo CD is allowed to report."""

    name: str
    labels: Mapping[str, str]


class Application:
    """One application, running the last entry of its history.

    `renderings` is what each revision renders the Deployment's containers as, none
    where it renders no Deployment. A revision it does not name is one the
    repository does not have. `set_by_hand` is what somebody put on the live
    Deployment over that, until the next sync. An application with no history was
    never deployed, and has no Deployment. `source` is the one its spec declares,
    the running entry's where a case names none.
    """

    def __init__(self,
                 name: str,
                 *,
                 history: Sequence[Deployed] = (),
                 renderings: Mapping[str, Sequence[Container]] | None = None,
                 replicas: int = 1,
                 paused: bool = False,
                 pods: Sequence[Pod] = (),
                 replica_sets: Sequence[ReplicaSet] = (),
                 sync_policy: Mapping[str, Any] | None = None,
                 node_selector: Mapping[str, str] | None = None,
                 set_by_hand: Sequence[Container] | None = None,
                 deployment_status: Mapping[str, Any] | None = None,
                 autoscaler: Autoscaler | None = None,
                 namespace: str = DEFAULT_NAMESPACE,
                 source: Source | None = None) -> None:
        self.name: Final = name
        self.namespace: Final = namespace
        self.history = list(history)
        self.pods = list(pods)
        self.replica_sets = list(replica_sets)
        self.operation: dict[str, Any] | None = None
        self.operation_state: dict[str, Any] | None = None
        self._renderings = {revision: tuple(containers)
                            for revision, containers in (renderings or {}).items()}
        self._annotations: dict[str, str] = {}
        self._sync_policy = None if sync_policy is None else dict(sync_policy)
        self._live: dict[str, dict[str, Any]] = {}
        self._rollouts = 0
        self._source = source if source is not None or not self.history else (
            self.history[-1].source)

        if self.history:
            running = (self._what_runs_at(self.history[-1].revision) if set_by_hand is None
                       else set_by_hand)
            self._live[DEPLOYMENT] = {
                **_a_deployment(name, namespace),
                "spec": {
                    "replicas": replicas,
                    "paused": paused,
                    "selector": _selecting(name),
                    "template": _a_template(name, running, node_selector or {})
                },
                "status": dict(deployment_status or {})
            }

        if autoscaler is not None:
            self.declare(autoscaler)

    @property
    def sync_policy(self) -> dict[str, Any]:
        """The policy as declared and as since patched, empty where there is none."""
        return self._sync_policy or {}

    @property
    def syncs_itself(self) -> bool:
        """As Argo CD reads it (`IsAutomatedSyncEnabled`): an `automated` whose
        `enabled` is absent or true."""
        automated = self.sync_policy.get("automated")

        return automated is not None and automated.get("enabled") is not False

    @property
    def replicas(self) -> int:
        """The count the live Deployment asks for."""
        return int(self._live[DEPLOYMENT]["spec"]["replicas"])

    @property
    def node_selector(self) -> dict[str, str]:
        """What the live Deployment's pods are held to."""
        return dict(self._live[DEPLOYMENT]["spec"]["template"]["spec"]["nodeSelector"])

    @property
    def autoscaler_floor(self) -> int | None:
        """The live autoscaler's floor, `None` where there is no autoscaler."""
        held = self._live.get(AUTOSCALER)

        return None if held is None else int(held["spec"]["minReplicas"])

    def declare(self, autoscaler: Autoscaler) -> None:
        """An autoscaler of the application's, from here on."""
        self._live[AUTOSCALER] = {
            "apiVersion": "autoscaling/v2",
            "kind": AUTOSCALER,
            "metadata": {"name": autoscaler.name, "namespace": autoscaler.namespace},
            "spec": {"scaleTargetRef": {"apiVersion": _APPS, "kind": DEPLOYMENT,
                                        "name": self.name},
                     "minReplicas": autoscaler.floor, "maxReplicas": autoscaler.ceiling}
        }

    def patch(self, patch: Mapping[str, Any]) -> None:
        """A merge patch of the application, whoever sends it. Only its policy and
        its annotations are kept, the two Argus writes; a status in one is dropped,
        as Argo CD drops it (`updateApp`, server/application/application.go)."""
        merged = _merged(self.served(), patch)
        self._annotations = merged["metadata"].get("annotations") or {}
        self._sync_policy = merged["spec"].get("syncPolicy")

    def live(self, kind: str) -> dict[str, Any]:
        """The live manifest of the one resource of `kind`."""
        return self._live[kind]

    def live_replica_set(self, name: str) -> dict[str, Any]:
        """The live manifest of the ReplicaSet of that name."""
        held = next(one for one in self.replica_sets if one.name == name)
        template = _a_template(self.name, held.containers, held.node_selector)
        labels = {**template["metadata"]["labels"], _HASH_LABEL: name.rpartition("-")[-1]}

        return {
            "apiVersion": _APPS,
            "kind": REPLICA_SET,
            "metadata": {"name": name, "namespace": self.namespace, "labels": labels},
            "spec": {
                "replicas": held.replicas,
                "selector": {"matchLabels": labels},
                "template": {
                    **template,
                    "metadata": {
                        "labels": labels,
                        **({"annotations": dict(held.annotations)} if held.annotations else {})
                    }
                }
            },
            "status": {"replicas": held.replicas}
        }

    def patch_live(self, kind: str, patch: Mapping[str, Any]) -> None:
        """A merge patch of the one live resource of `kind`, less every field the
        kind does not have."""
        self._live[kind] = _merged(self._live[kind], _known_to(_PATCHABLE[kind], patch))

    def record(self, revision: str, *, source: Source | None, by: str | None,
               started_at: datetime, deployed_at: datetime) -> None:
        """A sync that landed: its entry, numbered after the last and the oldest
        dropped past the limit (`persistRevisionHistory`, controller/state.go),
        and the live Deployment starting what the revision renders."""
        running = self._what_runs_at(revision)
        entry = Deployed(id=self.history[-1].id + 1, revision=revision,
                         deployed_at=deployed_at, source=source, by=by, started_at=started_at)
        self.history = [*self.history, entry][-_HISTORY_LIMIT:]
        template = self._live[DEPLOYMENT]["spec"]["template"]
        template["spec"] = {
            **{field: value for field, value in template["spec"].items()
               if field not in (_CONTAINERS, _INIT_CONTAINERS)},
            **_as_containers(running)
        }

    def replace_pods(self, at: datetime) -> None:
        """Every pod replaced by a new one, created at `at` on the same node."""
        self._rollouts += 1
        self.pods = [replace(pod, name=f"{pod.name}-{self._rollouts}", created_at=at)
                     for pod in self.pods]

    def served(self) -> dict[str, Any]:
        """The application, as its own route and a patch of it answer it."""
        source = self._source
        status: dict[str, Any] = {}

        if self.history:
            status["history"] = [_as_history(entry) for entry in self.history]
        if self.operation_state is not None:
            status["operationState"] = self.operation_state

        return {
            "metadata": {
                "name": self.name,
                "namespace": ARGO_CD_S_NAMESPACE,
                **({"annotations": self._annotations} if self._annotations else {})
            },
            "spec": {
                **({} if source is None else {"source": as_source(source)}),
                "destination": {"server": _THE_CLUSTER, "namespace": self.namespace},
                "project": _PROJECT,
                **({} if self._sync_policy is None else {"syncPolicy": self._sync_policy})
            },
            "status": status,
            **({} if self.operation is None else {"operation": self.operation})
        }

    def tree(self, hosts: Sequence[Host]) -> dict[str, Any]:
        """The application's resource tree, and which of `hosts` its pods run on."""
        nodes = [
            {
                **_a_node("", "v1", POD, self.namespace, pod.name),
                **({} if pod.replica_set is None
                   else {"parentRefs": [self._replica_set_node(pod.replica_set)]}),
                # The node is never the first thing said of a pod.
                "info": [
                    {"name": "Status Reason",
                     "value": "Pending" if pod.node is None else "Running"},
                    {"name": "Node", **({} if pod.node is None else {"value": pod.node})}
                ],
                "createdAt": as_moment(pod.created_at)
            }
            for pod in self.pods
        ]

        for kind, manifest in self._live.items():
            group, _, version = manifest["apiVersion"].partition("/")
            nodes.append(_a_node(group, version, kind, manifest["metadata"]["namespace"],
                                 manifest["metadata"]["name"]))

        its_deployment = _a_node(_APPS_GROUP, _APPS_VERSION, DEPLOYMENT, self.namespace, self.name)
        nodes.extend({**self._replica_set_node(held.name), "parentRefs": [its_deployment]}
                     for held in self.replica_sets)

        run_on = {pod.node for pod in self.pods}
        listed = [{"name": host.name, **({"labels": dict(host.labels)} if host.labels else {})}
                  for host in hosts if host.name in run_on]

        return {**({"nodes": nodes} if nodes else {}), **({"hosts": listed} if listed else {})}

    def rendered(self, revision: str | None) -> list[dict[str, Any]] | None:
        """The manifests `revision` renders, which are the Deployment's alone, or
        `None` where the repository has no such revision. With no revision, the
        one the application was last synced to, which is what its target
        revision stands for here."""
        if revision is None:
            revision = self.history[-1].revision if self.history else None

        containers = None if revision is None else self._renderings.get(revision)

        if containers is None:
            return None
        if not containers:
            return []

        return [{**_a_deployment(self.name, self.namespace),
                 "spec": {"selector": _selecting(self.name),
                          "template": {"metadata": _labelled(self.name),
                                       "spec": _as_containers(containers)}}}]

    def _replica_set_node(self, name: str) -> dict[str, Any]:
        return _a_node(_APPS_GROUP, _APPS_VERSION, REPLICA_SET, self.namespace, name)

    def _what_runs_at(self, revision: str) -> Sequence[Container]:
        containers = self._renderings.get(revision)

        if not containers:
            raise AssertionError(
                f"Expected the containers [{revision}] renders, which [{self.name}] is to "
                f"run, and the renderings staged are {self._renderings}."
            )

        return containers


def as_source(source: Source | None) -> dict[str, str]:
    """A source as Argo CD serves one, which for none is an empty `repoURL`."""
    if source is None:
        return {"repoURL": ""}

    return {
        "repoURL": source.repo_url,
        **({} if source.path is None else {"path": source.path}),
        **({} if source.target_revision is None
           else {"targetRevision": source.target_revision})
    }


def as_initiator(by: str | None) -> dict[str, str]:
    """Who started a sync, which for nobody is an empty object."""
    return {"username": by} if by else {}


def as_moment(moment: datetime) -> str:
    """A moment as Kubernetes spells one, cut to the second."""
    return moment.astimezone(UTC).strftime(_MOMENT_FORMAT)


def _as_history(entry: Deployed) -> dict[str, Any]:
    return {
        "revision": entry.revision,
        "deployedAt": as_moment(entry.deployed_at),
        "id": entry.id,
        "source": as_source(entry.source),
        **({} if entry.started_at is None
           else {"deployStartedAt": as_moment(entry.started_at)}),
        "initiatedBy": as_initiator(entry.by)
    }


def _a_deployment(name: str, namespace: str) -> dict[str, Any]:
    return {"apiVersion": _APPS, "kind": DEPLOYMENT,
            "metadata": {"name": name, "namespace": namespace}}


def _selecting(name: str) -> dict[str, Any]:
    """The selector of the Deployment of the application `name`."""
    return {"matchLabels": {_NAME_LABEL: name}}


def _labelled(name: str) -> dict[str, Any]:
    """The pod template's metadata its Deployment selects it by."""
    return {"labels": {_NAME_LABEL: name}}


def _a_template(name: str, containers: Sequence[Container],
                node_selector: Mapping[str, str]) -> dict[str, Any]:
    """The pod template of the application `name`, on its Deployment or on a
    ReplicaSet of it."""
    return {"metadata": _labelled(name),
            "spec": {"nodeSelector": dict(node_selector), **_as_containers(containers)}}


def _as_containers(containers: Sequence[Container]) -> dict[str, Any]:
    serving = [{"name": one.name, "image": one.image} for one in containers if not one.init]
    before = [{"name": one.name, "image": one.image} for one in containers if one.init]

    return {_CONTAINERS: serving, **({_INIT_CONTAINERS: before} if before else {})}


def _a_node(group: str, version: str, kind: str, namespace: str, name: str) -> dict[str, Any]:
    """A node of the tree. Its `uid` is there because Argo CD takes a node
    without one as not found."""
    return {
        **({"group": group} if group else {}),
        "version": version,
        "kind": kind,
        "namespace": namespace,
        "name": name,
        "uid": str(uuid5(NAMESPACE_URL, f"{group}/{kind}/{namespace}/{name}"))
    }


def _known_to(schema: Mapping[str, Any] | None, patch: Any) -> Any:
    """`patch` with every field `schema` does not name dropped, as deep as the
    schema goes."""
    if schema is None or not isinstance(patch, Mapping):
        return patch

    return {field: _known_to(schema[field], value)
            for field, value in patch.items() if field in schema}


def _merged(target: Any, patch: Any) -> Any:
    """`patch` applied to `target` as RFC 7386 says: an object merges key by key,
    a `null` removes its key, and anything else replaces what was there."""
    if not isinstance(patch, Mapping):
        return patch

    result = dict(target) if isinstance(target, Mapping) else {}

    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        else:
            result[key] = _merged(result.get(key), value)

    return result
