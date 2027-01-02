"""What an Argo CD server answers, as much of it as is read here.

A model per question rather than one of an application or a Deployment, so that
two reads of one answer fail apart: a history out of shape is no reason the sync
switch cannot be read. Each names the fields its question is answered from, by
Argo CD's own names or Kubernetes' where the answer is a manifest, and any other
field is ignored.

Read from Argo CD's own types at v3.6.7 (pkg/apis/application/v1alpha1/types.go)
and Kubernetes' (apps/v1, autoscaling/v2), which say how an absent field is to be
taken. A required field is one the vendor always sends, or one whose absence
leaves the question with no answer. `X | None` is a field left out where it is
empty, and a null there is the same nothing. A list with a default is left out
where it is empty and never sent as a null, so a null is refused: nothing
deployed is not a thing to believe of an answer that does not say so.

No union but `X | None`, and no mapping keyed by anything but `str`, so that
`core.where_out_of_shape` names each place by the vendor's names alone.

Declarations only. What an answer comes to, in Argus's values, is `client`'s.
"""

from __future__ import annotations

from typing import Final

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StrictBool

# Argo CD's own wire vocabulary for an application's sync policy. Named once rather
# than spelled at each lookup: they are another project's field names, and a typo in
# one is a silent `None` rather than an error.
SPEC: Final = "spec"
SYNC_POLICY: Final = "syncPolicy"
AUTOMATED: Final = "automated"
# The switch Argo CD 3.1 put inside `automated`, so that automated sync can be
# turned off while what it was configured to do - `prune`, `selfHeal` - is kept.
# Absent means on.
ENABLED: Final = "enabled"

# An application's recorded deployments.
_STATUS: Final = "status"
_HISTORY: Final = "history"
_HISTORY_ID: Final = "id"
_REVISION: Final = "revision"
# Argo CD always sets `deployedAt`; `deployStartedAt` is a pointer in its own type
# and may be absent. A deploy is "at" the moment it landed.
_DEPLOYED_AT: Final = "deployedAt"
_SOURCE: Final = "source"
_REPO_URL: Final = "repoURL"
_PATH: Final = "path"
_INITIATED_BY: Final = "initiatedBy"
_USERNAME: Final = "username"

# An application's syncs: the one asked and not yet finished, at the top level,
# and the last one the controller ran, under `status`. A rollback is a sync, of
# the history entry's revision.
_OPERATION: Final = "operation"
_OPERATION_STATE: Final = "operationState"
_SYNC: Final = "sync"
_STARTED_AT: Final = "startedAt"
_PHASE: Final = "phase"
_MESSAGE: Final = "message"

# The resource route's wrapper: the manifest arrives as *text*, and the caller
# parses it.
_MANIFEST: Final = "manifest"
# The manifests route's `ManifestResponse`: every manifest the revision renders,
# each as text, as the resource route carries its one.
_MANIFESTS: Final = "manifests"
# Where a manifest names itself.
_METADATA_NAME: Final = "name"
# A pod template's containers, the ones serving and the ones run before them, and
# what each is started from.
_CONTAINERS: Final = "containers"
_INIT_CONTAINERS: Final = "initContainers"
_CONTAINER_NAME: Final = "name"
_IMAGE: Final = "image"

# Where an object carries what anybody wrote about it, in Kubernetes' own words,
# and the two keys Argus marks a change of its own with. On the object's own
# metadata and never on a pod template's, which would roll every pod. `argus`
# is a valid prefix for a key: a DNS subdomain may be a single label.
METADATA: Final = "metadata"
ANNOTATIONS: Final = "annotations"
ACTION_ANNOTATION: Final = "argus/action"
WRITTEN_AT_ANNOTATION: Final = "argus/written-at"

# Kubernetes' vocabulary for the parts of a Deployment and an autoscaler read here.
REPLICAS: Final = "replicas"
_UPDATED_REPLICAS: Final = "updatedReplicas"
_UNAVAILABLE_REPLICAS: Final = "unavailableReplicas"
_GENERATION: Final = "generation"
_OBSERVED_GENERATION: Final = "observedGeneration"
_PAUSED: Final = "paused"
MIN_REPLICAS: Final = "minReplicas"
_MAX_REPLICAS: Final = "maxReplicas"
_SCALE_TARGET: Final = "scaleTargetRef"
# A Deployment's `status.conditions`, where the platform says it cannot finish.
# Read by type and status only: the reason is an explanation for a person.
_CONDITIONS: Final = "conditions"
_CONDITION_TYPE: Final = "type"
_CONDITION_STATUS: Final = "status"
# Where a Deployment's pod template keeps its node selector.
TEMPLATE: Final = "template"
NODE_SELECTOR: Final = "nodeSelector"
# The node label NVIDIA's GPU Feature Discovery publishes a card's product under,
# and so the label a Deployment is held to one card by.
ACCELERATOR_LABEL: Final = "nvidia.com/gpu.product"
# Where a pod template says when its pods were last asked to restart: the one thing
# the platform's restart action writes, and `kubectl rollout restart`.
RESTARTED_AT_ANNOTATION: Final = "kubectl.kubernetes.io/restartedAt"
# The label Kubernetes adds to a ReplicaSet's template, to tell its pods from
# another's: the one thing in it that its Deployment's never said.
LABELS: Final = "labels"
TEMPLATE_HASH_LABEL: Final = "pod-template-hash"

# The resource tree.
_NODES: Final = "nodes"
# A resource's kind, by the group, the version and the name Kubernetes gives it. What a
# request selects a resource by says the same.
GROUP: Final = "group"
VERSION: Final = "version"
KIND: Final = "kind"
_NAME: Final = "name"
NAMESPACE: Final = "namespace"
_CREATED_AT: Final = "createdAt"
# What owns a node: a pod's ReplicaSet, and a ReplicaSet's Deployment.
_PARENTS: Final = "parentRefs"
# Where the tree says what a pod is running on. The node is one of a Pod's info
# items, under `Node`; the nodes themselves are listed under `hosts`, each with the
# labels the platform is configured to report (`application.allowedNodeLabels`).
_INFO: Final = "info"
_INFO_NAME: Final = "name"
_INFO_VALUE: Final = "value"
_HOSTS: Final = "hosts"
_HOST_NAME: Final = "name"
_HOST_LABELS: Final = "labels"


class ServedShape(BaseModel):
    """A slice of one answer: the fields read here and nothing else.

    What an answer held is never quoted by the error it is refused with, which a
    caller logs with its traceback: a manifest may carry a secret."""

    model_config = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)


# ---------------------------------------------------------------------------
# The application: its history
# ---------------------------------------------------------------------------


class Initiator(ServedShape):
    """Who a sync was asked for by. An empty object where nobody is named, and
    the platform's own sync names nobody."""

    username: str | None = Field(default=None, alias=_USERNAME)


class SourceAddress(ServedShape):
    """A source, for where it is. Argo CD writes one it does not know with an
    empty address."""

    repo_url: str | None = Field(default=None, alias=_REPO_URL)
    path: str | None = Field(default=None, alias=_PATH)


class Landed(ServedShape):
    """What every reader of an entry asks of it: what landed, when, and who
    started it. An entry of several sources has no `revision` of its own, and is
    one this adapter cannot read."""

    revision: str = Field(alias=_REVISION)
    deployed_at: str = Field(alias=_DEPLOYED_AT)
    initiated_by: Initiator | None = Field(default=None, alias=_INITIATED_BY)


class LandedFrom(Landed):
    """An entry as a reader of the history is told it: its source, for where it
    came from, and the same source whole, every field kept as it came, since two
    entries are compared by all of it."""

    came_from: SourceAddress | None = Field(default=None, alias=_SOURCE)
    source: dict[str, JsonValue] | None = Field(default=None, alias=_SOURCE)


class NumberedEntry(Landed):
    """An entry as a rollback's choreography reads it: its number, and its source
    whole, every field kept as it came, since two are compared by all of it."""

    id: int = Field(alias=_HISTORY_ID)
    source: dict[str, JsonValue] | None = Field(default=None, alias=_SOURCE)


class HistoryStatus[E: Landed](ServedShape):
    """An application's status, for its history - left out where it has none."""

    history: list[E] = Field(default_factory=list, alias=_HISTORY)


class DeployedApplication[E: Landed](ServedShape):
    """An application, for every deployment recorded of it, each read as `E`."""

    status: HistoryStatus[E] = Field(default_factory=HistoryStatus[E], alias=_STATUS)


# ---------------------------------------------------------------------------
# The application: its syncs, its sync switch
# ---------------------------------------------------------------------------


class AppliedSync(ServedShape):
    """What a sync is to: the revision, and the source it names whole. An
    ordinary sync names none, and applies what the application declares."""

    revision: str | None = Field(default=None, alias=_REVISION)
    source: dict[str, JsonValue] | None = Field(default=None, alias=_SOURCE)


class AskedOperation(ServedShape):
    """One sync as it was asked for."""

    sync: AppliedSync | None = Field(default=None, alias=_SYNC)
    initiated_by: Initiator | None = Field(default=None, alias=_INITIATED_BY)


class OperationRun(ServedShape):
    """A sync the controller started. Its moment stays text, parsed where it is
    read, and its phase the controller's own word."""

    operation: AskedOperation = Field(alias=_OPERATION)
    phase: str = Field(alias=_PHASE)
    message: str | None = Field(default=None, alias=_MESSAGE)
    started_at: str = Field(alias=_STARTED_AT)


class SyncStatus(ServedShape):
    """An application's status, for the last sync the controller ran."""

    operation_state: OperationRun | None = Field(default=None, alias=_OPERATION_STATE)


class SyncedApplication(ServedShape):
    """An application, for the sync asked of it and the last one run."""

    operation: AskedOperation | None = Field(default=None, alias=_OPERATION)
    status: SyncStatus | None = Field(default=None, alias=_STATUS)


class AutomatedSync(ServedShape):
    """The policy of syncing itself: its presence is the policy, and `enabled`
    the switch in it. A true boolean or nothing - a word read as off would leave
    a server that is syncing taken for one that is not."""

    enabled: StrictBool | None = Field(default=None, alias=ENABLED)


class SyncPolicy(ServedShape):
    """An application's sync policy, for whether it syncs itself."""

    automated: AutomatedSync | None = Field(default=None, alias=AUTOMATED)


class PolicySpec(ServedShape):
    """An application's spec, for its sync policy."""

    sync_policy: SyncPolicy | None = Field(default=None, alias=SYNC_POLICY)


class ReconciledApplication(ServedShape):
    """An application, for whether the platform reconciles it on its own."""

    spec: PolicySpec = Field(default_factory=PolicySpec, alias=SPEC)


# ---------------------------------------------------------------------------
# Any object: Argus's mark on it
# ---------------------------------------------------------------------------


class MarkAnnotations(ServedShape):
    """An object's annotations, for Argus's two. The moment is whatever is there:
    one that is not a time leaves the mark naming its action all the same."""

    action: str | None = Field(default=None, alias=ACTION_ANNOTATION)
    written_at: JsonValue = Field(default=None, alias=WRITTEN_AT_ANNOTATION)


class MarkMetadata(ServedShape):
    """An object's own metadata, for its annotations."""

    annotations: MarkAnnotations | None = Field(default=None, alias=ANNOTATIONS)


class MarkableObject(ServedShape):
    """An application, a Deployment or an autoscaler, for the mark on it."""

    metadata: MarkMetadata | None = Field(default=None, alias=METADATA)


# ---------------------------------------------------------------------------
# The live Deployment, the live autoscaler, and what a revision renders
# ---------------------------------------------------------------------------


class ManifestAnswer(ServedShape):
    """The resource route's answer: one live manifest, as text."""

    manifest: str = Field(alias=_MANIFEST)


class SizeSpec(ServedShape):
    """A Deployment's spec, for the count it asks for. Kubernetes fills the count
    in where whoever declared it did not."""

    replicas: int = Field(ge=0, alias=REPLICAS)
    paused: StrictBool | None = Field(default=None, alias=_PAUSED)


class GenerationMetadata(ServedShape):
    """A Deployment's metadata, for its generation: the number Kubernetes raises
    each time the spec is changed."""

    generation: int | None = Field(default=None, alias=_GENERATION)


class SizedDeployment(ServedShape):
    """A Deployment, for how far its rollout has got. Its status is kept as it
    came, because an empty one may be read apart from one that says anything - which
    is read as `RolloutStatus`."""

    metadata: GenerationMetadata | None = Field(default=None, alias=METADATA)
    spec: SizeSpec = Field(alias=SPEC)
    status: dict[str, JsonValue] = Field(default_factory=dict, alias=_STATUS)


class Condition(ServedShape):
    """One thing Kubernetes says of a Deployment, and whether it holds."""

    type: str | None = Field(default=None, alias=_CONDITION_TYPE)
    status: str | None = Field(default=None, alias=_CONDITION_STATUS)


class RolloutStatus(ServedShape):
    """A Deployment's status, for its counts, its conditions and the generation
    they are of. Kubernetes writes no number that is zero, so one left out is zero:
    a count, and the generation of a Deployment it has yet to look at."""

    observed_generation: int = Field(default=0, ge=0, alias=_OBSERVED_GENERATION)
    replicas: int = Field(default=0, ge=0, alias=REPLICAS)
    updated_replicas: int = Field(default=0, ge=0, alias=_UPDATED_REPLICAS)
    unavailable_replicas: int = Field(default=0, ge=0, alias=_UNAVAILABLE_REPLICAS)
    conditions: list[Condition] = Field(default_factory=list, alias=_CONDITIONS)


class RestartAnnotation(ServedShape):
    """A pod template's annotations, for when it was last restarted."""

    restarted_at: JsonValue = Field(default=None, alias=RESTARTED_AT_ANNOTATION)


class RestartMetadata(ServedShape):
    """A pod template's metadata, for its annotations."""

    annotations: RestartAnnotation | None = Field(default=None, alias=ANNOTATIONS)


class RestartedTemplate(ServedShape):
    """A pod template, for whether its pods were asked to restart."""

    metadata: RestartMetadata | None = Field(default=None, alias=METADATA)


class TemplatedSpec(ServedShape):
    """A Deployment's or a ReplicaSet's spec, for its pod template: the restart it
    was given, and the same template whole, every field kept as it came, since two
    are compared by all of it."""

    restarted: RestartedTemplate = Field(alias=TEMPLATE)
    template: dict[str, JsonValue] = Field(alias=TEMPLATE)


class TemplatedDeployment(MarkableObject):
    """A Deployment, for what its pods are made from and what says they may have
    been made again as they were: a restart, or a write of Argus's."""

    spec: TemplatedSpec = Field(alias=SPEC)


class CountedPods(ServedShape):
    """A ReplicaSet's status, for how many pods it has. One that is going is not
    counted, though the tree lists it still."""

    replicas: int = Field(default=0, ge=0, alias=REPLICAS)


class TemplatedReplicaSet(ServedShape):
    """A ReplicaSet, for what its pods are made from and how many there are."""

    spec: TemplatedSpec = Field(alias=SPEC)
    status: CountedPods = Field(default_factory=CountedPods, alias=_STATUS)


class CardLabel(ServedShape):
    """A node's labels or a node selector, for the card."""

    card: str | None = Field(default=None, alias=ACCELERATOR_LABEL)


class PinnedPodSpec(ServedShape):
    """A pod template's spec, for its node selector."""

    node_selector: CardLabel | None = Field(default=None, alias=NODE_SELECTOR)


class PinnedTemplate(ServedShape):
    """A Deployment's pod template, for its node selector."""

    spec: PinnedPodSpec | None = Field(default=None, alias=SPEC)


class PinnedSpec(ServedShape):
    """A Deployment's spec, for its pod template's node selector."""

    template: PinnedTemplate | None = Field(default=None, alias=TEMPLATE)


class PinnedDeployment(ServedShape):
    """A Deployment, for the card its pods are held to."""

    spec: PinnedSpec = Field(alias=SPEC)


class ServedContainer(ServedShape):
    """One container: what it is called and what it starts."""

    name: str = Field(alias=_CONTAINER_NAME)
    image: str = Field(alias=_IMAGE)


class StartedPodSpec(ServedShape):
    """A pod template's spec, for what it starts. A Deployment always lists its
    containers, and lists init containers only where it has any."""

    init_containers: list[ServedContainer] | None = Field(default=None, alias=_INIT_CONTAINERS)
    containers: list[ServedContainer] = Field(alias=_CONTAINERS)


class StartedTemplate(ServedShape):
    """A Deployment's pod template, for what it starts."""

    spec: StartedPodSpec = Field(alias=SPEC)


class StartedSpec(ServedShape):
    """A Deployment's spec, for what its pods start."""

    template: StartedTemplate = Field(alias=TEMPLATE)


class StartedDeployment(ServedShape):
    """A Deployment, live or rendered, for the images its pods start."""

    spec: StartedSpec = Field(alias=SPEC)


class BoundsSpec(ServedShape):
    """An autoscaler's spec, for its two bounds. Kubernetes fills the floor in
    where whoever declared it did not."""

    min_replicas: int = Field(alias=MIN_REPLICAS)
    max_replicas: int = Field(alias=_MAX_REPLICAS)


class ScaleTarget(ServedShape):
    """What an autoscaler sizes, by kind and name. Kubernetes requires both, and looks for
    it in the autoscaler's own namespace."""

    kind: str = Field(alias=KIND)
    name: str = Field(alias=_METADATA_NAME)


class TargetSpec(ServedShape):
    """An autoscaler's spec, for what it sizes."""

    target: ScaleTarget = Field(alias=_SCALE_TARGET)


class TargetedAutoscaler(ServedShape):
    """An autoscaler, for what it sizes."""

    spec: TargetSpec = Field(alias=SPEC)


class BoundedAutoscaler(ServedShape):
    """An autoscaler, for its bounds."""

    spec: BoundsSpec = Field(alias=SPEC)


class ManifestsAnswer(ServedShape):
    """The manifests route's answer: each manifest rendered, as text. One that
    renders none leaves the list out, and has no Deployment to read."""

    manifests: list[str] = Field(alias=_MANIFESTS)


class RenderedMetadata(ServedShape):
    """A rendered manifest's metadata, for its name."""

    name: JsonValue = Field(default=None, alias=_METADATA_NAME)


class RenderedManifest(ServedShape):
    """A manifest as the repository renders it, for which object it is.

    Compared and never checked: nothing has held it to Kubernetes' types yet, so
    a chart may name an object `123`, and one that is not the application's own
    Deployment is no reason not to read the one that is.
    """

    kind: JsonValue = Field(default=None, alias=KIND)
    metadata: RenderedMetadata | None = Field(default=None, alias=METADATA)


# ---------------------------------------------------------------------------
# The resource tree
# ---------------------------------------------------------------------------


class Tree(ServedShape):
    """What an application is made of, each node read only once it is found to be
    of the kind asked about."""

    nodes: list[dict[str, JsonValue]] = Field(default_factory=list, alias=_NODES)


class ListedHost(ServedShape):
    """A node the application's pods run on, and the labels reported of it."""

    name: str = Field(alias=_HOST_NAME)
    labels: CardLabel | None = Field(default=None, alias=_HOST_LABELS)


class PlacedTree(Tree):
    """The tree, with the nodes its pods run on."""

    hosts: list[ListedHost] | None = Field(default=None, alias=_HOSTS)


class NamedNode(ServedShape):
    """A node of the tree, for its name."""

    name: str = Field(alias=_NAME)


class AddressedNode(NamedNode):
    """A node of the tree, for everything a request finds it by."""

    namespace: str = Field(alias=NAMESPACE)


class ParentNode(NamedNode):
    """What owns a node, as the node names it. One of the cluster's own is in no
    namespace."""

    kind: str = Field(alias=KIND)
    namespace: str | None = Field(default=None, alias=NAMESPACE)


class OwnedNode(AddressedNode):
    """A node of the tree, for what owns it. One nothing owns leaves the list
    out."""

    parents: list[ParentNode] = Field(default_factory=list, alias=_PARENTS)


class PodNode(ServedShape):
    """A pod, for when it was created."""

    name: str | None = Field(default=None, alias=_NAME)
    created_at: str | None = Field(default=None, alias=_CREATED_AT)


class InfoItem(ServedShape):
    """One thing the platform says of a node beyond its identity."""

    name: str | None = Field(default=None, alias=_INFO_NAME)
    value: str | None = Field(default=None, alias=_INFO_VALUE)


class PlacedPodNode(PodNode):
    """A pod, for where it runs as well. One waiting for a node still has its
    `Node` item, with no value."""

    info: list[InfoItem] | None = Field(default=None, alias=_INFO)
