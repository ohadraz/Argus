"""What every kind of action answers, and every kind of change: asked of each of them.

The five kinds that leave a change behind are planned before they are claimed:
the write tier works out the change and when it read the state it worked it out
from, the walk writes that onto the claim, and the write is handed it back to
compare the estate with. A restart and a discard leave nothing to compare and
have no plan.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, cast
from unittest.mock import MagicMock, call, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    one_record_was_logged,
    the_answer_was,
    the_same_error_reached_the_caller,
)
from core import RunLost
from mitigation import UndoAttempt, Undone
from mitigation.arriving import Arrival
from mitigation.kinds import (
    ActionKind,
    DiscardCacheEntriesKind,
    PinAutoscalerKind,
    PinToAcceleratorKind,
    RestartServiceKind,
    RevertFeatureFlagKind,
    RollBackDeploymentKind,
    ScaleOutKind,
    UndoableKind,
)
from mitigation.tier_ports import PerformingWrites, PuttingBack
from mitigation_contract import (
    ACCELERATOR_PINS,
    AUTOSCALER_PINS,
    FLAG_CHANGES,
    ROLLBACKS,
    SCALE_OUTS,
    Action,
    ChangeFound,
    ChangeKind,
    ChangeRefused,
    Made,
    NotMade,
    PinAutoscaler,
    Planned,
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
    WriteTierUnreachable,
    a_change_made_since,
    an_exhausted_action,
    with_what_it_left,
)

from mitigation_test.framework.builders import (
    a_call_answering,
    a_call_raising,
    a_plan_of,
    an_action_restarting,
    an_action_setting,
    an_undo_descriptor_for,
    nobody_can_say,
    somebody_changed_it,
    the_way_back,
    the_writes,
)
from mitigation_test.framework.kinds import (
    EVERY_KIND_OF_CHECK,
    EVERY_KIND_OF_PLAN,
    EVERY_KIND_OF_PLANNED_WRITE,
    EVERY_WHOLE_RESTORE,
    HALF_THE_FLEET,
    SOME_CACHE_KEY,
    SOME_FINDING,
    SOME_FLAG,
    SOME_FLEET_SIZE,
    SOME_OTHER_SERVICE,
    SOME_SERVICE,
    THE_CARD_IT_WAS_HELD_TO,
    THE_WRITE_LANDED_AT,
    WhatTheReadIsAsked,
    a_call_not_answered,
    a_capacity_restorer_that_puts_back,
    a_card_pin_descriptor_for,
    a_check_answering,
    a_deployment_left,
    a_discard_of,
    a_pin_descriptor_for,
    a_pin_to,
    a_planned_flag_change_for,
    a_resize_descriptor_for,
    a_restorer_that_puts_back,
    a_rollback_descriptor_for,
    a_rollout_reporting,
    an_accelerator_pin_left,
    an_accelerator_pin_restorer_that_puts_back,
    an_autoscaling_restorer_that_puts_back,
    an_undated_flag_change_for,
    asked_as_its_read_needs,
    each_kind_waits_for,
    it_reports,
    its_reconciliation_was_put_back,
    the_check_was_asked,
)

# The two kinds of action with nothing to plan, with the write that performs
# each.
EVERY_KIND_OF_UNPLANNED_WRITE = [
    pytest.param(RestartServiceKind(), lambda: an_action_restarting(SOME_SERVICE),
                 "restart_service", id="restart"),
    pytest.param(DiscardCacheEntriesKind(), lambda: a_discard_of(SOME_CACHE_KEY),
                 "discard_cache_entries", id="discard")
]

# Every kind of action, with what it says it would have done. The words are the
# whole of what these say: each is quoted after "did not" or "could not" in a line
# that exists to explain why nothing happened.
EVERY_INTENT = [
    pytest.param(RevertFeatureFlagKind(), lambda: an_action_setting(SOME_FLAG, enabled=True),
                 f"set flag [{SOME_FLAG}] ON", id="flag"),
    pytest.param(RestartServiceKind(), lambda: an_action_restarting(SOME_SERVICE),
                 f"restart [{SOME_SERVICE}]", id="restart"),
    pytest.param(RollBackDeploymentKind(), lambda: RollBackDeployment(service=SOME_OTHER_SERVICE),
                 f"roll [{SOME_OTHER_SERVICE}] back to its previous revision", id="rollback"),
    pytest.param(ScaleOutKind(), lambda: ScaleOut(service=SOME_OTHER_SERVICE),
                 f"scale [{SOME_OTHER_SERVICE}] out", id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: PinAutoscaler(service=SOME_OTHER_SERVICE),
                 f"stop [{SOME_OTHER_SERVICE}]'s autoscaler scaling it down", id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(), lambda: a_pin_to(THE_CARD_IT_WAS_HELD_TO),
                 f"hold [{SOME_OTHER_SERVICE}]'s pods to [{THE_CARD_IT_WAS_HELD_TO}]",
                 id="card-pin"),
    # Figures thrown away, never data deleted or a cache cleared: what goes is a
    # copy, and a verb suggesting otherwise would describe an action a reader
    # should be alarmed by.
    pytest.param(DiscardCacheEntriesKind(), lambda: a_discard_of(SOME_CACHE_KEY),
                 f"discard [{SOME_OTHER_SERVICE}]'s stale cached figures", id="discard")
]

# Every kind of change, with the kind that puts it back, the call and the row it
# puts it back through, and what the answer is about. One case each, because each
# kind's restore is its own.
EVERY_KIND_OF_RESTORE = [
    pytest.param(RollBackDeploymentKind(), lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back", ROLLBACKS, SOME_OTHER_SERVICE, id="rollback"),
    pytest.param(ScaleOutKind(), lambda: a_resize_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back", SCALE_OUTS, SOME_OTHER_SERVICE, id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: a_pin_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back", AUTOSCALER_PINS, SOME_OTHER_SERVICE,
                 id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(), lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back", ACCELERATOR_PINS, SOME_OTHER_SERVICE,
                 id="card-pin"),
    pytest.param(RevertFeatureFlagKind(),
                 lambda: an_undo_descriptor_for(SOME_FLAG, was_enabled=True),
                 "make", FLAG_CHANGES, SOME_FLAG, id="flag")
]

# Every answer but a restore, with the way back that brings it about.
EVERY_ANSWER_BUT_A_RESTORE = [
    pytest.param(RollBackDeploymentKind(), lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=a_restorer_that_puts_back(automated_sync=False)),
                 id="rollback-partly"),
    pytest.param(RollBackDeploymentKind(), lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=a_call_not_answered(ROLLBACKS)),
                 id="rollback-refused"),
    pytest.param(ScaleOutKind(), lambda: a_resize_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=a_capacity_restorer_that_puts_back(automated_sync=False)),
                 id="scale-out-partly"),
    pytest.param(ScaleOutKind(), lambda: a_resize_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=a_call_not_answered(SCALE_OUTS)),
                 id="scale-out-refused"),
    pytest.param(PinAutoscalerKind(), lambda: a_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=an_autoscaling_restorer_that_puts_back(
                         automated_sync=False)),
                 id="autoscaler-pin-partly"),
    pytest.param(PinAutoscalerKind(), lambda: a_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=a_call_not_answered(AUTOSCALER_PINS)),
                 id="autoscaler-pin-refused"),
    pytest.param(PinToAcceleratorKind(), lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=an_accelerator_pin_restorer_that_puts_back(
                         automated_sync=False)),
                 id="card-pin-partly"),
    pytest.param(PinToAcceleratorKind(), lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=a_call_not_answered(ACCELERATOR_PINS)),
                 id="card-pin-refused"),
    pytest.param(RevertFeatureFlagKind(),
                 lambda: an_undo_descriptor_for(SOME_FLAG, was_enabled=True),
                 lambda: the_way_back(was_flag_changed_by_others_since=somebody_changed_it()),
                 id="flag-left-as-found"),
    pytest.param(RevertFeatureFlagKind(),
                 lambda: an_undo_descriptor_for(SOME_FLAG, was_enabled=True),
                 lambda: the_way_back(was_flag_changed_by_others_since=nobody_can_say()),
                 id="flag-unaccounted-for"),
    pytest.param(RevertFeatureFlagKind(),
                 lambda: an_undated_flag_change_for(SOME_FLAG),
                 lambda: the_way_back(),
                 id="flag-undated"),
    pytest.param(RevertFeatureFlagKind(),
                 lambda: an_undo_descriptor_for(SOME_FLAG, was_enabled=True),
                 lambda: the_way_back(make=a_call_not_answered(FLAG_CHANGES)),
                 id="flag-refused"),
    pytest.param(RollBackDeploymentKind(), lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(put_back=a_call_answering(
                     ROLLBACKS, a_deployment_left(SOME_FINDING, still_suspended=True))),
                 id="rollback-left-standing"),
    pytest.param(PinToAcceleratorKind(), lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(put_back=a_call_answering(
                     ACCELERATOR_PINS,
                     an_accelerator_pin_left(SOME_FINDING, still_suspended=False))),
                 id="card-pin-left-as-found")
]


# ---- planning ----


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "its", "expected"), EVERY_KIND_OF_PLAN)
def test_each_kind_is_planned_by_the_write_tier_for_what_its_action_names(
    kind: UndoableKind[Any], an_action: Callable[[], Action], its: ChangeKind[Any, Any],
    expected: object
) -> None:
    # Through the write tier, which is where the write that is handed the plan
    # compares the estate with it: one port for the read and the compare, and
    # for a flag the admin read only that tier holds the token for. What the
    # tier answers is the plan, and nothing here works it out again - so any
    # plan would do, and one shape stands in for all five.
    Scenario() \
        .given(
            the_plan_answered := a_plan_of(a_resize_descriptor_for(SOME_OTHER_SERVICE)),
            planning := a_call_answering(its, the_plan_answered)
        ) \
        .when(
            lambda: kind.plan(an_action(), the_writes(plan=planning))
        ) \
        .then(all_of(
            _the_planner_was_asked(planning, its, expected),
            _it_is_the_plan(the_plan_answered)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "its", "dont_care_asked"), EVERY_KIND_OF_PLAN)
def test_a_plan_writes_nothing(
    kind: UndoableKind[Any], an_action: Callable[[], Action], its: ChangeKind[Any, Any],
    dont_care_asked: object
) -> None:
    # A plan is made before the claim, and a change made before the claim is
    # one no row records - the withdrawal would never find it, and the write-up
    # would never say it happened.
    Scenario() \
        .given(
            writes := the_writes(plan=a_call_answering(
                its, a_plan_of(a_resize_descriptor_for(SOME_OTHER_SERVICE))
            ))
        ) \
        .when(
            lambda: kind.plan(an_action(), writes)
        ) \
        .then(
            _nothing_was_written_through(writes)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "its", "dont_care_asked"), EVERY_KIND_OF_PLAN)
def test_a_plan_refused_reaches_whoever_planned_it_as_the_tier_raised_it(
    kind: UndoableKind[Any], an_action: Callable[[], Action], its: ChangeKind[Any, Any],
    dont_care_asked: object
) -> None:
    # A deployment already as large as Argus may make it, or a flag already as
    # asked, is refused at the plan as the write used to refuse it - and which
    # refusal it was decides the verdict, from the refusal's own kind. A kind
    # that caught it, or wrapped it, would turn an exhausted action into an
    # escalation.
    dont_care_refusal = "nothing left to do"
    exhausted = ChangeRefused(an_exhausted_action(dont_care_refusal))

    Scenario() \
        .given(
            nothing_left_to_do := a_call_raising(its, exhausted)
        ) \
        .when(attempting(
            lambda: kind.plan(an_action(), the_writes(plan=nothing_left_to_do))
        )) \
        .then(
            the_same_error_reached_the_caller(exhausted)
        )


# ---- performing ----


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "a_plan", "its"), EVERY_KIND_OF_PLANNED_WRITE)
def test_a_refusal_reaches_whoever_took_the_action_as_the_tier_raised_it(
    kind: UndoableKind[Any], an_action: Callable[[], Action],
    a_plan: Callable[[], Planned[Any]], its: ChangeKind[Any, Any]
) -> None:
    # Which refusal it was is what decides the verdict - an exhausted action is
    # passed over, an unreachable platform narrows the walk, anything else
    # escalates - and that is decided by whoever took the action, from the
    # refusal's own kind. A kind that caught it, or wrapped it, would turn
    # every one of the three into the third.
    dont_care_refusal = "nothing left to do"
    exhausted = ChangeRefused(an_exhausted_action(dont_care_refusal))

    Scenario() \
        .given(
            nothing_left_to_do := a_call_raising(its, exhausted)
        ) \
        .when(attempting(
            lambda: kind.perform(an_action(), a_plan(), the_writes(make=nothing_left_to_do))
        )) \
        .then(
            the_same_error_reached_the_caller(exhausted)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "write"), EVERY_KIND_OF_UNPLANNED_WRITE)
def test_a_refusal_of_an_action_with_no_plan_reaches_whoever_took_it_as_the_tier_raised_it(
    kind: ActionKind[Any, Any], an_action: Callable[[], Action], write: str
) -> None:
    # The same, for the two kinds that leave nothing to compare and are
    # performed from no plan at all.
    dont_care_refusal = "nothing left to do"
    exhausted = ChangeRefused(an_exhausted_action(dont_care_refusal))

    Scenario() \
        .given(
            nothing_left_to_do := _a_write_refusing(write, exhausted)
        ) \
        .when(attempting(
            lambda: kind.perform(an_action(), None, the_writes(**{write: nothing_left_to_do}))
        )) \
        .then(
            the_same_error_reached_the_caller(exhausted)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "a_plan", "its"), EVERY_KIND_OF_PLANNED_WRITE)
def test_a_change_made_since_the_plan_reaches_whoever_took_the_action_as_the_tier_raised_it(
    kind: UndoableKind[Any], an_action: Callable[[], Action],
    a_plan: Callable[[], Planned[Any]], its: ChangeKind[Any, Any]
) -> None:
    # The refusal that says somebody is acting on the service now. It escalates
    # where an exhausted action is passed over, and the walk tells the two apart
    # by the refusal's kind - so a kind that caught it, or wrapped it, would
    # have Argus act on the next candidate beside a person already acting.
    dont_care_finding = "the count is [5], and the plan found [3]"
    changed_since = ChangeRefused(a_change_made_since(dont_care_finding,
                                                      left_behind=None, performed=False))

    Scenario() \
        .given(
            somebody_has_been_in_there := a_call_raising(its, changed_since)
        ) \
        .when(attempting(
            lambda: kind.perform(an_action(), a_plan(),
                                 the_writes(make=somebody_has_been_in_there))
        )) \
        .then(
            the_same_error_reached_the_caller(changed_since)
        )


# ---- what it would have done ----


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "expected"), EVERY_INTENT)
def test_each_kind_says_what_it_would_have_done(
    kind: ActionKind[Any, Any], an_action: Callable[[], Action], expected: str
) -> None:
    # Separate from what a performed action says, and different in tense and in
    # what it may claim: this is quoted where nothing happened, and a sentence
    # saying something did would be a record of a change nobody made.
    Scenario() \
        .given(action := an_action()) \
        .when(lambda: kind.intent(action)) \
        .then(the_answer_was(expected))


# ---- waiting for a change to arrive ----


@pytest.mark.unit
def test_each_kind_of_action_waits_for_what_it_actually_changes() -> None:
    # Three of the seven actions have nothing to wait for: a flag is in force on
    # the next request because the shop reads it fresh every time, an autoscaler's
    # floor is a field on its own object rather than a state anything converges on,
    # and a discard is answered with how many entries went.
    #
    # The four that do wait on different counts - a rollback, a restart and a pin to
    # a card for every replica to be a new one, a scale-out for the replicas it asked
    # for existing. Asserted together because the claim is that they *differ*: one
    # check for all seven would either make three actions wait for a rollout that is
    # not happening, or let the four that matter be judged on minutes their change was
    # not in.
    #
    # The platform here reports a split fleet at the size it was told to be, which
    # is the one window that tells the counts apart - the pods are still being
    # replaced and the capacity is already there.
    a_split_fleet_at_full_size = a_rollout_reporting(
        wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE, updated=HALF_THE_FLEET
    )
    every_kind: dict[str, tuple[ActionKind[Any, Any], Action]] = {
        "a rollback": (RollBackDeploymentKind(),
                       RollBackDeployment(service=SOME_OTHER_SERVICE)),
        "a scale-out": (ScaleOutKind(), ScaleOut(service=SOME_OTHER_SERVICE)),
        "a flag": (RevertFeatureFlagKind(), an_action_setting(SOME_FLAG, enabled=True)),
        "a restart": (RestartServiceKind(), an_action_restarting(SOME_SERVICE)),
        "an autoscaler pin": (PinAutoscalerKind(),
                              PinAutoscaler(service=SOME_OTHER_SERVICE)),
        "a pin to a card": (PinToAcceleratorKind(), a_pin_to(THE_CARD_IT_WAS_HELD_TO)),
        "a discard": (DiscardCacheEntriesKind(), a_discard_of(SOME_CACHE_KEY))
    }

    Scenario() \
        .given(a_split_fleet_at_full_size) \
        .when(lambda: {
            name: kind.arrival(action, None, a_split_fleet_at_full_size)()
            for name, (kind, action) in every_kind.items()
        }) \
        .then(each_kind_waits_for({
            "a rollback": Arrival.STILL_ARRIVING,
            "a scale-out": Arrival.ARRIVED,
            "a flag": Arrival.ARRIVED,
            "a restart": Arrival.STILL_ARRIVING,
            "an autoscaler pin": Arrival.ARRIVED,
            "a pin to a card": Arrival.STILL_ARRIVING,
            # The keys are gone when the store says they are gone. Nothing
            # converges on their absence and nothing has to be waited for, which
            # is the same answer the flag gets and for the same reason: the
            # change is complete at the moment it is accepted.
            "a discard": Arrival.ARRIVED
        }))


# ---- putting a change back ----


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "write", "a_whole_restore"),
                         [case for case in EVERY_WHOLE_RESTORE if case.id != "flag"])
def test_a_change_put_back_whole_keeps_that_its_reconciliation_came_back(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor], write: str,
    a_whole_restore: Callable[[], MagicMock]
) -> None:
    Scenario() \
        .given(
            putting_back := the_way_back(**{write: a_whole_restore()})
        ) \
        .when(
            lambda: kind.undo(a_descriptor(), putting_back)
        ) \
        .then(all_of(
            it_reports(Undone.RESTORED),
            its_reconciliation_was_put_back(expected=True)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "write", "its", "dont_care_subject"),
                         EVERY_KIND_OF_RESTORE)
def test_a_restore_that_raised_says_nothing_of_whether_its_reconciliation_came_back(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor], write: str,
    its: ChangeKind[Any, Any],
    dont_care_subject: str
) -> None:
    # Nobody answered, so nobody can say: neither that the sync came back nor
    # that it did not - a flag's change has none either way.
    Scenario() \
        .given(
            the_restore_raises := a_call_not_answered(its)
        ) \
        .when(
            lambda: kind.undo(a_descriptor(), the_way_back(**{write: the_restore_raises}))
        ) \
        .then(all_of(
            it_reports(Undone.NOT_ESTABLISHED),
            its_reconciliation_was_put_back(expected=None)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "write", "a_whole_restore"),
                         EVERY_WHOLE_RESTORE)
def test_a_change_put_back_does_not_name_its_subject_again(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor], write: str,
    a_whole_restore: Callable[[], MagicMock]
) -> None:
    # The narration leads with the subject and follows it with this, so a
    # detail that named it again said it twice on one line.
    Scenario() \
        .given(
            putting_back := the_way_back(**{write: a_whole_restore()})
        ) \
        .when(
            lambda: kind.undo(a_descriptor(), putting_back)
        ) \
        .then(all_of(
            it_reports(Undone.RESTORED),
            _it_does_not_name_its_subject()
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "the_way_back_handed"),
                         EVERY_ANSWER_BUT_A_RESTORE)
def test_a_change_not_put_back_does_not_name_its_subject_again(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor],
    the_way_back_handed: Callable[[], PuttingBack]
) -> None:
    # Said as a restore is: the narration leads with the subject and follows it
    # with this, verb and all - a write that failed could not be put back, one
    # half done was only partly put back - so a detail naming the subject again
    # said it twice on one line.
    Scenario() \
        .given(
            handed := the_way_back_handed()
        ) \
        .when(
            lambda: kind.undo(a_descriptor(), handed)
        ) \
        .then(
            _it_does_not_name_its_subject()
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "write", "its", "subject"),
                         EVERY_KIND_OF_RESTORE)
def test_a_restore_that_raised_is_logged_as_a_warning(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor], write: str,
    its: ChangeKind[Any, Any],
    subject: str, caplog: pytest.LogCaptureFixture
) -> None:
    # The answer says not established and whoever asked escalates on it, and
    # neither of those carries the traceback - the one thing that says why.
    Scenario() \
        .given(
            the_restore_raises := a_call_not_answered(its)
        ) \
        .when(
            lambda: kind.undo(a_descriptor(), the_way_back(**{write: the_restore_raises}))
        ) \
        .then(
            one_record_was_logged(caplog, type(kind).__module__, logging.WARNING, "restore failed",
                                  values={"subject": subject}, failure=RuntimeError)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "write", "its", "dont_care_subject"),
                         EVERY_KIND_OF_RESTORE)
def test_a_restore_refused_because_the_run_was_lost_is_raised_rather_than_answered(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor], write: str,
    its: ChangeKind[Any, Any],
    dont_care_subject: str
) -> None:
    # Not established would have whoever asked escalate an incident another
    # claim is walking - and a change put back from here would be put back
    # under the walk that holds it now.
    dont_care_why = "a newer claim holds this run"

    Scenario() \
        .given(
            the_run_was_lost := a_call_raising(its, RunLost(dont_care_why))
        ) \
        .when(attempting(
            lambda: kind.undo(a_descriptor(), the_way_back(**{write: the_run_was_lost})),
            even=RunLost
        )) \
        .then(
            an_error_was_raised(RunLost)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "write", "its", "dont_care_subject"),
                         EVERY_KIND_OF_RESTORE)
def test_a_restore_that_finds_the_write_server_away_is_left_to_a_later_try(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor], write: str,
    its: ChangeKind[Any, Any],
    dont_care_subject: str
) -> None:
    # Argus's own server, some seconds away for a new version of it. Answered as not
    # established, the run would be settled and the change left in production for good.
    Scenario() \
        .given(
            the_server_is_away := a_call_raising(its, WriteTierUnreachable("no session"))
        ) \
        .when(attempting(
            lambda: kind.undo(a_descriptor(), the_way_back(**{write: the_server_is_away}))
        )) \
        .then(
            an_error_was_raised(WriteTierUnreachable)
        )


def _a_write_refusing(write: str, refused: ChangeRefused) -> MagicMock:
    """The write of a kind that has no row, refusing as the tier's client raises
    a refusal."""
    refusing: MagicMock = getattr(create_autospec(PerformingWrites, instance=True), write)
    refusing.side_effect = refused

    return refusing


def _the_planner_was_asked(planner: MagicMock, *expected: object) -> Assertion[Planned[Any]]:
    """Asked once, for exactly this: the kind's row, and what its plan is asked for
    with."""
    def assertion(dont_care_plan: Planned[Any]) -> bool:
        if planner.call_args_list != [call(*expected)]:
            raise AssertionError(
                f"Expected the plan to be asked for once as {call(*expected)}, got "
                f"{planner.call_args_list}."
            )

        return True

    return assertion


def _it_is_the_plan(expected: Planned[Any]) -> Assertion[Planned[Any]]:
    def assertion(planned: Planned[Any]) -> bool:
        if planned != expected:
            raise AssertionError(f"Expected the plan [{expected}], got [{planned}].")

        return True

    return assertion


def _nothing_was_written_through(writes: PerformingWrites) -> Assertion[object]:
    """None of the tier's writes asked - every one a spy, so a plan, or a question
    whether a change is still Argus's, that wrote anything at all, of any kind, is
    caught here."""
    def assertion(dont_care_answer: object) -> bool:
        every_write: dict[str, object] = {
            "make": writes.make,
            "restart_service": writes.restart_service,
            "discard_cache_entries": writes.discard_cache_entries
        }
        written = {
            name: cast(MagicMock, write).call_args_list
            for name, write in every_write.items()
            if cast(MagicMock, write).called
        }

        if written:
            raise AssertionError(f"Expected a plan to write nothing, and it wrote {written}")

        return True

    return assertion


def _it_does_not_name_its_subject() -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if attempt.subject in attempt.detail:
            raise AssertionError(
                f"Expected the report not to name [{attempt.subject}] again, and "
                f"it said [{attempt.detail}]."
            )

        return True

    return assertion


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "a_plan", "its"), EVERY_KIND_OF_PLANNED_WRITE)
def test_a_change_made_is_said_from_its_action_and_its_way_back_as_its_write_said_it(
    kind: UndoableKind[Any], an_action: Callable[[], Action],
    a_plan: Callable[[], Planned[Any]], its: ChangeKind[Any, Any]
) -> None:
    # One sentence for a change, whoever builds it: the write that made it, and
    # a resumed walk holding only the action and the row's way back - which
    # puts the change back, or watches it, in the words the first walk would
    # have used.
    the_action = an_action()
    some_change_made = a_plan().descriptor
    as_its_write_said_it = kind.perform(
        the_action, a_plan(), the_writes(make=a_call_answering(its, some_change_made))
    ).said

    Scenario() \
        .given(
            the_action
        ) \
        .when(
            lambda: kind.said(the_action, some_change_made)
        ) \
        .then(
            the_answer_was(as_its_write_said_it)
        )


# What the write tier found of a change, in its own words: somebody's change
# since, and why nobody can say.
SOMEBODY_S_CHANGE_FOUND = "somebody set it to something else since"
WHY_NOBODY_CAN_SAY = "the platform did not answer"

# What the write tier can answer about a change Argus made, in its own words
# where it has any: still as Argus left it, changed since, or nobody can say.
EVERY_ANSWER_ABOUT_A_CHANGE = [
    pytest.param(lambda: ChangeFound(still_argus_s=True), id="still-argus-s"),
    pytest.param(lambda: ChangeFound(still_argus_s=False, found=SOMEBODY_S_CHANGE_FOUND),
                 id="changed-since"),
    pytest.param(lambda: ChangeFound(still_argus_s=None, found=WHY_NOBODY_CAN_SAY),
                 id="nobody-can-say")
]


@pytest.mark.unit
@pytest.mark.parametrize("an_answer", EVERY_ANSWER_ABOUT_A_CHANGE)
@pytest.mark.parametrize(("kind", "a_plan", "check", "asked"), EVERY_KIND_OF_CHECK)
def test_each_kind_asks_the_write_tier_whether_its_change_is_still_argus_s(
    kind: UndoableKind[Any], a_plan: Callable[[], Planned[Any]], check: str,
    asked: WhatTheReadIsAsked, an_answer: Callable[[], ChangeFound]
) -> None:
    # The write's own "made" rule, asked without the write: through the tier the
    # write compares through, with what that kind's read takes. What the tier
    # answers is the answer - nothing here reads the estate, and nothing turns
    # "nobody can say" into either of the others.
    the_plan = a_plan()
    the_answer = an_answer()

    Scenario() \
        .given(
            asking := a_check_answering(the_answer)
        ) \
        .when(
            lambda: kind.still_argus_s(the_plan, the_plan.descriptor,
                                       the_writes(**{check: asking}))
        ) \
        .then(all_of(
            asked_as_its_read_needs(asking, asked(the_plan, the_plan.descriptor)),
            the_answer_was(the_answer)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_plan", "check", "asked"), EVERY_KIND_OF_CHECK)
def test_each_kind_asked_of_a_change_whose_claim_kept_no_plan_asks_what_its_read_needs(
    kind: UndoableKind[Any], a_plan: Callable[[], Planned[Any]], check: str,
    asked: WhatTheReadIsAsked
) -> None:
    # Every kind but a flag reads the change alone, and asks the tier all the
    # same. A flag's history is read from the plan's own read, so with none
    # nobody can say, saying why - and the tier is asked nothing.
    no_plan = None
    the_change = a_plan().descriptor

    Scenario() \
        .given(
            asking := a_check_answering(ChangeFound(still_argus_s=True))
        ) \
        .when(
            lambda: kind.still_argus_s(no_plan, the_change, the_writes(**{check: asking}))
        ) \
        .then(
            asked_as_its_read_needs(asking, asked(no_plan, the_change))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_plan", "check", "dont_care_asked"), EVERY_KIND_OF_CHECK)
def test_asking_whether_a_change_is_still_argus_s_writes_nothing(
    kind: UndoableKind[Any], a_plan: Callable[[], Planned[Any]], check: str,
    dont_care_asked: WhatTheReadIsAsked
) -> None:
    # A resumed walk asks it before it watches a change it did not make, and a
    # question that wrote would be a second change made on a guess.
    the_plan = a_plan()

    Scenario() \
        .given(
            writes := the_writes(**{check: a_check_answering(ChangeFound(still_argus_s=True))})
        ) \
        .when(
            lambda: kind.still_argus_s(the_plan, the_plan.descriptor, writes)
        ) \
        .then(
            _nothing_was_written_through(writes)
        )


# Every kind of action that is planned, with a plan of it and the row the write
# tier is asked through whether a claim's change on that plan was made.
EVERY_KIND_OF_MADE_READ = [
    pytest.param(RevertFeatureFlagKind(),
                 lambda: a_plan_of(a_planned_flag_change_for(SOME_FLAG, was_enabled=False)),
                 FLAG_CHANGES, id="flag"),
    pytest.param(RollBackDeploymentKind(),
                 lambda: a_plan_of(a_rollback_descriptor_for(SOME_OTHER_SERVICE)),
                 ROLLBACKS, id="rollback"),
    pytest.param(ScaleOutKind(),
                 lambda: a_plan_of(a_resize_descriptor_for(SOME_OTHER_SERVICE)),
                 SCALE_OUTS, id="scale-out"),
    pytest.param(PinAutoscalerKind(),
                 lambda: a_plan_of(a_pin_descriptor_for(SOME_OTHER_SERVICE)),
                 AUTOSCALER_PINS, id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(),
                 lambda: a_plan_of(a_card_pin_descriptor_for(SOME_OTHER_SERVICE)),
                 ACCELERATOR_PINS, id="card-pin")
]

# What the write tier can answer about a claim's change on its plan, built from
# the plan: made - the plan's change, and when - or not made, carrying nothing,
# or carrying the plan where the suspension before the change landed alone.
EVERY_ANSWER_ABOUT_A_CLAIM = [
    pytest.param(lambda planned: Made(descriptor=planned.descriptor,
                                      made_at=THE_WRITE_LANDED_AT), id="made"),
    pytest.param(lambda dont_care_planned: NotMade(left_behind=None), id="nothing-landed"),
    pytest.param(lambda planned: NotMade(left_behind=planned.descriptor),
                 id="its-suspension-alone-landed")
]

# What a read refused for, in the tier's own words: somebody's change since the
# plan, and an answer it could not read.
SOMEBODY_CHANGED_IT_SINCE_THE_PLAN = "somebody changed it since the plan"
AN_ANSWER_NOBODY_COULD_READ = "the platform's answer could not be read"

# The two refusals a read can raise, as the tier's client raises them:
# somebody's change since the plan, and a refusal that says nothing of what is
# there.
EVERY_REFUSAL_OF_A_READ = [
    pytest.param(lambda: ChangeRefused(
        a_change_made_since(SOMEBODY_CHANGED_IT_SINCE_THE_PLAN, left_behind=None,
                            performed=False)
    ), id="changed-since"),
    pytest.param(lambda: ChangeRefused(with_what_it_left(AN_ANSWER_NOBODY_COULD_READ, None)),
                 id="nobody-can-say")
]


@pytest.mark.unit
@pytest.mark.parametrize("an_answer", EVERY_ANSWER_ABOUT_A_CLAIM)
@pytest.mark.parametrize(("kind", "a_plan", "its"), EVERY_KIND_OF_MADE_READ)
def test_each_kind_asks_the_write_tier_whether_the_claim_s_change_was_made(
    kind: UndoableKind[Any], a_plan: Callable[[], Planned[Any]], its: ChangeKind[Any, Any],
    an_answer: Callable[[Planned[Any]], Made[Any] | NotMade[Any]]
) -> None:
    # A resumed walk asks before anything else, on the plan the claim carries:
    # through the tier the write compares through, the write's own rule without
    # the write. What the tier answers is the answer - made, with when, or not
    # made, with what it left - and nothing here works either out again.
    the_plan = a_plan()
    the_answer = an_answer(the_plan)

    Scenario() \
        .given(
            asking := a_call_answering(its, the_answer)
        ) \
        .when(
            lambda: kind.whether_it_was_made(the_plan, the_writes(was_made=asking))
        ) \
        .then(all_of(
            the_check_was_asked(asking, its, the_plan),
            the_answer_was(the_answer)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_plan", "its"), EVERY_KIND_OF_MADE_READ)
def test_asking_whether_the_claim_s_change_was_made_writes_nothing(
    kind: UndoableKind[Any], a_plan: Callable[[], Planned[Any]], its: ChangeKind[Any, Any]
) -> None:
    # Asked before the walk decides whether to act again: a question that wrote
    # would be the second write the read exists to rule out.
    Scenario() \
        .given(
            writes := the_writes(was_made=a_call_answering(its, NotMade(left_behind=None)))
        ) \
        .when(
            lambda: kind.whether_it_was_made(a_plan(), writes)
        ) \
        .then(
            _nothing_was_written_through(writes)
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_refusal", EVERY_REFUSAL_OF_A_READ)
@pytest.mark.parametrize(("kind", "a_plan", "its"), EVERY_KIND_OF_MADE_READ)
def test_a_read_refused_reaches_whoever_asked_whether_it_was_made_as_the_tier_raised_it(
    kind: UndoableKind[Any], a_plan: Callable[[], Planned[Any]], its: ChangeKind[Any, Any],
    a_refusal: Callable[[], ChangeRefused]
) -> None:
    # Somebody's change since the plan, or an estate nobody can read: which it
    # was decides whether the walk escalates carrying what landed or says nobody
    # can say - from the refusal's own kind. A kind that caught it, or wrapped
    # it, would turn the one into the other.
    refused = a_refusal()

    Scenario() \
        .given(
            refusing := a_call_raising(its, refused)
        ) \
        .when(attempting(
            lambda: kind.whether_it_was_made(a_plan(), the_writes(was_made=refusing))
        )) \
        .then(
            the_same_error_reached_the_caller(refused)
        )
