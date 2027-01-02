"""Which kind an action or a recorded change is, and what a caller holding one of them asks
of its kind.

One of each kind is held here, since a kind holds nothing of an incident's. A flag's is
built again where a deployment says how long its services hold their flags.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Final, assert_never

from core import Now, utc_now
from mitigation_contract import (
    AcceleratorPinUndo,
    AutoscalerUndo,
    ChangeFound,
    DeploymentRollbackUndo,
    DiscardCacheEntries,
    FlagUndo,
    PinAutoscaler,
    PinToAccelerator,
    Planned,
    ReplicaUndo,
    RestartService,
    RevertFeatureFlag,
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
)

from mitigation.actions import Action, UndoAttempt
from mitigation.arriving import HasArrived
from mitigation.kinds.cache_store import DiscardCacheEntriesKind
from mitigation.kinds.deployment_platform import (
    PinAutoscalerKind,
    PinToAcceleratorKind,
    RestartServiceKind,
    RollBackDeploymentKind,
    ScaleOutKind,
)
from mitigation.kinds.flag_provider import RevertFeatureFlagKind
from mitigation.kinds.kind import ActionKind, KindOf, Performed, UndoableKind, UndoingKindOf
from mitigation.tier_ports import PerformingWrites, PuttingBack, RolloutReader

# One of each: a kind holds nothing of an action, so every action of a kind is taken
# by the same instance. A deployment whose service holds its flags has one more
# (`kind_of_where_a_flag_takes`).
_REVERT_FEATURE_FLAG: Final = RevertFeatureFlagKind()
_RESTART_SERVICE: Final = RestartServiceKind()
_ROLL_BACK_DEPLOYMENT: Final = RollBackDeploymentKind()
_SCALE_OUT: Final = ScaleOutKind()
_PIN_AUTOSCALER: Final = PinAutoscalerKind()
_DISCARD_CACHE_ENTRIES: Final = DiscardCacheEntriesKind()
_PIN_TO_ACCELERATOR: Final = PinToAcceleratorKind()


def kind_of(action: Action) -> ActionKind[Any, Any]:
    """The kind that takes `action`.

    A `match` rather than a table, with `assert_never` on the remaining branch,
    so that a further kind of action is a type error here rather than an action
    performed by falling through to whichever branch happened to be last.
    """
    match action:
        case RevertFeatureFlag():
            return _REVERT_FEATURE_FLAG
        case RestartService():
            return _RESTART_SERVICE
        case RollBackDeployment():
            return _ROLL_BACK_DEPLOYMENT
        case ScaleOut():
            return _SCALE_OUT
        case PinAutoscaler():
            return _PIN_AUTOSCALER
        case PinToAccelerator():
            return _PIN_TO_ACCELERATOR
        case DiscardCacheEntries():
            return _DISCARD_CACHE_ENTRIES
        case _:
            assert_never(action)


def kind_of_where_a_flag_takes(takes: timedelta, *, now: Now = utc_now) -> KindOf:
    """`kind_of`, for a deployment whose service has a flag in force `takes` after it is
    written: the flag's kind waits that long, and every other is `kind_of`'s own."""
    a_flag_held = RevertFeatureFlagKind(takes, now)

    return lambda action, /: (a_flag_held if isinstance(action, RevertFeatureFlag)
                              else kind_of(action))


def undoing_kind_where_a_flag_takes(takes: timedelta, *, now: Now = utc_now) -> UndoingKindOf:
    """`kind_undoing`, for the same deployment: a flag put back is in force `takes` after
    it is written, and every other change's kind is `kind_undoing`'s own."""
    a_flag_held = RevertFeatureFlagKind(takes, now)

    return lambda descriptor, /: (a_flag_held if isinstance(descriptor, FlagUndo)
                                  else kind_undoing(descriptor))


def kind_planning(action: Action) -> UndoableKind[Any] | None:
    """The kind that plans `action`, or `None` for an action with nothing to
    plan.

    The kinds that leave a change behind are planned: the write compares
    the estate with the plan before it changes anything. A restart changes
    nothing that outlives it and a discard's figures are not Argus's to write
    back, so neither leaves the write anything to compare with - and the claim
    carries no plan rather than a plan of nothing. Exhaustive for `kind_of`'s
    reason.
    """
    match action:
        case RevertFeatureFlag():
            return _REVERT_FEATURE_FLAG
        case RollBackDeployment():
            return _ROLL_BACK_DEPLOYMENT
        case ScaleOut():
            return _SCALE_OUT
        case PinAutoscaler():
            return _PIN_AUTOSCALER
        case PinToAccelerator():
            return _PIN_TO_ACCELERATOR
        case RestartService() | DiscardCacheEntries():
            return None
        case _:
            assert_never(action)


def kind_undoing(descriptor: UndoDescriptor) -> UndoableKind[Any]:
    """The kind that puts the change `descriptor` records back.

    The tag decides it, and the tag alone. A rollback sent to something that
    writes flags would be an undo writing to the wrong system entirely - which
    is what a single untagged shape made possible, and what the union exists to
    prevent. `assert_never` on the remaining branch, for the reason `kind_of`
    has one.
    """
    match descriptor:
        case FlagUndo():
            return _REVERT_FEATURE_FLAG
        case DeploymentRollbackUndo():
            return _ROLL_BACK_DEPLOYMENT
        case ReplicaUndo():
            return _SCALE_OUT
        case AutoscalerUndo():
            return _PIN_AUTOSCALER
        case AcceleratorPinUndo():
            return _PIN_TO_ACCELERATOR
        case _:
            assert_never(descriptor)


def undo_change(undo_descriptor: UndoDescriptor, putting_back: PuttingBack) -> UndoAttempt:
    """Puts one recorded change back, where it is still Argus's to put back.

    The capability, on its own: one change, one answer. Which changes to undo,
    in what order, and where the answers are written down belong to whoever
    holds the records - a refuted action asks for its own, and a withdrawn
    incident asks for every change it made. Sequencing them here would put a
    coordinator inside the Mitigator, and a database behind it.

    Conditional, and that is the whole of why this is not a bare write.
    Somebody who has changed the flag since Argus set it changed it
    deliberately, and a restore that overwrote them would replace a decision
    with a state nobody chose - while claiming to be tidying up after itself.

    The state the descriptor records is what gets written, rather than the
    inverse of what the flag reads now: the descriptor is the record of what
    actually changed, and re-deriving it from a live reading would restore
    whatever happens to be true at the moment of the read.

    A failure is an answer and is not raised. An unwind runs over every change an
    incident made, and one flag nobody can read must not stop the others being put
    back. A write tier that was not there raises `WriteTierUnreachable`: it is
    Argus's own, no other change could be put back either, and a later try of the
    run puts back what is still owed. A lost run raises too.

    Which kind of change this is decides everything the kind then does, and the
    tag is what decides it - see `kind_undoing`. Every kind is handed the same
    `PuttingBack` and asks it through its own row, so a further kind of change is
    a kind here and nothing more on whoever puts one back.
    """
    return kind_undoing(undo_descriptor).undo(undo_descriptor, putting_back)


def still_argus_s(planned: Planned[Any] | None,
                  descriptor: UndoDescriptor,
                  *,
                  writes: PerformingWrites,
                  undoing_kinds: UndoingKindOf = kind_undoing) -> ChangeFound:
    """Whether the change `descriptor` records, made from `planned`, is still as
    Argus left it - asked of the write tier by the kind that made it.

    What a walk resumed after the worker that made the change died asks before
    it watches it. The resumed walk holds the claim's plan and the row's way
    back, and nothing saying which kind made the change but the way back
    itself - so the change finds its kind, as it does to be put back. A claim
    that kept no plan is still asked of by every kind that reads the change
    alone; only a flag's read needs the plan. Writes nothing.
    """
    return undoing_kinds(descriptor).still_argus_s(planned, descriptor, writes)


def performed_as_recorded(action: Action,
                          descriptor: UndoDescriptor,
                          *,
                          undoing_kinds: UndoingKindOf = kind_undoing) -> Performed:
    """The change `descriptor` records, as the write that made it said it: the
    kind's words for it and the way back.

    What a walk resumed after the worker that made the change died holds of it
    is the action and the row's way back, and a change watched or put back by a
    walk that did not make it is said as the walk that made it said it - so the
    words are the kind's that made the change, found by the change.
    """
    return Performed(said=undoing_kinds(descriptor).said(action, descriptor),
                     undo_descriptor=descriptor)


def arrival_of(action: Action,
               left_behind: UndoDescriptor | None,
               *,
               rollouts: RolloutReader,
               kinds: KindOf = kind_of) -> HasArrived:
    """Which arrival this action has to wait for, chosen by what it changes, and told
    what its write left behind.

    Most kinds have nothing to wait for, each for a reason of its own that comes to the
    same thing - every one of them says its reason on its `arrival` - unless the service
    holds its flags for a while, which `kinds` is told (`kind_of_where_a_flag_takes`).
    Those that replace a Deployment's pods or change its size wait on different counts -
    every replica being a new one, for a rollback, a restart and a pin to a card, and the
    replicas asked for existing, for a scale-out - which is why this dispatches rather
    than handing one check to every kind. A single check would
    either make the rest wait for a rollout nobody started, or let these be judged on
    minutes their change was not in force for.

    Here rather than at the caller that assembles the walk, because the caller
    builds the Mitigator and holds no action - the kind is only known at the
    moment one is taken. `kind_of` is exhaustive, so a further kind of action is a
    type error rather than an action silently judged as though it had arrived.
    """
    return kinds(action).arrival(action, left_behind, rollouts)


def put_back_arrival_of(descriptor: UndoDescriptor,
                        *,
                        rollouts: RolloutReader,
                        undoing_kinds: UndoingKindOf = kind_undoing) -> HasArrived:
    """Which arrival the put-back of the change `descriptor` records has to wait for.

    `arrival_of`, found by the change rather than by the action, and told of a service
    that holds its flags by `undoing_kinds` (`undoing_kind_where_a_flag_takes`).
    """
    return undoing_kinds(descriptor).put_back_arrival(descriptor, rollouts)
