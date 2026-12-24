"""Putting back a change nobody can account for.

A claim its worker never answered, or a write whose answer was lost, leaves a
plan and nobody who can say whether it was carried out. The plan is what the
estate is asked with, and never what is put back: handed to a put-back, the plan
of a change that never landed turns back on a sync somebody else switched off.

What a put-back does once it is asked for is the kinds' (`test_kinds.py`). Here
it is which one is asked for, on which record, and what is said of it where the
kind's own words would claim a change nobody made.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any
from unittest.mock import MagicMock, call

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    one_record_was_logged,
)
from core import RunLost
from core.replay import Replay, ReplayEntry
from mitigation import UndoAttempt, Undone, undo_unaccounted_change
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
    ChangeKind,
    ChangeRefused,
    DeploymentRef,
    DeploymentRestored,
    DeploymentRollbackUndo,
    FlagUndo,
    Made,
    NotMade,
    ReplicaUndo,
    UndoDescriptor,
    a_change_made_since,
    with_what_it_left,
)

from mitigation_test.framework.builders import (
    ACTION_TIME,
    DONT_CARE_INCIDENT_ID,
    a_call_answering,
    a_call_raising,
    a_plan_of,
    receipts_nobody_reads,
    the_way_back,
    the_writes,
)

SOME_FLAG = "monthly-spend-feature"
SOME_APPLICATION = "io-shop"

THE_COUNT_IT_WAS_RUNNING = 3
THE_COUNT_ARGUS_ASKED_FOR = 6
# Where an autoscaler had moved the count to by the time of the write: what tells
# the write's own record apart from the plan it was made from.
THE_COUNT_THE_WRITE_FOUND = THE_COUNT_IT_WAS_RUNNING + 1

# What the tier says where it refuses, in its own words.
SOME_FINDING = "[io-shop] is asked to run [9] replicas"
WHY_NOBODY_CAN_SAY = "the platform would not answer"

# Where this module logs from.
ASKING_AFTER_IT = "mitigation.unaccounted"

NOT_THERE = ("was found without the change Argus had set out to make, so nothing was put "
             "back")
ONLY_THE_SYNC_WAS_OFF = ("was not changed, and its automated sync, which Argus had suspended "
                         "to change it, was restored")

# Every kind of change made to the deployment platform: its row, the change as it
# was planned, the change as its write recorded it - which differs from the plan,
# so a case can tell which of the two was put back - and the tier's answer where
# it put the whole of it back.
EVERY_CHANGE_TO_THE_PLATFORM = [
    pytest.param(ROLLBACKS, lambda: a_rollback(), lambda: a_rollback(written_at=ACTION_TIME),
                 lambda: DeploymentRestored(revision_put_back=True, reconciliation_put_back=True),
                 id="rollback"),
    pytest.param(SCALE_OUTS, lambda: a_scale_out(),
                 lambda: a_scale_out(was_replicas=THE_COUNT_THE_WRITE_FOUND),
                 lambda: CapacityRestored(count_put_back=True, reconciliation_put_back=True),
                 id="scale-out"),
    pytest.param(AUTOSCALER_PINS, lambda: an_autoscaler_pin(),
                 lambda: an_autoscaler_pin(written_at=ACTION_TIME),
                 lambda: AutoscalingRestored(floor_put_back=True, reconciliation_put_back=True),
                 id="autoscaler-pin"),
    pytest.param(ACCELERATOR_PINS, lambda: a_card_pin(),
                 lambda: a_card_pin(written_at=ACTION_TIME),
                 lambda: AcceleratorPinRestored(pin_put_back=True, reconciliation_put_back=True),
                 id="card-pin")
]

# A change of each of the two sorts, with its row, its subject, and what is said
# of the reconciliation where nothing of Argus's stops it: a flag suspends none,
# so nothing is said of one.
A_CHANGE_OF_EACH_SORT = [
    pytest.param(SCALE_OUTS, lambda: a_scale_out(), SOME_APPLICATION, True, id="platform"),
    pytest.param(FLAG_CHANGES, lambda: a_flag_change(), SOME_FLAG, None, id="flag")
]


@pytest.mark.unit
@pytest.mark.parametrize(("its", "as_planned", "as_made", "whole"), EVERY_CHANGE_TO_THE_PLATFORM)
def test_a_change_found_made_is_put_back_as_the_estate_says_it_was_made(
    its: ChangeKind[Any, Any],
    as_planned: Callable[[], UndoDescriptor],
    as_made: Callable[[], UndoDescriptor],
    whole: Callable[[], object]
) -> None:
    # As it was made and not as it was planned: an autoscaler moves a count
    # between the two, and the plan's is one the deployment had left by then.
    Scenario() \
        .given(
            the_plan := a_plan_of(as_planned()),
            asked := a_call_answering(its, Made(descriptor=as_made(), made_at=ACTION_TIME)),
            put_back := a_call_answering(its, whole())
        ) \
        .when(
            lambda: undo_unaccounted_change(
                the_plan, None,
                writes=the_writes(was_made=asked), putting_back=the_way_back(put_back=put_back),
                replay=receipts_nobody_reads()
            )
        ) \
        .then(all_of(
            _it_came_to(Undone.RESTORED),
            _it_was_asked_once_for(asked, its, the_plan),
            _it_was_asked_once_for(put_back, its, as_made()),
            _its_sync_was_said_to_be_back(expected=True)
        ))


@pytest.mark.unit
def test_a_flag_change_found_made_is_put_back_from_when_the_provider_says_it_was_made() -> None:
    # The plan carries no moment of the change, and without one a flag is never
    # written: whether anybody changed it since could not be asked.
    Scenario() \
        .given(
            the_plan := a_plan_of(a_flag_change(written_at=None)),
            asked := a_call_answering(FLAG_CHANGES, Made(
                descriptor=a_flag_change(written_at=ACTION_TIME), made_at=ACTION_TIME)),
            way_back := the_way_back()
        ) \
        .when(
            lambda: undo_unaccounted_change(
                the_plan, None, writes=the_writes(was_made=asked), putting_back=way_back,
                replay=receipts_nobody_reads()
            )
        ) \
        .then(all_of(
            _it_came_to(Undone.RESTORED),
            _it_says("was put back ON"),
            _it_was_asked_once_for(asked, FLAG_CHANGES, the_plan)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("its", "as_planned", "dont_care_as_made", "whole"),
                         EVERY_CHANGE_TO_THE_PLATFORM)
def test_a_change_not_made_has_only_the_suspension_made_for_it_lifted(
    its: ChangeKind[Any, Any],
    as_planned: Callable[[], UndoDescriptor],
    dont_care_as_made: Callable[[], UndoDescriptor],
    whole: Callable[[], object]
) -> None:
    # Argus suspends the sync first, so a worker can die with that much done and
    # no more. The put-back's own words would say a count was put back, on an
    # account whose deployment never had another.
    Scenario() \
        .given(
            what_stands := as_planned(),
            put_back := a_call_answering(its, whole())
        ) \
        .when(
            lambda: undo_unaccounted_change(
                a_plan_of(as_planned()), None,
                writes=the_writes(
                    was_made=a_call_answering(its, NotMade(left_behind=what_stands))),
                putting_back=the_way_back(put_back=put_back),
                replay=receipts_nobody_reads()
            )
        ) \
        .then(all_of(
            _it_came_to(Undone.RESTORED),
            _it_says(ONLY_THE_SYNC_WAS_OFF),
            _it_was_asked_once_for(put_back, its, what_stands),
            _its_sync_was_said_to_be_back(expected=True)
        ))


@pytest.mark.unit
def test_a_suspension_lifted_under_an_autoscaler_is_not_said_as_a_count_left_to_it() -> None:
    # That ending belongs to a scale-out that was made, and none was.
    Scenario() \
        .given(
            put_back := a_call_answering(SCALE_OUTS, CapacityRestored(
                count_put_back=True, reconciliation_put_back=True,
                count_left_to_its_autoscaler=True))
        ) \
        .when(
            lambda: undo_unaccounted_change(
                a_plan_of(a_scale_out()), None,
                writes=the_writes(was_made=a_call_answering(
                    SCALE_OUTS, NotMade(left_behind=a_scale_out()))),
                putting_back=the_way_back(put_back=put_back),
                replay=receipts_nobody_reads()
            )
        ) \
        .then(all_of(
            _it_says(ONLY_THE_SYNC_WAS_OFF),
            _it_ends_no_other_way()
        ))


@pytest.mark.unit
def test_a_suspension_that_could_not_be_lifted_says_what_stood_in_the_way() -> None:
    Scenario() \
        .given(
            put_back := a_call_raising(SCALE_OUTS, RuntimeError(WHY_NOBODY_CAN_SAY))
        ) \
        .when(
            lambda: undo_unaccounted_change(
                a_plan_of(a_scale_out()), None,
                writes=the_writes(was_made=a_call_answering(
                    SCALE_OUTS, NotMade(left_behind=a_scale_out()))),
                putting_back=the_way_back(put_back=put_back),
                replay=receipts_nobody_reads()
            )
        ) \
        .then(all_of(
            _it_came_to(Undone.NOT_ESTABLISHED),
            _it_mentions(WHY_NOBODY_CAN_SAY)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("its", "as_planned", "subject", "sync_is_back"), A_CHANGE_OF_EACH_SORT)
def test_a_change_not_made_with_nothing_standing_owes_nothing_back(
    its: ChangeKind[Any, Any],
    as_planned: Callable[[], UndoDescriptor],
    subject: str,
    *,
    sync_is_back: bool | None
) -> None:
    # Not left as found, which says it was changed since, and not put back, which
    # says something was. Nor said never to have been made: a flag Argus switched
    # and put back is answered the same way.
    Scenario() \
        .given(
            way_back := the_way_back()
        ) \
        .when(
            lambda: undo_unaccounted_change(
                a_plan_of(as_planned()), None,
                writes=the_writes(was_made=a_call_answering(its, NotMade(left_behind=None))),
                putting_back=way_back, replay=receipts_nobody_reads()
            )
        ) \
        .then(all_of(
            _it_came_to(Undone.NO_UNDO_WAS_OWED),
            _it_is_about(subject),
            _it_says(NOT_THERE),
            _its_sync_was_said_to_be_back(expected=sync_is_back),
            _nothing_was_put_back(way_back)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("its_own_change_landed", [True, False],
                         ids=["the-change-landed", "only-the-suspension-landed"])
def test_a_change_somebody_overtook_is_put_back_on_what_the_refusal_says_landed(
    *, its_own_change_landed: bool
) -> None:
    # Whichever half had landed, the put-back is what tells Argus's value from a
    # person's, so it is asked - and its words are the ones said.
    what_landed = a_scale_out(was_replicas=THE_COUNT_THE_WRITE_FOUND)
    refused = ChangeRefused(a_change_made_since(SOME_FINDING, what_landed,
                                                performed=its_own_change_landed))

    Scenario() \
        .given(
            put_back := a_call_answering(SCALE_OUTS, CapacityRestored(
                count_put_back=False, reconciliation_put_back=False, left_because=SOME_FINDING,
                reconciliation_still_suspended=True))
        ) \
        .when(
            lambda: undo_unaccounted_change(
                a_plan_of(a_scale_out()), None,
                writes=the_writes(was_made=a_call_raising(SCALE_OUTS, refused)),
                putting_back=the_way_back(put_back=put_back),
                replay=receipts_nobody_reads()
            )
        ) \
        .then(all_of(
            _it_came_to(Undone.LEFT_STANDING),
            _it_was_asked_once_for(put_back, SCALE_OUTS, what_landed),
            _it_mentions("left as it was found")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("its", "as_planned", "subject", "sync_is_back"), A_CHANGE_OF_EACH_SORT)
def test_a_change_somebody_overtook_with_nothing_of_argus_s_there_is_left_as_found(
    its: ChangeKind[Any, Any],
    as_planned: Callable[[], UndoDescriptor],
    subject: str,
    caplog: pytest.LogCaptureFixture,
    *,
    sync_is_back: bool | None
) -> None:
    # The case the plan must never be put back in: a sync that is off is off
    # because a person switched it off, and the plan says it was on.
    refused = ChangeRefused(a_change_made_since(SOME_FINDING, None, performed=False))

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            way_back := the_way_back()
        ) \
        .when(
            lambda: undo_unaccounted_change(
                a_plan_of(as_planned()), as_planned(),
                writes=the_writes(was_made=a_call_raising(its, refused)),
                putting_back=way_back, replay=receipts_nobody_reads()
            )
        ) \
        .then(all_of(
            _it_came_to(Undone.LEFT_AS_FOUND),
            _it_is_about(subject),
            _it_says(f"was left as found: {SOME_FINDING}"),
            _its_sync_was_said_to_be_back(expected=sync_is_back),
            _nothing_was_put_back(way_back),
            one_record_was_logged(caplog, ASKING_AFTER_IT, logging.INFO,
                                  "unaccounted change left as found",
                                  values={"subject": subject})
        ))


@pytest.mark.unit
def test_what_the_answer_says_was_left_is_put_back_before_what_the_row_keeps() -> None:
    # Some refusals that cannot say whether the change was made still say what
    # stands, and they read the estate later than whatever wrote the row.
    what_the_row_keeps = a_scale_out()
    what_the_answer_says = a_scale_out(was_replicas=THE_COUNT_THE_WRITE_FOUND)
    refused = ChangeRefused(with_what_it_left(WHY_NOBODY_CAN_SAY, what_the_answer_says))

    Scenario() \
        .given(
            put_back := a_call_answering(SCALE_OUTS, CapacityRestored(
                count_put_back=True, reconciliation_put_back=True))
        ) \
        .when(
            lambda: undo_unaccounted_change(
                a_plan_of(a_scale_out()), what_the_row_keeps,
                writes=the_writes(was_made=a_call_raising(SCALE_OUTS, refused)),
                putting_back=the_way_back(put_back=put_back),
                replay=receipts_nobody_reads()
            )
        ) \
        .then(
            _it_was_asked_once_for(put_back, SCALE_OUTS, what_the_answer_says)
        )


@pytest.mark.unit
def test_what_the_row_keeps_is_put_back_though_nobody_can_say_the_change_was_made(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A refusal said that much was out there. Said as put back, and with what
    # nobody could read beside it, since a person may still have to look.
    what_the_row_keeps = a_scale_out()

    Scenario() \
        .given(
            put_back := a_call_answering(SCALE_OUTS, CapacityRestored(
                count_put_back=True, reconciliation_put_back=True))
        ) \
        .when(
            lambda: undo_unaccounted_change(
                a_plan_of(a_scale_out()), what_the_row_keeps,
                writes=the_writes(was_made=a_call_raising(
                    SCALE_OUTS, RuntimeError(WHY_NOBODY_CAN_SAY))),
                putting_back=the_way_back(put_back=put_back),
                replay=receipts_nobody_reads()
            )
        ) \
        .then(all_of(
            _it_came_to(Undone.RESTORED),
            _it_was_asked_once_for(put_back, SCALE_OUTS, what_the_row_keeps),
            _it_says(f"was put back as Argus found it, though whether its change was made "
                     f"could not be read ({WHY_NOBODY_CAN_SAY})"),
            one_record_was_logged(caplog, ASKING_AFTER_IT, logging.WARNING,
                                  "whether an unaccounted change was made could not be read",
                                  values={"subject": SOME_APPLICATION}, failure=RuntimeError)
        ))


@pytest.mark.unit
def test_what_the_row_keeps_left_as_somebody_set_it_is_said_in_the_put_back_s_words() -> None:
    Scenario() \
        .given(
            put_back := a_call_answering(SCALE_OUTS, CapacityRestored(
                count_put_back=False, reconciliation_put_back=False, left_because=SOME_FINDING,
                reconciliation_still_suspended=False))
        ) \
        .when(
            lambda: undo_unaccounted_change(
                a_plan_of(a_scale_out()), a_scale_out(),
                writes=the_writes(was_made=a_call_raising(
                    SCALE_OUTS, RuntimeError(WHY_NOBODY_CAN_SAY))),
                putting_back=the_way_back(put_back=put_back),
                replay=receipts_nobody_reads()
            )
        ) \
        .then(all_of(
            _it_came_to(Undone.LEFT_AS_FOUND),
            _it_says(f"was left as found: {SOME_FINDING}")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("its", "as_planned", "subject", "of_its_sync"), [
    pytest.param(SCALE_OUTS, lambda: a_scale_out(), SOME_APPLICATION,
                 ", and its automated sync may still be suspended", id="syncing-itself"),
    # Stopped by somebody else, before Argus came.
    pytest.param(SCALE_OUTS, lambda: a_scale_out(was_reconciling_itself=False),
                 SOME_APPLICATION, "", id="stopped-already"),
    pytest.param(FLAG_CHANGES, lambda: a_flag_change(), SOME_FLAG, "", id="flag")
])
def test_a_change_nobody_can_say_was_made_with_nothing_known_left_is_not_put_back(
    its: ChangeKind[Any, Any],
    as_planned: Callable[[], UndoDescriptor],
    subject: str,
    of_its_sync: str
) -> None:
    # The plan is all there is, and it is not put back. Nor is anybody told that
    # the sync is back: Argus may have stopped it, and nobody can say.
    Scenario() \
        .given(
            way_back := the_way_back()
        ) \
        .when(
            lambda: undo_unaccounted_change(
                a_plan_of(as_planned()), None,
                writes=the_writes(was_made=a_call_raising(
                    its, RuntimeError(WHY_NOBODY_CAN_SAY))),
                putting_back=way_back, replay=receipts_nobody_reads()
            )
        ) \
        .then(all_of(
            _it_came_to(Undone.NOT_ESTABLISHED),
            _it_is_about(subject),
            _it_says(f"may have been changed: whether it was could not be read "
                     f"({WHY_NOBODY_CAN_SAY}){of_its_sync}"),
            _its_sync_was_said_to_be_back(expected=None),
            _nothing_was_put_back(way_back)
        ))


@pytest.mark.unit
def test_a_question_refused_because_the_run_was_lost_is_raised_rather_than_answered() -> None:
    # Another claim walks the incident now, and what becomes of its changes is
    # that claim's to say.
    dont_care_why = "a newer claim holds this run"

    Scenario() \
        .given(
            the_run_was_lost := a_call_raising(SCALE_OUTS, RunLost(dont_care_why)),
            way_back := the_way_back()
        ) \
        .when(attempting(
            lambda: undo_unaccounted_change(
                a_plan_of(a_scale_out()), a_scale_out(),
                writes=the_writes(was_made=the_run_was_lost), putting_back=way_back,
                replay=receipts_nobody_reads()
            ),
            even=RunLost
        )) \
        .then(all_of(
            an_error_was_raised(RunLost),
            _nothing_was_put_back(way_back)
        ))


@pytest.mark.unit
def test_the_question_and_the_put_back_each_leave_a_receipt_under_the_incident() -> None:
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            asked := a_call_answering(SCALE_OUTS, Made(descriptor=a_scale_out(),
                                                       made_at=ACTION_TIME)),
            put_back := a_call_answering(SCALE_OUTS, CapacityRestored(
                count_put_back=True, reconciliation_put_back=True))
        ) \
        .when(
            lambda: undo_unaccounted_change(
                a_plan_of(a_scale_out()), None,
                writes=the_writes(was_made=asked), putting_back=the_way_back(put_back=put_back),
                replay=Replay(DONT_CARE_INCIDENT_ID, receipts.take)
            )
        ) \
        .then(
            _the_receipts_filed_are(receipts, [
                (DONT_CARE_INCIDENT_ID, SCALE_OUTS.was_made.name),
                (DONT_CARE_INCIDENT_ID, SCALE_OUTS.put_back.name)
            ])
        )


def a_scale_out(*, was_replicas: int = THE_COUNT_IT_WAS_RUNNING,
                was_reconciling_itself: bool = True) -> ReplicaUndo:
    return ReplicaUndo(application=SOME_APPLICATION, was_replicas=was_replicas,
                       was_reconciling_itself=was_reconciling_itself,
                       replicas_asked_for=THE_COUNT_ARGUS_ASKED_FOR)


def a_rollback(*, written_at: datetime | None = None) -> DeploymentRollbackUndo:
    return DeploymentRollbackUndo(
        application=SOME_APPLICATION,
        was_on=DeploymentRef(id="2", revision="0d8e826225f0de73958a8a8dd3d867b2ae249e72"),
        rolled_back_to=DeploymentRef(id="1",
                                     revision="544cef36a8eaf45c5b030c3d5c21473d8176cef3"),
        was_reconciling_itself=True,
        written_at=written_at
    )


def an_autoscaler_pin(*, written_at: datetime | None = None) -> AutoscalerUndo:
    return AutoscalerUndo(application=SOME_APPLICATION,
                          was_min_replicas=THE_COUNT_IT_WAS_RUNNING,
                          min_replicas_asked_for=THE_COUNT_ARGUS_ASKED_FOR,
                          was_reconciling_itself=True, written_at=written_at)


def a_card_pin(*, written_at: datetime | None = None) -> AcceleratorPinUndo:
    return AcceleratorPinUndo(application=SOME_APPLICATION, was_pinned_to=None,
                              pinned_to="Tesla-V100-SXM2-16GB", was_reconciling_itself=True,
                              written_at=written_at)


def a_flag_change(*, written_at: datetime | None = None) -> UndoDescriptor:
    """A flag Argus found on, and turned off."""
    return FlagUndo(flag=SOME_FLAG, was_enabled=True, written_at=written_at)


def _it_came_to(expected: Undone) -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if attempt.outcome is not expected:
            raise AssertionError(
                f"Expected the change to come to [{expected}], got [{attempt.outcome}]: "
                f"{attempt.detail}."
            )

        return True

    return assertion


def _it_is_about(expected: str) -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if attempt.subject != expected:
            raise AssertionError(
                f"Expected the answer to be about [{expected}], got [{attempt.subject}]."
            )

        return True

    return assertion


def _it_says(expected: str) -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if attempt.detail != expected:
            raise AssertionError(
                f"Expected the line to say [{expected}], got [{attempt.detail}]."
            )

        return True

    return assertion


def _it_mentions(expected: str) -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if expected not in attempt.detail:
            raise AssertionError(
                f"Expected the line to mention [{expected}], got [{attempt.detail}]."
            )

        return True

    return assertion


def _it_ends_no_other_way() -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if attempt.said_as is not None:
            raise AssertionError(
                f"Expected no ending of a kind's own for a change nobody made, got "
                f"[{attempt.said_as}]."
            )

        return True

    return assertion


def _its_sync_was_said_to_be_back(*, expected: bool | None) -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if attempt.reconciliation_put_back is not expected:
            raise AssertionError(
                f"Expected whether the sync is as Argus found it to be said as "
                f"[{expected}], got [{attempt.reconciliation_put_back}]."
            )

        return True

    return assertion


def _it_was_asked_once_for(asked: MagicMock,
                           its: ChangeKind[Any, Any],
                           about: object) -> Assertion[UndoAttempt]:
    """One of the tier's calls asked once, through the kind's row and about this."""
    def assertion(dont_care_attempt: UndoAttempt) -> bool:
        if asked.call_args_list != [call(its, about)]:
            raise AssertionError(
                f"Expected the tier asked once through [{its.make.name}]'s row about "
                f"[{about}], got {asked.call_args_list}."
            )

        return True

    return assertion


def _nothing_was_put_back(way_back: MagicMock) -> Assertion[object]:
    """Neither of the calls that write a put-back made: a flag's is `make`, and
    every other kind's is `put_back`."""
    def assertion(dont_care_answer: object) -> bool:
        written = [*way_back.make.call_args_list, *way_back.put_back.call_args_list]

        if written:
            raise AssertionError(f"Expected nothing put back, got {written}.")

        return True

    return assertion


def _the_receipts_filed_are(receipts: Kept[ReplayEntry],
                            expected: list[tuple[str, str]]) -> Assertion[UndoAttempt]:
    """Which incident each call was filed under and which tool it asked, in order."""
    def assertion(dont_care_attempt: UndoAttempt) -> bool:
        filed = [(entry.incident_id, entry.target) for entry in receipts.taken]

        if filed != expected:
            raise AssertionError(f"Expected the receipts {expected}, got {filed}.")

        return True

    return assertion
