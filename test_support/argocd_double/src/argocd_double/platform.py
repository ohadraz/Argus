"""What one Argo CD server holds, and what Argo CD does to it.

Two kinds of method. The reads, `patch_application`, `patch_resource`,
`run_action` and `roll_back` are what Argo CD does when it is asked over its API.
`hold`, `somebody_deployed`, `finished`, `goes_down` and `set_the_clock` are what
a case stages.

Argo CD's own behaviours, and where its source says so, read at v3.6.7:
- A request that names no project is refused as `permission denied` for an
  application the server does not hold, so that nobody learns whether it exists
  (`getAppEnforceRBAC`, server/application/application.go). It is never a 404.
- A live resource, read, patched or restarted, is found by group, kind, namespace
  and name together, and refused where the tree has no such node
  (`getAppLiveResource`, the same file).
- A rollback is refused while the application syncs itself, to an entry the
  history does not hold, and to an entry with no source (`Rollback`, the same
  file).
- A rollback is a sync like any other, and is refused while one is asked for and
  not finished (`SetAppOperation`, util/argo/argo.go). Accepting one sets
  `operation` and clears `status.operationState`, which is what it is answered
  with; the controller then runs it (`processRequestedAppOperation`,
  controller/appcontroller.go).
- A revision the repository does not have fails at the checkout, which is an
  internal error and so a 500 (`checkoutRevision`,
  reposerver/repository/repository.go).
- A run that lands records its history entry, and is then `Succeeded` with its
  `operation` cleared (`persistRevisionHistory`, controller/state.go, and
  `setOperationState`, controller/appcontroller.go).
- A restart stamps the pod template and is answered at once; Kubernetes replaces
  the pods after (resource_customizations/apps/Deployment/actions/restart).

A rollback's run and a restart's rollout are held until `finished()`, which only
the case says. `rollouts_land_at_once=True` is for a caller whose wait for new
pods is real time no test may spend.

Left out on purpose: a run that fails or is terminated, a patch of a ReplicaSet,
and every patch type and resource action but the ones Argus sends. Each is refused
where a request asks for it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Final

from argocd_double.application import (
    ARGO_CD_S_NAMESPACE,
    DEPLOYMENT,
    REPLICA_SET,
    Application,
    Host,
    Source,
    as_initiator,
    as_moment,
    as_source,
)

# The type each route takes a merge patch under, and the types the application
# route reads as a JSON patch, which a merge patch is not.
_APPLICATION_MERGE_PATCH: Final = "merge"
_APPLICATION_JSON_PATCHES: Final = ("json", "")
_RESOURCE_MERGE_PATCH: Final = "application/merge-patch+json"

_RESTART: Final = "restart"
_RESTARTED_AT: Final = "kubectl.kubernetes.io/restartedAt"

_RUNNING: Final = "Running"
_SUCCEEDED: Final = "Succeeded"
_SYNCED_MESSAGE: Final = "successfully synced (all tasks run)"

# gRPC's codes, as a refusal carries them, and the HTTP status the gateway
# answers each as.
_UNKNOWN: Final = 2
_INVALID_ARGUMENT: Final = 3
_PERMISSION_DENIED: Final = 7
_FAILED_PRECONDITION: Final = 9
_INTERNAL: Final = 13
_STATUS_OF: Final = {
    _UNKNOWN: 500,
    _INVALID_ARGUMENT: 400,
    _PERMISSION_DENIED: 403,
    _FAILED_PRECONDITION: 400,
    _INTERNAL: 500
}


class Write(StrEnum):
    """The kinds of write the server takes."""

    APPLICATION_PATCH = "application patch"
    RESOURCE_PATCH = "resource patch"
    ROLLBACK = "rollback"
    RESOURCE_ACTION = "resource action"


@dataclass(frozen=True)
class WriteTaken:
    """One write the server was asked for and did not refuse: the patch sent, the
    history entry returned to, or the action run."""

    kind: Write
    application: str
    asked: Any


@dataclass(frozen=True)
class Selected:
    """The four things a live resource is found by."""

    group: str
    kind: str
    namespace: str
    name: str


class Refused(Exception):
    """A request Argo CD refuses: what it says, the gRPC code it refuses with and
    the HTTP status that code is answered as."""

    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = _STATUS_OF[code]


class HeldByArgoCd:
    """One server's applications, the cluster's nodes, and every write taken.

    `signed_in_as` is the account writes arrive under, `None` where the server
    records nobody. `now` is the server's clock, which stands still until a case
    moves it.
    """

    def __init__(self,
                 *applications: Application,
                 signed_in_as: str | None,
                 now: datetime,
                 hosts: Sequence[Host] = (),
                 rollouts_land_at_once: bool = False) -> None:
        self.writes: list[WriteTaken] = []
        self._applications = {held.name: held for held in applications}
        self._signed_in_as = signed_in_as
        self._now = now
        self._hosts = list(hosts)
        self._rollouts_land_at_once = rollouts_land_at_once
        self._restarting: dict[str, datetime] = {}
        self._is_down = False

    @property
    def now(self) -> datetime:
        return self._now

    @property
    def is_down(self) -> bool:
        return self._is_down

    def set_the_clock(self, now: datetime) -> None:
        """The server's time from here on."""
        self._now = now

    def goes_down(self) -> None:
        """From here on every request is a 503, as a gateway answers for a server
        that is not serving."""
        self._is_down = True

    def hold(self, application: Application, *hosts: Host) -> None:
        """`application`, and nodes its pods may run on beside those held."""
        self._applications[application.name] = application
        self._hosts.extend(hosts)

    def written(self, kind: Write) -> list[Any]:
        """What each write of `kind` the server took asked for, in order."""
        return [write.asked for write in self.writes if write.kind is kind]

    def application(self, name: str) -> Application:
        """The application of that name, refused as Argo CD refuses one it does
        not hold."""
        if name not in self._applications:
            raise Refused("permission denied", _PERMISSION_DENIED)

        return self._applications[name]

    def somebody_deployed(self, name: str, revision: str, *, at: datetime, by: str) -> None:
        """`revision` synced by somebody and landed at `at`.

        Refused where the server would not have run it: while the application
        syncs itself, or while another sync is not finished - since the case
        would then be about a server that cannot exist.
        """
        held = self.application(name)

        if held.syncs_itself or held.operation is not None:
            raise AssertionError(
                f"Expected [{name}] neither syncing itself nor in the middle of a sync for "
                f"[{by}] to deploy to it, got syncing itself [{held.syncs_itself}] and the "
                f"sync [{held.operation}]."
            )

        sync = _a_sync(revision, held.history[-1].source, by)
        _land(held, sync, started_at=at, at=at)

    def finished(self) -> None:
        """Everything accepted and not yet done, done: each rollback's run landed
        and each restarted application's pods replaced."""
        for held in self._applications.values():
            if held.operation is not None:
                _land(held, held.operation, started_at=self._now, at=self._now)

        for name, at in self._restarting.items():
            self._applications[name].replace_pods(at)

        self._restarting = {}

    def tree(self, name: str) -> dict[str, Any]:
        return self.application(name).tree(self._hosts)

    def manifests(self, name: str, revision: str | None) -> list[dict[str, Any]]:
        """What `revision` renders the application as: its target revision where
        none is asked for."""
        rendered = self.application(name).rendered(revision)

        if rendered is None:
            raise Refused(f"Failed to checkout revision {revision}", _INTERNAL)

        return rendered

    def live(self, name: str, selected: Selected) -> dict[str, Any]:
        """The live manifest of the resource selected."""
        held = self._holding(name, selected)

        if selected.kind == REPLICA_SET:
            return held.live_replica_set(selected.name)

        return held.live(selected.kind)

    def patch_application(self, name: str, patch_type: str, patch: Any) -> dict[str, Any]:
        """A patch of the application, answered with the application patched."""
        held = self.application(name)

        if patch_type in _APPLICATION_JSON_PATCHES:
            raise Refused("error decoding json patch", _UNKNOWN)
        if patch_type != _APPLICATION_MERGE_PATCH:
            raise Refused(f"Patch type '{patch_type}' is not supported", _INVALID_ARGUMENT)

        held.patch(patch)
        self.writes.append(WriteTaken(Write.APPLICATION_PATCH, name, patch))

        return held.served()

    def patch_resource(self, name: str, selected: Selected, patch_type: str,
                       patch: Any) -> dict[str, Any]:
        """A patch of the live resource selected, answered with it patched. A
        type Kubernetes does not know it refuses with a 415, which Argo CD has no
        code for and answers as a 500 (`kubeErrToGRPC`, util/grpc/errors.go)."""
        held = self._holding(name, selected)

        if patch_type != _RESOURCE_MERGE_PATCH:
            raise Refused(f"error patching resource: patch type [{patch_type}] is not one "
                          f"this double applies", _UNKNOWN)
        if selected.kind == REPLICA_SET:
            raise Refused("error patching resource: a ReplicaSet is not one this double "
                          "patches", _UNKNOWN)

        held.patch_live(selected.kind, patch)
        self.writes.append(WriteTaken(Write.RESOURCE_PATCH, name, patch))

        return held.live(selected.kind)

    def run_action(self, name: str, selected: Selected, action: str) -> None:
        """The built-in restart of a Deployment, and no other action."""
        held = self._holding(name, selected)

        if selected.kind != DEPLOYMENT or action != _RESTART:
            raise Refused(f"error getting Lua resource action: [{action}] of a "
                          f"[{selected.kind}] is not one this double runs", _UNKNOWN)

        held.patch_live(DEPLOYMENT, {"spec": {"template": {"metadata": {
            "annotations": {_RESTARTED_AT: as_moment(self._now)}
        }}}})
        self.writes.append(WriteTaken(Write.RESOURCE_ACTION, name, action))

        if self._rollouts_land_at_once:
            held.replace_pods(self._now)
        else:
            self._restarting[name] = self._now

    def roll_back(self, name: str, history_id: int) -> dict[str, Any]:
        """A sync to the entry's revision, accepted and answered with the
        application as it then stands, and run from there on."""
        held = self.application(name)

        if held.syncs_itself:
            raise Refused("rollback cannot be initiated when auto-sync is enabled",
                          _FAILED_PRECONDITION)

        entry = next((entry for entry in held.history if entry.id == history_id), None)

        if entry is None:
            raise Refused(f"application {ARGO_CD_S_NAMESPACE}/{name} does not have "
                          f"deployment with id {history_id}", _INVALID_ARGUMENT)
        if entry.source is None:
            raise Refused("cannot rollback to revision deployed with Argo CD v0.11 or lower. "
                          "sync to revision instead.", _FAILED_PRECONDITION)
        if held.operation is not None:
            raise Refused("another operation is already in progress", _FAILED_PRECONDITION)

        held.operation = _a_sync(entry.revision, entry.source, self._signed_in_as)
        held.operation_state = None
        answered = held.served()
        held.operation_state = {"operation": held.operation, "phase": _RUNNING,
                                "startedAt": as_moment(self._now)}
        self.writes.append(WriteTaken(Write.ROLLBACK, name, history_id))

        return answered

    def _holding(self, name: str, selected: Selected) -> Application:
        """The application of that name, refused where its tree has no node of all
        four things selected."""
        held = self.application(name)

        for node in held.tree(self._hosts).get("nodes", []):
            if selected == Selected(group=node.get("group", ""), kind=node["kind"],
                                    namespace=node["namespace"], name=node["name"]):
                return held

        raise Refused(f"{selected.kind} {selected.group} {selected.name} not found as part "
                      f"of application {name}", _INVALID_ARGUMENT)


def _a_sync(revision: str, source: Source | None, by: str | None) -> dict[str, Any]:
    return {
        "sync": {"revision": revision, "syncStrategy": {"apply": {}},
                 "source": as_source(source)},
        "initiatedBy": as_initiator(by),
        "retry": {}
    }


def _land(held: Application, operation: Mapping[str, Any], *,
          started_at: datetime, at: datetime) -> None:
    """`operation` run to its end: its entry recorded, its run succeeded and the
    request for it cleared."""
    sync = operation["sync"]
    held.record(sync["revision"], source=_the_source_in(sync["source"]),
                by=operation["initiatedBy"].get("username"),
                started_at=started_at, deployed_at=at)
    held.operation = None
    held.operation_state = {
        "operation": operation,
        "phase": _SUCCEEDED,
        "message": _SYNCED_MESSAGE,
        "syncResult": {"revision": sync["revision"], "source": sync["source"]},
        "startedAt": as_moment(started_at),
        "finishedAt": as_moment(at)
    }


def _the_source_in(served: Mapping[str, str]) -> Source | None:
    if not served["repoURL"]:
        return None

    return Source(repo_url=served["repoURL"], path=served.get("path"),
                  target_revision=served.get("targetRevision"))
