"""Which kind an action or a recorded change is, and what is asked of a kind by whoever holds
one of them.

Waiting differs by kind. Four kinds have a count to wait on - every pod being a
new one, or the replicas asked for being there - and the rest are in force once they are
acknowledged, a flag for as long as its service holds none of what it reads. A
put-back is waited for as well, by its own count, which is not always the change's.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any, cast
from unittest.mock import MagicMock, call, create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from evidence_contract import PlatformSync, RolloutProgress
from mitigation import UndoAttempt, Undone
from mitigation.arriving import Arrival
from mitigation.kinds import (
    DiscardCacheEntriesKind,
    Performed,
    PinAutoscalerKind,
    PinToAcceleratorKind,
    RestartServiceKind,
    RevertFeatureFlagKind,
    RollBackDeploymentKind,
    ScaleOutKind,
    UndoableKind,
    arrival_of,
    kind_of,
    kind_of_where_a_flag_takes,
    kind_planning,
    kind_undoing,
    performed_as_recorded,
    put_back_arrival_of,
    still_argus_s,
    undo_change,
    undoing_kind_where_a_flag_takes,
)
from mitigation.tier_ports import RolloutReader
from mitigation_contract import (
    AcceleratorPinUndo,
    Action,
    AutoscalerUndo,
    ChangeFound,
    ChangeKind,
    DeploymentRef,
    DeploymentRollbackUndo,
    FlagUndo,
    PinAutoscaler,
    Planned,
    ReplicaUndo,
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
)

from mitigation_test.framework.assertions import was_asked
from mitigation_test.framework.builders import (
    ACTION_TIME,
    AClockSleptOn,
    a_call_answering,
    an_action_restarting,
    an_action_setting,
    an_undo_descriptor_for,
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
    SOME_FLAG,
    SOME_FLEET_SIZE,
    SOME_OTHER_SERVICE,
    SOME_SERVICE,
    THE_CARD_IT_WAS_HELD_TO,
    THE_COUNT_IT_WAS_RUNNING,
    WhatTheReadIsAsked,
    a_card_pin_descriptor_for,
    a_check_answering,
    a_discard_of,
    a_pin_descriptor_for,
    a_pin_to,
    a_resize_descriptor_for,
    a_rollback_descriptor_for,
    a_rollout_reporting,
    a_scale_out_left_behind,
    asked_as_its_read_needs,
    each_kind_waits_for,
    it_reports,
    the_arrival_is,
)

# Every kind of action, one of each, with the kind that takes it.
EVERY_KIND_OF_ACTION = [
    pytest.param(lambda: an_action_setting(SOME_FLAG, enabled=True),
                 RevertFeatureFlagKind, id="flag"),
    pytest.param(lambda: an_action_restarting(SOME_SERVICE), RestartServiceKind, id="restart"),
    pytest.param(lambda: RollBackDeployment(service=SOME_OTHER_SERVICE),
                 RollBackDeploymentKind, id="rollback"),
    pytest.param(lambda: ScaleOut(service=SOME_OTHER_SERVICE), ScaleOutKind, id="scale-out"),
    pytest.param(lambda: PinAutoscaler(service=SOME_OTHER_SERVICE),
                 PinAutoscalerKind, id="autoscaler-pin"),
    pytest.param(lambda: a_pin_to(THE_CARD_IT_WAS_HELD_TO), PinToAcceleratorKind,
                 id="card-pin"),
    pytest.param(lambda: a_discard_of(SOME_CACHE_KEY), DiscardCacheEntriesKind, id="discard")
]

# Every kind of change, one of each, with the kind that puts it back.
EVERY_KIND_OF_CHANGE = [
    pytest.param(lambda: an_undo_descriptor_for(SOME_FLAG), RevertFeatureFlagKind, id="flag"),
    pytest.param(lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 RollBackDeploymentKind, id="rollback"),
    pytest.param(lambda: a_resize_descriptor_for(SOME_OTHER_SERVICE), ScaleOutKind,
                 id="scale-out"),
    pytest.param(lambda: a_pin_descriptor_for(SOME_OTHER_SERVICE), PinAutoscalerKind,
                 id="autoscaler-pin"),
    pytest.param(lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE), PinToAcceleratorKind,
                 id="card-pin")
]


# ---- which kind ----


@pytest.mark.unit
@pytest.mark.parametrize(("an_action", "expected"), EVERY_KIND_OF_ACTION)
def test_each_kind_of_action_is_taken_by_its_own_kind(
    an_action: Callable[[], Action], expected: type
) -> None:
    # One example of each member of the union. The `match` behind this is what
    # the type checker holds exhaustive; what it cannot hold is that each arm
    # returns the right kind rather than the one beside it.
    Scenario() \
        .given(action := an_action()) \
        .when(lambda: kind_of(action)) \
        .then(_it_is_a(expected))


@pytest.mark.unit
@pytest.mark.parametrize(("a_descriptor", "expected"), EVERY_KIND_OF_CHANGE)
def test_each_kind_of_change_is_put_back_by_the_kind_that_made_it(
    a_descriptor: Callable[[], UndoDescriptor], expected: type
) -> None:
    # A change routed to another kind's undo is the dispatch the descriptor
    # union exists to rule out: a rollback sent to something that writes flags,
    # or a pin to a card sent to the autoscaler's restorer.
    Scenario() \
        .given(descriptor := a_descriptor()) \
        .when(lambda: kind_undoing(descriptor)) \
        .then(_it_is_a(expected))


# ---- planning ----


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "dont_care_its", "dont_care_asked"),
                         EVERY_KIND_OF_PLAN)
def test_every_action_that_leaves_a_change_behind_is_planned_by_its_own_kind(
    kind: UndoableKind[Any], an_action: Callable[[], Action],
    dont_care_its: ChangeKind[Any, Any], dont_care_asked: object
) -> None:
    # Taken for one with nothing to plan, an action is claimed with no plan, and its write
    # has nothing to compare the estate with.
    Scenario() \
        .given(action := an_action()) \
        .when(
            lambda: kind_planning(action)
        ) \
        .then(
            _it_is_a(type(kind))
        )


# ---- waiting for a change to arrive ----


@pytest.mark.unit
def test_an_action_arrives_as_its_own_kind_says() -> None:
    # What the walk binds once over its read tier, before it knows which
    # action it will take. One window that the two answers differ on, so an
    # arrival that asked the wrong kind - or one kind for both - cannot pass.
    a_split_fleet = a_rollout_reporting(
        wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE, updated=HALF_THE_FLEET
    )

    Scenario() \
        .given(a_split_fleet) \
        .when(lambda: {
            "a rollback": arrival_of(
                RollBackDeployment(service=SOME_OTHER_SERVICE), None,
                rollouts=a_split_fleet
            )(),
            "a flag": arrival_of(
                an_action_setting(SOME_FLAG, enabled=True), None,
                rollouts=a_split_fleet
            )()
        }) \
        .then(each_kind_waits_for({
            "a rollback": Arrival.STILL_ARRIVING,
            "a flag": Arrival.ARRIVED
        }))


@pytest.mark.unit
def test_a_flag_and_no_other_kind_waits_as_long_as_the_deployment_says() -> None:
    # How long is said once, where the walk is put together, before it is known which
    # action it will take. A restart taken by the same walk waits for its pods alone.
    as_long_as_it_is_held = timedelta(minutes=2)
    each_action: dict[str, Action] = {
        "a flag": an_action_setting(SOME_FLAG, enabled=True),
        "a restart": an_action_restarting(SOME_SERVICE)
    }

    Scenario() \
        .given(
            kinds := kind_of_where_a_flag_takes(as_long_as_it_is_held, now=lambda: ACTION_TIME),
            a_finished_fleet := a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE, updated=SOME_FLEET_SIZE
            )
        ) \
        .when(lambda: {
            name: arrival_of(action, None, rollouts=a_finished_fleet, kinds=kinds)()
            for name, action in each_action.items()
        }) \
        .then(each_kind_waits_for({
            "a flag": Arrival.STILL_ARRIVING,
            "a restart": Arrival.ARRIVED
        }))


# Each change that leaves something behind, as its put-back is waited for.
A_FLAG_PUT_BACK = FlagUndo(flag=SOME_FLAG, was_enabled=True)
A_ROLLBACK_PUT_BACK = DeploymentRollbackUndo(
    service=SOME_OTHER_SERVICE, was_on=DeploymentRef(id="7", revision="b2"),
    rolled_back_to=DeploymentRef(id="6", revision="a1"), was_reconciling_itself=True,
    deployed_as=None
)
A_SCALE_OUT_PUT_BACK = ReplicaUndo(
    service=SOME_OTHER_SERVICE, was_replicas=THE_COUNT_IT_WAS_RUNNING,
    replicas_asked_for=2 * THE_COUNT_IT_WAS_RUNNING, was_reconciling_itself=True,
    deployed_as=None
)
AN_AUTOSCALER_PUT_BACK = AutoscalerUndo(
    service=SOME_OTHER_SERVICE, was_min_replicas=2, min_replicas_asked_for=8,
    was_reconciling_itself=True,
    deployed_as=None
)
A_CARD_LET_GO = AcceleratorPinUndo(
    service=SOME_OTHER_SERVICE, was_pinned_to=None, pinned_to="V100",
    was_reconciling_itself=True,
    deployed_as=None
)
# Before the last of the replicas a scale-out added has gone.
ONE_TOO_MANY = THE_COUNT_IT_WAS_RUNNING + 1


@pytest.mark.unit
@pytest.mark.parametrize(("put_back", "rollout", "arrival"), [
    pytest.param(A_ROLLBACK_PUT_BACK, {"updated": 1}, Arrival.STILL_ARRIVING,
                 id="a-rollback-half-way"),
    pytest.param(A_ROLLBACK_PUT_BACK, {"unavailable": 1}, Arrival.STILL_ARRIVING,
                 id="a-rollback-not-all-available"),
    pytest.param(A_ROLLBACK_PUT_BACK, {}, Arrival.ARRIVED, id="a-rollback-there"),
    pytest.param(A_ROLLBACK_PUT_BACK, {"unavailable": 1, "failed": True},
                 Arrival.WILL_NOT_ARRIVE, id="a-rollback-that-cannot-finish"),
    # Every replica is still converged on the revision the put-back is to leave.
    pytest.param(A_ROLLBACK_PUT_BACK, {"last_sync": PlatformSync.UNDER_WAY},
                 Arrival.STILL_ARRIVING, id="a-rollback-whose-sync-is-under-way"),
    pytest.param(A_ROLLBACK_PUT_BACK, {"last_sync": PlatformSync.NOT_APPLIED},
                 Arrival.WILL_NOT_ARRIVE, id="a-rollback-whose-sync-failed"),
    # Enough replicas already, which is all the scale-out itself waited for.
    pytest.param(A_SCALE_OUT_PUT_BACK, {"serving": ONE_TOO_MANY, "updated": ONE_TOO_MANY},
                 Arrival.STILL_ARRIVING, id="a-scale-out-with-one-too-many"),
    pytest.param(A_SCALE_OUT_PUT_BACK, {}, Arrival.ARRIVED, id="a-scale-out-gone"),
    # Asking for fewer creates no replica, so one unavailable is the incident's own.
    pytest.param(A_SCALE_OUT_PUT_BACK, {"unavailable": 1}, Arrival.ARRIVED,
                 id="a-scale-out-not-all-available"),
    pytest.param(A_SCALE_OUT_PUT_BACK, {"awaiting": True}, Arrival.STILL_ARRIVING,
                 id="a-scale-out-not-looked-at"),
    pytest.param(A_SCALE_OUT_PUT_BACK,
                 {"serving": ONE_TOO_MANY, "updated": ONE_TOO_MANY, "failed": True},
                 Arrival.STILL_ARRIVING, id="a-scale-out-one-too-many-that-failed"),
    pytest.param(A_SCALE_OUT_PUT_BACK, {"last_sync": PlatformSync.UNDER_WAY}, Arrival.ARRIVED,
                 id="a-scale-out-beside-a-sync-under-way"),
    pytest.param(A_CARD_LET_GO, {"updated": 1}, Arrival.STILL_ARRIVING, id="a-card-half-way"),
    pytest.param(A_CARD_LET_GO, {}, Arrival.ARRIVED, id="a-card-let-go"),
    pytest.param(A_CARD_LET_GO, {"unavailable": 1}, Arrival.STILL_ARRIVING,
                 id="a-card-not-all-available"),
    pytest.param(A_CARD_LET_GO, {"unavailable": 1, "failed": True}, Arrival.WILL_NOT_ARRIVE,
                 id="a-card-that-cannot-finish"),
    # No sync wrote the card, so somebody else's says nothing of it.
    pytest.param(A_CARD_LET_GO, {"last_sync": PlatformSync.NOT_APPLIED}, Arrival.ARRIVED,
                 id="a-card-after-a-failed-sync"),
    pytest.param(A_CARD_LET_GO, {"last_sync": PlatformSync.UNDER_WAY}, Arrival.ARRIVED,
                 id="a-card-beside-a-sync-under-way"),
    pytest.param(A_CARD_LET_GO, {"updated": 1, "last_sync": PlatformSync.UNDER_WAY},
                 Arrival.STILL_ARRIVING, id="a-card-half-way-beside-a-sync-under-way")
])
def test_a_put_back_a_deployment_carries_waits_for_its_own_count(
        put_back: UndoDescriptor, rollout: dict[str, Any], arrival: Arrival) -> None:
    Scenario() \
        .given(rollouts := _a_fleet_s_rollout(**rollout)) \
        .when(lambda: put_back_arrival_of(put_back, rollouts=rollouts)()) \
        .then(all_of(the_answer_was(arrival),
                     was_asked(rollouts, [call(SOME_OTHER_SERVICE)])))


@pytest.mark.unit
@pytest.mark.parametrize("put_back", [
    pytest.param(A_FLAG_PUT_BACK, id="flag"),
    pytest.param(AN_AUTOSCALER_PUT_BACK, id="autoscaler")
])
def test_a_put_back_nothing_converges_on_is_in_force_at_once(put_back: UndoDescriptor) -> None:
    Scenario() \
        .given(rollouts := _a_fleet_s_rollout(awaiting=True)) \
        .when(lambda: put_back_arrival_of(put_back, rollouts=rollouts)()) \
        .then(all_of(the_answer_was(Arrival.ARRIVED), was_asked(rollouts, [])))


@pytest.mark.unit
def test_a_flag_put_back_on_a_service_that_holds_its_flags_takes_as_long_as_one_written() -> None:
    clock = AClockSleptOn(ACTION_TIME)
    a_flag_takes = timedelta(seconds=10)

    def looked_at_before_and_after() -> list[Arrival]:
        in_force = put_back_arrival_of(
            A_FLAG_PUT_BACK, rollouts=_a_fleet_s_rollout(),
            undoing_kinds=undoing_kind_where_a_flag_takes(a_flag_takes, now=clock.now)
        )
        before = in_force()
        clock.sleep(a_flag_takes.total_seconds())

        return [before, in_force()]

    Scenario() \
        .when(looked_at_before_and_after) \
        .then(the_answer_was([Arrival.STILL_ARRIVING, Arrival.ARRIVED]))


@pytest.mark.unit
def test_an_arrival_is_told_what_the_write_left_behind() -> None:
    # Only the record of the write holds the count that was asked for.
    Scenario() \
        .given(
            fewer_than_were_asked_for := a_rollout_reporting(
                wanted=HALF_THE_FLEET, serving=HALF_THE_FLEET, updated=HALF_THE_FLEET
            )
        ) \
        .when(
            lambda: arrival_of(
                ScaleOut(service=SOME_OTHER_SERVICE),
                a_scale_out_left_behind(asked_for=SOME_FLEET_SIZE),
                rollouts=fewer_than_were_asked_for
            )()
        ) \
        .then(the_arrival_is(Arrival.TAKEN_BACK))


# ---- putting a change back ----


@pytest.mark.unit
@pytest.mark.parametrize(("dont_care_kind", "a_descriptor", "write", "a_whole_restore"),
                         EVERY_WHOLE_RESTORE)
def test_a_change_is_put_back_by_the_kind_that_made_it(
    dont_care_kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor], write: str,
    a_whole_restore: Callable[[], MagicMock]
) -> None:
    # `undo_change` is what both callers hold - a refuted action and a withdrawn
    # incident - and all it adds to the kinds is which of them it asks. A
    # change sent to another kind's undo would reach a write that has nothing to
    # do with it, and every other part of the way back here is a spy nobody calls.
    restore = a_whole_restore()

    Scenario() \
        .given(descriptor := a_descriptor()) \
        .when(
            lambda: undo_change(descriptor,
                                the_way_back(**{write: restore}))
        ) \
        .then(all_of(
            it_reports(Undone.RESTORED),
            _the_restore_was_used(restore, descriptor)
        ))


def _it_is_a(expected: type) -> Assertion[object]:
    def assertion(kind: object) -> bool:
        if not isinstance(kind, expected):
            raise AssertionError(
                f"Expected a [{expected.__name__}], got [{type(kind).__name__}]."
            )

        return True

    return assertion


def _the_restore_was_used(restore: MagicMock,
                          descriptor: UndoDescriptor) -> Assertion[UndoAttempt]:
    """The put-back written, once, of this very change: handed whole, or for a
    flag planned from it."""
    def assertion(_attempt: UndoAttempt) -> bool:
        of_what = [asked.args[1] for asked in restore.call_args_list]
        subjects = [handed.descriptor.flag if isinstance(handed, Planned) else handed
                    for handed in of_what]
        expected = descriptor.flag if isinstance(descriptor, FlagUndo) else descriptor

        if subjects != [expected]:
            raise AssertionError(
                f"Expected [{expected}] put back once, through its own kind's row, got "
                f"{restore.call_args_list}."
            )

        return True

    return assertion


def _a_fleet_s_rollout(*,
                       serving: int = THE_COUNT_IT_WAS_RUNNING,
                       updated: int = THE_COUNT_IT_WAS_RUNNING,
                       unavailable: int = 0,
                       failed: bool = False,
                       awaiting: bool = False,
                       last_sync: PlatformSync | None = None) -> MagicMock:
    """A platform answering with one rollout of a deployment asked to run the count it was
    running before Argus changed it."""
    rollouts = cast(MagicMock, create_autospec(RolloutReader, instance=True))
    rollouts.return_value = RolloutProgress(
        replicas_wanted=THE_COUNT_IT_WAS_RUNNING, replicas_serving=serving,
        replicas_updated=updated, replicas_unavailable=unavailable, has_failed=failed,
        is_awaiting_the_platform=awaiting, last_sync=last_sync
    )

    return rollouts


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "a_plan", "its"), EVERY_KIND_OF_PLANNED_WRITE)
def test_a_change_as_recorded_is_the_change_its_write_performed(
    kind: UndoableKind[Any], an_action: Callable[[], Action],
    a_plan: Callable[[], Planned[Any]], its: ChangeKind[Any, Any]
) -> None:
    # What a resumed walk holds of a change it did not make is the action and
    # the row's way back. Rebuilt from those, it is what the write produced -
    # the same words and the same way back - so a change watched or put back by
    # a walk that did not make it is said as the walk that made it said it.
    the_action = an_action()
    some_change_made = a_plan().descriptor
    as_its_write_performed_it = kind.perform(
        the_action, a_plan(), the_writes(make=a_call_answering(its, some_change_made))
    )

    Scenario() \
        .given(
            the_action
        ) \
        .when(
            lambda: performed_as_recorded(the_action, some_change_made)
        ) \
        .then(
            the_answer_was(as_its_write_performed_it)
        )


@pytest.mark.unit
def test_a_change_as_recorded_is_said_by_the_kind_that_made_it() -> None:
    # Whose words are the kind's that made the change, found by the change -
    # the way a change is put back by the kind that made it.
    some_change_made = an_undo_descriptor_for(SOME_FLAG)
    some_words_for_it = "set the kuki flag the buki way"

    Scenario() \
        .given(
            a_kind := _a_kind_saying(some_words_for_it)
        ) \
        .when(
            lambda: performed_as_recorded(an_action_setting(SOME_FLAG, enabled=True),
                                          some_change_made,
                                          undoing_kinds=lambda dont_care_descriptor: a_kind)
        ) \
        .then(
            the_answer_was(Performed(said=some_words_for_it, undo_descriptor=some_change_made))
        )


def _a_kind_saying(words: str) -> MagicMock:
    """A kind of change whose words for any change are `words`."""
    kind: MagicMock = create_autospec(UndoableKind, instance=True)
    kind.said.return_value = words

    return kind


@pytest.mark.unit
@pytest.mark.parametrize(("dont_care_kind", "a_plan", "check", "asked"), EVERY_KIND_OF_CHECK)
def test_whether_a_change_is_still_argus_s_is_asked_by_the_kind_that_made_it(
    dont_care_kind: UndoableKind[Any], a_plan: Callable[[], Planned[Any]], check: str,
    asked: WhatTheReadIsAsked
) -> None:
    # A resumed walk holds the claim's plan and the row's way back, and nothing
    # saying which kind made the change but the way back itself - so the change
    # finds its kind, as it does to be put back, and is asked after through that
    # kind's own read: another's row beside it is another kind's question.
    the_plan = a_plan()
    the_answer = ChangeFound(still_argus_s=True)

    Scenario() \
        .given(
            asking := a_check_answering(the_answer)
        ) \
        .when(
            lambda: still_argus_s(the_plan,
                                  the_plan.descriptor,
                                  writes=the_writes(**{check: asking}))
        ) \
        .then(all_of(
            asked_as_its_read_needs(asking, asked(the_plan, the_plan.descriptor)),
            the_answer_was(the_answer)
        ))
