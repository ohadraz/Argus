"""What the suites of the kinds share: each kind with what it is asked about, what the write
tier answers it, and what is asserted of the answer.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock, call, create_autospec

import pytest
from argus_testkit import Assertion
from core.stored import NotRecorded
from evidence_contract import RolloutProgress
from mitigation import UndoAttempt, Undone
from mitigation.arriving import Arrival
from mitigation.kinds import (
    Performed,
    PinAutoscalerKind,
    PinToAcceleratorKind,
    RevertFeatureFlagKind,
    RollBackDeploymentKind,
    ScaleOutKind,
)
from mitigation.tier_ports import PerformingWrites, RolloutReader
from mitigation_contract import (
    ACCELERATOR_PINS,
    AUTOSCALER_PINS,
    FLAG_CHANGES,
    ROLLBACKS,
    SCALE_OUTS,
    AcceleratorPinRestored,
    AcceleratorPinUndo,
    AutoscalerUndo,
    AutoscalingRestored,
    CapacityRestored,
    ChangeFound,
    ChangeKind,
    DeploymentRef,
    DeploymentRestored,
    DeploymentRollbackUndo,
    DiscardCacheEntries,
    FlagUndo,
    OnAFlag,
    OnAService,
    OnAServicesCard,
    PinAutoscaler,
    PinToAccelerator,
    Planned,
    ReplicaUndo,
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
)

from mitigation_test.framework.builders import (
    ACTION_TIME,
    a_call_answering,
    a_call_raising,
    a_plan_of,
    an_action_setting,
    an_undo_descriptor_for,
)

SOME_FLAG = "monthly-spend-feature"

SOME_OTHER_SERVICE = "io-shop"
SOME_SERVICE = "kuki-service"
THE_REVISION_IT_WAS_ON = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"
THE_REVISION_IT_ROLLED_BACK_TO = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
# The size the deployment was running before Argus made it larger.
THE_COUNT_IT_WAS_RUNNING = 3
# What a write tier found where it left a change as somebody had set it since,
# in its own words.
SOME_FINDING = "revision [9b2c4e1] by [alice]"
# The floor the autoscaler was allowed to fall to before Argus held it still.
THE_FLOOR_IT_WAS_HOLDING = 3
# And the floor it was raised to, which is the ceiling here and is not always: the
# tier asks for whichever is smaller of the ceiling and Argus's own cap.
THE_CEILING_IT_WAS_HELD_AT = 6
# The card Argus held the deployment's pods to.
THE_CARD_IT_WAS_HELD_TO = "Tesla-V100-SXM2-16GB"
SOME_CACHE_KEY = "io-shop:summary:shopper-3"
# The state a flag action asks for, which its plan is asked for beside the flag:
# the one thing about a flag change the tier could not work out for itself.
THE_STATE_THE_FLAG_IS_ASKED_INTO = True

# When the flag's write landed, as the write tier answers it. What tells that
# write's answer apart from the plan it was handed, which carries no such
# moment; a deployment's write answers with the plan undated.
THE_WRITE_LANDED_AT = ACTION_TIME

# Six replicas with three updated, which is the split an arrival reads and also
# the point at which an in-flight incompatibility fails the most requests.
SOME_FLEET_SIZE = 6
HALF_THE_FLEET = 3

# The case lists below hold ways to build what a case is handed rather than the
# things themselves. A lambda looks its names up when it is called, so the
# builders it calls can be defined further down, and every case is handed
# collaborators of its own rather than one mock shared with every other. The
# kinds themselves are shared: they hold nothing.

# Every kind of action that is planned, with a plan of it and the row its write
# is asked through.
EVERY_KIND_OF_PLANNED_WRITE = [
    pytest.param(RevertFeatureFlagKind(), lambda: an_action_setting(SOME_FLAG, enabled=True),
                 lambda: a_plan_of(a_planned_flag_change_for(SOME_FLAG, was_enabled=False)),
                 FLAG_CHANGES, id="flag"),
    pytest.param(RollBackDeploymentKind(), lambda: RollBackDeployment(service=SOME_OTHER_SERVICE),
                 lambda: a_plan_of(a_rollback_descriptor_for(SOME_OTHER_SERVICE)),
                 ROLLBACKS, id="rollback"),
    pytest.param(ScaleOutKind(), lambda: ScaleOut(service=SOME_OTHER_SERVICE),
                 lambda: a_plan_of(a_resize_descriptor_for(SOME_OTHER_SERVICE)),
                 SCALE_OUTS, id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: PinAutoscaler(service=SOME_OTHER_SERVICE),
                 lambda: a_plan_of(a_pin_descriptor_for(SOME_OTHER_SERVICE)),
                 AUTOSCALER_PINS, id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(), lambda: a_pin_to(THE_CARD_IT_WAS_HELD_TO),
                 lambda: a_plan_of(a_card_pin_descriptor_for(SOME_OTHER_SERVICE)),
                 ACCELERATOR_PINS, id="card-pin")
]

# Every kind of action that is planned, with the row its plan is asked through
# and what it is asked for with: the address the action names, and for a flag the
# state asked for and for a pin to a card the card - the two things the tier could
# not work out for itself.
EVERY_KIND_OF_PLAN = [
    pytest.param(RevertFeatureFlagKind(),
                 lambda: an_action_setting(SOME_FLAG, enabled=THE_STATE_THE_FLAG_IS_ASKED_INTO,
                                           service=SOME_SERVICE),
                 FLAG_CHANGES,
                 OnAFlag(flag=SOME_FLAG, service=SOME_SERVICE,
                         enabled=THE_STATE_THE_FLAG_IS_ASKED_INTO), id="flag"),
    pytest.param(RollBackDeploymentKind(), lambda: RollBackDeployment(service=SOME_OTHER_SERVICE),
                 ROLLBACKS, OnAService(service=SOME_OTHER_SERVICE), id="rollback"),
    pytest.param(ScaleOutKind(), lambda: ScaleOut(service=SOME_OTHER_SERVICE),
                 SCALE_OUTS, OnAService(service=SOME_OTHER_SERVICE), id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: PinAutoscaler(service=SOME_OTHER_SERVICE),
                 AUTOSCALER_PINS, OnAService(service=SOME_OTHER_SERVICE),
                 id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(), lambda: a_pin_to(THE_CARD_IT_WAS_HELD_TO),
                 ACCELERATOR_PINS,
                 OnAServicesCard(service=SOME_OTHER_SERVICE,
                                 accelerator=THE_CARD_IT_WAS_HELD_TO),
                 id="card-pin")
]

# Every kind of change, with the call that writes its put-back, and that call
# putting the whole of it back.
EVERY_WHOLE_RESTORE = [
    pytest.param(RollBackDeploymentKind(), lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back", lambda: a_restorer_that_puts_back(), id="rollback"),
    pytest.param(ScaleOutKind(), lambda: a_resize_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back", lambda: a_capacity_restorer_that_puts_back(),
                 id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: a_pin_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back", lambda: an_autoscaling_restorer_that_puts_back(),
                 id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(), lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back",
                 lambda: an_accelerator_pin_restorer_that_puts_back(), id="card-pin"),
    pytest.param(RevertFeatureFlagKind(),
                 lambda: an_undo_descriptor_for(SOME_FLAG, was_enabled=True),
                 "make", lambda: a_flag_setter(), id="flag")
]


def a_pin_to(card: str) -> PinToAccelerator:
    return PinToAccelerator(service=SOME_OTHER_SERVICE, accelerator=card)


def a_discard_of(*keys: str) -> DiscardCacheEntries:
    return DiscardCacheEntries(service=SOME_OTHER_SERVICE, keys=keys)


def an_undated_flag_change_for(flag: str) -> FlagUndo:
    """A flag change recorded before the descriptor carried the moment Argus
    wrote it - which `an_undo_descriptor_for` cannot build, since it always
    dates one."""
    return FlagUndo(flag=flag, was_enabled=True, environment="production")


def a_planned_flag_change_for(flag: str, *, was_enabled: bool) -> FlagUndo:
    """A flag change as a plan holds it: the state found, and no moment of a
    write - nothing has been written yet - and no environment, which only the
    provider's answer to a write names."""
    return FlagUndo(flag=flag, was_enabled=was_enabled)


def a_rollback_descriptor_for(service: str,
                              *, was_reconciling_itself: bool = True) -> DeploymentRollbackUndo:
    return DeploymentRollbackUndo(
        service=service,
        was_on=DeploymentRef(id="2", revision=THE_REVISION_IT_WAS_ON),
        rolled_back_to=DeploymentRef(id="1", revision=THE_REVISION_IT_ROLLED_BACK_TO),
        was_reconciling_itself=was_reconciling_itself,
        deployed_as=None
    )


def a_resize_descriptor_for(service: str,
                            *, was_reconciling_itself: bool = True,
                            was_replicas: int = THE_COUNT_IT_WAS_RUNNING) -> ReplicaUndo:
    return ReplicaUndo(
        service=service,
        was_replicas=was_replicas,
        replicas_asked_for=was_replicas * 2,
        was_reconciling_itself=was_reconciling_itself,
        deployed_as=None
    )


def a_pin_descriptor_for(service: str,
                         *, was_reconciling_itself: bool = True,
                         was_min_replicas: int = THE_FLOOR_IT_WAS_HOLDING) -> AutoscalerUndo:
    return AutoscalerUndo(
        service=service,
        was_min_replicas=was_min_replicas,
        min_replicas_asked_for=THE_CEILING_IT_WAS_HELD_AT,
        was_reconciling_itself=was_reconciling_itself,
        deployed_as=None
    )


def a_card_pin_descriptor_for(service: str,
                              was_pinned_to: str | None = None,
                              *, was_reconciling_itself: bool = True) -> AcceleratorPinUndo:
    return AcceleratorPinUndo(
        service=service,
        was_pinned_to=was_pinned_to,
        pinned_to=THE_CARD_IT_WAS_HELD_TO,
        was_reconciling_itself=was_reconciling_itself,
        deployed_as=None
    )


def a_deployment_left(found: str, *, still_suspended: bool) -> DeploymentRestored:
    """A rollback the write tier left as somebody set it: nothing written."""
    return DeploymentRestored(revision_put_back=False, reconciliation_put_back=False,
                              left_because=found, reconciliation_still_suspended=still_suspended)


def an_accelerator_pin_left(found: str, *, still_suspended: bool) -> AcceleratorPinRestored:
    """A pin to a card the write tier left as somebody set it: nothing written."""
    return AcceleratorPinRestored(pin_put_back=False, reconciliation_put_back=False,
                                  left_because=found,
                                  reconciliation_still_suspended=still_suspended)


def a_flag_setter() -> MagicMock:
    """The flag's write, answering as the real one does - with the descriptor that
    would put the change back."""
    return a_call_answering(FLAG_CHANGES, an_undo_descriptor_for(SOME_FLAG))


def a_call_not_answered(its: ChangeKind[Any, Any]) -> MagicMock:
    """The tier asked through `its`, with a platform behind it that would not
    answer."""
    return a_call_raising(its, RuntimeError("the platform would not answer"))


def a_check_answering(found: ChangeFound) -> MagicMock:
    """The write tier's read of whether a change is still as Argus left it,
    answering `found` however it is asked - a flag's is asked with a plan and a
    change and every other kind's with a row and a change, and which it was is the
    case's to assert."""
    check: MagicMock = create_autospec(PerformingWrites, instance=True).still_argus_s
    check.return_value = found

    return check


def the_write_was_asked(write: MagicMock, *expected: object) -> Assertion[Performed]:
    """Asked once, for exactly this: the kind's row and the plan, for a write
    made through one."""
    def assertion(dont_care_performed: Performed) -> bool:
        if write.call_args_list != [call(*expected)]:
            raise AssertionError(
                f"Expected the write to be asked once for {call(*expected)}, got "
                f"{write.call_args_list}."
            )

        return True

    return assertion


def it_says(mentioned: str) -> Assertion[Performed]:
    def assertion(performed: Performed) -> bool:
        if mentioned not in performed.said:
            raise AssertionError(
                f"Expected what was done to mention [{mentioned}], got [{performed.said}]."
            )

        return True

    return assertion


def it_does_not_say(forbidden: str) -> Assertion[Performed]:
    def assertion(performed: Performed) -> bool:
        if forbidden in performed.said:
            raise AssertionError(
                f"Expected what was done not to mention [{forbidden}], got "
                f"[{performed.said}]."
            )

        return True

    return assertion


def it_leaves(expected: UndoDescriptor | None) -> Assertion[Performed]:
    def assertion(performed: Performed) -> bool:
        if performed.undo_descriptor != expected:
            raise AssertionError(
                f"Expected the way back [{expected}], got [{performed.undo_descriptor}]."
            )

        return True

    return assertion


def it_reports(expected: Undone) -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if attempt.outcome is not expected:
            raise AssertionError(
                f"Expected the undo to report [{expected}], got "
                f"[{attempt.outcome}]: {attempt.detail}."
            )

        return True

    return assertion


def its_reconciliation_was_put_back(*, expected: bool | None) -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if attempt.reconciliation_put_back is not expected:
            raise AssertionError(
                f"Expected the undo to say whether its sync was put back as [{expected}], "
                f"got [{attempt.reconciliation_put_back}]: {attempt.detail}."
            )

        return True

    return assertion


def nothing_was_written(set_state: MagicMock) -> Assertion[UndoAttempt]:
    def assertion(_attempt: UndoAttempt) -> bool:
        if set_state.called:
            raise AssertionError(
                f"Expected nothing to be written, and the flag was set: "
                f"{set_state.call_args}."
            )

        return True

    return assertion


def a_restorer_that_puts_back(*, revision: bool = True,
                              automated_sync: bool = True) -> MagicMock:
    return a_call_answering(ROLLBACKS, DeploymentRestored(
        revision_put_back=revision, reconciliation_put_back=automated_sync
    ))


def it_says_exactly(expected: str) -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if attempt.detail != expected:
            raise AssertionError(
                f"Expected the report to say [{expected}], and it said "
                f"[{attempt.detail}]."
            )

        return True

    return assertion


def an_autoscaling_restorer_that_puts_back(
    *, floor: bool = True,
    automated_sync: bool = True
) -> MagicMock:
    return a_call_answering(AUTOSCALER_PINS, AutoscalingRestored(
        floor_put_back=floor, reconciliation_put_back=automated_sync
    ))


def a_capacity_restorer_that_puts_back(*, count: bool = True,
                                       automated_sync: bool = True) -> MagicMock:
    return a_call_answering(SCALE_OUTS, CapacityRestored(
        count_put_back=count, reconciliation_put_back=automated_sync
    ))


def an_accelerator_pin_restorer_that_puts_back(
    *, pin: bool = True,
    automated_sync: bool = True
) -> MagicMock:
    return a_call_answering(ACCELERATOR_PINS, AcceleratorPinRestored(
        pin_put_back=pin, reconciliation_put_back=automated_sync
    ))


def a_scale_out_left_behind(*, asked_for: int | NotRecorded) -> ReplicaUndo:
    """What a scale-out that asked for `asked_for` replicas left to put back."""
    return ReplicaUndo(service=SOME_OTHER_SERVICE, was_replicas=1, was_reconciling_itself=True,
                       replicas_asked_for=asked_for,
                       deployed_as=None)


def a_rollout_of(wanted: int,
                 serving: int,
                 updated: int,
                 *, unavailable: int = 0,
                 paused: bool = False,
                 failed: bool = False,
                 awaiting_the_platform: bool = False) -> RolloutProgress:
    return RolloutProgress(
        replicas_wanted=wanted,
        replicas_serving=serving,
        replicas_updated=updated,
        replicas_unavailable=unavailable,
        is_paused=paused,
        has_failed=failed,
        is_awaiting_the_platform=awaiting_the_platform
    )


def a_rollout_reporting(wanted: int,
                        serving: int,
                        updated: int,
                        *, unavailable: int = 0,
                        paused: bool = False,
                        failed: bool = False,
                        awaiting_the_platform: bool = False) -> MagicMock:
    """A platform answering with one rollout's counts, however often it is asked."""
    rollouts: MagicMock = create_autospec(RolloutReader, instance=True)
    rollouts.return_value = a_rollout_of(
        wanted, serving, updated, unavailable=unavailable, paused=paused, failed=failed,
        awaiting_the_platform=awaiting_the_platform
    )

    return rollouts


def the_arrival_is(expected: Arrival) -> Assertion[Arrival]:
    """That the kind read the counts as this state of arrival."""
    def the_arrival_is(arrival: Arrival) -> bool:
        if arrival is not expected:
            raise AssertionError(
                f"Expected the arrival [{expected}], got [{arrival}]."
            )

        return True

    return the_arrival_is


def each_kind_waits_for(expected: dict[str, Arrival]) -> Assertion[dict[str, Arrival]]:
    """That every kind of action read this one window the way its own change
    arrives.

    Every kind named in one assertion rather than one test each, because a kind
    answering `ARRIVED` for everything satisfies all but the one that waits, and
    is the bug this exists to catch.
    """
    def each_kind_waits_for(measured: dict[str, Arrival]) -> bool:
        if measured != expected:
            disagreed = [
                f"[{kind}] answered [{measured.get(kind)}] rather than [{arrival}]"
                for kind, arrival in expected.items()
                if measured.get(kind) is not arrival
            ]
            raise AssertionError(
                "Expected each kind to wait for its own change, and "
                + "; ".join(disagreed) + "."
            )

        return True

    return each_kind_waits_for


# Every kind of change, with the kind that made it, the plan the claim carried
# for it, the write tier's call that reads whether the change is still as Argus
# left it, and what that call is asked of the plan it is handed - `None` where a
# claim kept none - and the change. A flag's is a call of its own, asked with the
# plan beside the change, since a flag's history is read from the plan's own read,
# as the write reads it: with no plan it is asked nothing (`None`). Every other
# kind's is asked through the kind's row, of the change alone, plan or none.
EVERY_KIND_OF_CHECK = [
    pytest.param(RevertFeatureFlagKind(),
                 lambda: a_plan_of(a_planned_flag_change_for(SOME_FLAG, was_enabled=False)),
                 "flag_still_argus_s",
                 lambda planned, change: None if planned is None else (planned, change),
                 id="flag"),
    pytest.param(RollBackDeploymentKind(),
                 lambda: a_plan_of(a_rollback_descriptor_for(SOME_OTHER_SERVICE)),
                 "still_argus_s",
                 lambda dont_care_planned, change: (ROLLBACKS, change), id="rollback"),
    pytest.param(ScaleOutKind(), lambda: a_plan_of(a_resize_descriptor_for(SOME_OTHER_SERVICE)),
                 "still_argus_s",
                 lambda dont_care_planned, change: (SCALE_OUTS, change), id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: a_plan_of(a_pin_descriptor_for(SOME_OTHER_SERVICE)),
                 "still_argus_s",
                 lambda dont_care_planned, change: (AUTOSCALER_PINS, change),
                 id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(),
                 lambda: a_plan_of(a_card_pin_descriptor_for(SOME_OTHER_SERVICE)),
                 "still_argus_s",
                 lambda dont_care_planned, change: (ACCELERATOR_PINS, change), id="card-pin")
]
# What a kind's read is asked of the plan a call hands it and the change -
# `None` where it asks the tier nothing.
type WhatTheReadIsAsked = Callable[[Planned[Any] | None, Any], tuple[object, ...] | None]

# What a flag's kind says itself, of a claim that kept no plan.
NO_PLAN_KEPT = "keeps no plan"


def asked_as_its_read_needs(asking: MagicMock,
                            expected: tuple[object, ...] | None) -> Assertion[ChangeFound]:
    """The tier asked once with `expected` - or, where `expected` is `None`,
    asked nothing and nobody able to say, for want of a plan."""
    def assertion(found: ChangeFound) -> bool:
        if expected is not None:
            return the_check_was_asked(asking, *expected)(found)

        if (asking.called or found.still_argus_s is not None
                or NO_PLAN_KEPT not in (found.found or "")):
            raise AssertionError(
                f"Expected the tier asked nothing and nobody able to say, naming "
                f"[{NO_PLAN_KEPT}], got [{found.still_argus_s}] finding [{found.found}], the "
                f"tier asked {asking.call_args_list}."
            )

        return True

    return assertion


def the_check_was_asked(check: MagicMock, *about: object) -> Assertion[object]:
    """Asked once, about `about` - the change as the row records it, the plan
    the claim carries, or both. `call_args_list` compared directly, for the
    reason `the_write_was_asked` gives."""
    def assertion(dont_care_answer: object) -> bool:
        if check.call_args_list != [call(*about)]:
            raise AssertionError(
                f"Expected the write tier asked once about {list(about)}, got "
                f"{check.call_args_list}."
            )

        return True

    return assertion
