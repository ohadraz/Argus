"""An attempt at a mitigation: the action the gate admitted, planned, claimed,
taken and watched, and what came of it recorded on its claim and its
candidate.

The attempt answers with the verdict it reached, or with the incident handed
over, and never with a status: where the incident stands as a result is the
walk's to draw, and drawing it here is how the same verdict came to mean two
different statuses in two places.

The claim on an action is written before the action and outlives the worker that
wrote it, so an attempt refused the claim is one resumed inside the mitigation
step. What it does next is the resume's (`test_resuming.py`): the attempt reads
the claim and hands it over, with what it was built and handed to act with, the
autonomy policy's answer and its own plan.

Before either, the action is planned: the change it will make, worked out by the
write tier from the estate as it stands, is written onto the claim, and the
action is taken on it. A plan the tier refuses is recorded as the attempt, as
the same refusal from the write was.

The steps the attempt shares with a resumed one are tested through it here and
said on their own in `test_attempt_steps.py`: what the verification wait is
handed, what the claim is told as the change is made or owed back, and what the
change is announced as.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from itertools import count
from typing import Any, Protocol, TypedDict, Unpack, cast
from unittest.mock import MagicMock, create_autospec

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
from core import RunLost, utc_now
from core.replay import CallType, Replay, ReplayEntry
from core.replay import nobody as records_nothing
from core.still_wanted import wanted_throughout
from incident_events import (
    ActionRefused,
    ActionTaken,
    Actor,
    IncidentEvent,
    PlatformUnavailable,
    Publisher,
    VerdictReached,
    nobody,
)
from investigation_contract import Hypothesis
from mitigation import (
    AttemptAnswer,
    AttemptFor,
    AttemptLedger,
    Attempts,
    ChangeMade,
    Course,
    HandedOver,
    PutBackOwed,
    Reached,
    Resuming,
    ports,
)
from mitigation.attempt_steps import AttemptCollaborators
from mitigation.autonomy import Admitted
from mitigation.resuming import ResumeTheAttempt
from mitigation_contract import (
    DEPLOYMENT_PLATFORM,
    FLAG_PROVIDER,
    Action,
    ActionProgress,
    AlreadyClaimed,
    Claimed,
    ClaimedAction,
    DiscardCacheEntries,
    FlagUndo,
    Outcome,
    Planned,
    Platform,
    Refusal,
    ReplicaUndo,
    RestartService,
    RollBackDeployment,
    ScaleOut,
    SubjectOpen,
    UndoDescriptor,
    Undone,
    Verdict,
    the_actions_through,
    why_it_was_refused,
)

from mitigation_test.framework.assertions import (
    A_PROBE,
    happened_in_order,
    it_was_handed_over_because,
    it_was_handed_the_receipts_of,
    it_was_taken_as_the_admission_of,
    no_action_was_announced,
    no_moment_of_change_is_reported,
    no_verdict_was_written,
    nothing_was_read_of_the_estate,
    nothing_was_settled,
    the_action_row_records_the_outcome,
    the_action_row_records_the_way_back,
    the_action_row_records_whether_it_was_performed,
    the_action_row_records_whether_what_it_left_is_known,
    the_action_was_dated_from,
    the_action_was_not_taken,
    the_action_was_taken_on,
    the_agents_invoked_were,
    the_candidate_was_left_untested_because,
    the_candidate_was_tested_and_settled,
    the_claim_was_advanced_to,
    the_course_taken_was,
    the_settlement,
    the_verdict_reached_is,
    the_verdict_s_line_says_why_it_was_not_performed,
)
from mitigation_test.framework.attempts import (
    DONT_CARE_FLAG,
    SOME_APPLICATION,
    SOME_MOMENT_THE_CLAIM_WAS_WRITTEN,
    SOME_MOMENT_THE_PLAN_WAS_READ,
    SOME_NOW,
    SOME_REFUSAL_AT_THE_PLAN,
    THE_ACTION_THIS_ATTEMPT_CLAIMED,
    Acting,
    a_candidate_blaming,
    a_determined_hypothesis,
    a_plan_for,
    a_plan_refused_as,
    a_random_id,
    a_resumed_attempt,
    an_action_with_an_undo_descriptor,
    an_agent_whose_answer_was_lost,
    an_attempt_at,
    an_earlier_attempt_s_claim,
    no_longer_wanted,
    noting_when_it_is_taken,
    the_action_came_back,
    the_claim_cannot_be_written,
    the_claim_is_refused_for_a_lost_run,
    the_put_back_cannot_be_owed,
    the_put_back_is_refused_for_a_lost_run,
)
from mitigation_test.framework.builders import a_clock_frozen_at, an_admission_of

SOME_FLAG_THE_CANDIDATE_BLAMES = "monthly-spend-feature"
DONT_CARE_MOMENT_IT_WAS_TAKEN = datetime(2026, 9, 4, 22, 16, tzinfo=UTC)
# The number of a candidate a later round put forward - any but the first.
SOME_LATER_CANDIDATE_S_NUMBER = 3
# What the watch found that left a change owing its put-back, in its words.
SOME_FINDING = "the rule that fired was still firing when the time it allows ran out"

# How an attempt hands an action over when the tier was asked, never answered,
# and could not be asked again without doing the thing twice.
A_CHANGE_LOST_AFTER_IT_WAS_ASKED_FOR = ("this action was asked for and its answer never came "
                                        "back, so nothing can say whether it was carried out")

# A plan nothing in a case reads, for the cases about something else.
DONT_CARE_PLAN = Planned(descriptor=FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True),
                         since=SOME_MOMENT_THE_PLAN_WAS_READ)


class _StandIns(TypedDict):
    """What an attempt is built with in every case - the publisher and the
    clock as a case about something else needs them, and named by the cases
    that mean them."""

    ledger: AttemptLedger
    take: ports.TakeAction
    plan: ports.PlanAction
    estate: Resuming
    acting_for: ports.ActingFor
    publisher: Publisher
    now: Callable[[], datetime]
    resume_with: ResumeTheAttempt


class _Instead(TypedDict, total=False):
    """Any of `_StandIns`, named by a case that builds the attempt with it
    instead."""

    ledger: AttemptLedger
    take: ports.TakeAction
    plan: ports.PlanAction
    estate: Resuming
    acting_for: ports.ActingFor
    publisher: Publisher
    now: Callable[[], datetime]
    resume_with: ResumeTheAttempt


class _StandInsWith(Protocol):
    """What `stand_ins` hands over: the stand-ins, with any a case names instead."""

    def __call__(self, **instead: Unpack[_Instead]) -> _StandIns: ...


@pytest.fixture
def stand_ins(ledger: MagicMock,
              take: MagicMock,
              estate: Resuming,
              acting_for: ports.ActingFor) -> _StandInsWith:
    """The stand-ins every case builds the attempt with, as a case about
    something else needs them: the fixtures of the same names - the ones a case
    asks for to stage or check - and, for the plan and the resume, stand-ins
    nobody checks. A case names what it builds it with instead."""
    def with_instead(**instead: Unpack[_Instead]) -> _StandIns:
        built = _StandIns(ledger=ledger, take=take, plan=_a_plan_nobody_checks(),
                          estate=estate, acting_for=acting_for, publisher=nobody,
                          now=utc_now,
                          resume_with=_a_resume_nobody_checks())
        built.update(instead)

        return built

    return with_instead


@pytest.mark.unit
def test_a_confirmed_action_reaches_confirmed(
    take: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            the_verdict_reached_is(Verdict.CONFIRMED),
            the_course_taken_was(Course.ATTEMPTED)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("verdict", [Verdict.CONFIRMED, Verdict.REFUTED])
def test_the_verdict_an_action_reached_is_logged(
    verdict: Verdict,
    take: MagicMock,
    stand_ins: _StandInsWith,
    caplog: pytest.LogCaptureFixture
) -> None:
    # What an experiment on production found. A refuted one moves no status -
    # the walk goes on to the next candidate - so without this line nothing
    # says the change was made, measured and found wanting.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            calling(lambda: the_action_came_back(take, verdict)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(
            one_record_was_logged(caplog, "mitigation.attempting", logging.INFO,
                                  "verdict reached", values={"verdict": verdict})
        )


@pytest.mark.unit
def test_what_is_recorded_is_what_the_action_acted_on_not_what_the_candidate_called_it(
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The candidate describes the fault in prose - "io-shop process heap
    # (memory_used_bytes / heap of 2048MiB limit)" is one a model wrote - and
    # the row is the account of what was changed. Recording the description
    # there leaves the write-up quoting something nobody did, and leaves the
    # per-subject cap counting a phrase that comes out different every round,
    # so a restart loop would never reach it.
    some_restarted_service = "kuki-service"
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_attempt := an_attempt_at(
                RestartService(service=some_restarted_service),
                about=a_candidate_blaming(
                    a_random_id(), "kuki heap (memory_used_bytes / heap of 2048MiB limit)"
                )
            )
        ) \
        .when(lambda: Attempts(**stand_ins(publisher=published.append)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(_the_subject_recorded_is(some_restarted_service, ledger, published))


@pytest.mark.unit
def test_the_claim_is_dated_on_the_attempt_s_clock_before_the_action_is_announced(
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The claim is written before the agent taking the action is called in,
    # and the announcement after. Dated by one reading taken at the claim, the
    # announcement put the roll-back before the agent that took it. A clock
    # that moves on every reading tells the two apart.
    published: list[IncidentEvent] = []
    readings = count()

    def a_clock_that_moves() -> datetime:
        return SOME_MOMENT_THE_CLAIM_WAS_WRITTEN + timedelta(milliseconds=400 * next(readings))

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins(publisher=published.append,
                                           now=a_clock_that_moves)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(_the_claim_is_dated_before_the_announcement(ledger, published))


@pytest.mark.unit
def test_a_refuted_action_carries_what_the_wait_judged_for_the_next_round(
    take: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # A later round is told each attempt and why it did not help. "The rule
    # kept firing" and "nothing in the window ever departed" are different
    # evidence about the cause, and the attempt's answer is the only thing
    # between the wait that judged it and the round that reads it.
    some_reason = (
        "the rule that fired was still firing when the time it allows ran out"
    )

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.REFUTED, because=some_reason)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(_the_reason_reported_is(some_reason))


@pytest.mark.unit
def test_a_refuted_action_reaches_refuted_with_the_verdict_on_its_row(
    take: MagicMock,
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.REFUTED)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            the_verdict_reached_is(Verdict.REFUTED),
            the_action_row_records_the_outcome(Verdict.REFUTED, ledger)
        ))


@pytest.mark.unit
def test_an_escalated_outcome_reaches_escalated(
    take: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.ESCALATED)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(the_verdict_reached_is(Verdict.ESCALATED))


@pytest.mark.unit
def test_an_unavailable_platform_is_published_where_the_attempt_learnt_it(
    take: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # Here because here is where it was learnt, and before the candidate that
    # follows. The stream is read as a story in the order it happened, so an
    # event explaining why later candidates went untried is only an explanation
    # if it stands before them.
    #
    # Published by the attempt rather than by the tier whose call failed: the
    # tier reported a failed call, which is not yet the fact that a platform is
    # unavailable to *this incident*, and a tier publishing against an incident
    # would be publishing about work it cannot see the shape of.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.PLATFORM_UNREACHABLE)),
            a_rollback_attempt := an_attempt_at(_a_rollback_action())
        ) \
        .when(lambda: Attempts(**stand_ins(publisher=published.append)).attempt(
            a_rollback_attempt, an_admission_of(a_rollback_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(a_rollback_attempt)
        )) \
        .then(_the_platform_was_published_as_unavailable(
            DEPLOYMENT_PLATFORM, the_actions_through(DEPLOYMENT_PLATFORM), published
        ))


@pytest.mark.unit
def test_an_escalated_action_publishes_nothing_about_a_platform(
    take: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The half that keeps the claim above honest. An attempt that published this
    # on every failure would tell a reader four actions went away whenever one
    # call was refused, and the record would be wrong about the only thing this
    # event exists to say.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.ESCALATED)),
            a_rollback_attempt := an_attempt_at(_a_rollback_action())
        ) \
        .when(lambda: Attempts(**stand_ins(publisher=published.append)).attempt(
            a_rollback_attempt, an_admission_of(a_rollback_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(a_rollback_attempt)
        )) \
        .then(_no_platform_was_published_as_unavailable(published))


@pytest.mark.unit
def test_an_unreachable_platform_is_answered_with_the_verdict(
    take: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The one fact this verdict carries that no other does, and the walk cannot
    # re-derive it later: by the time the next candidate is chosen, all that is
    # left of the attempt is a verdict, and a verdict does not say which platform
    # failed to answer. So the attempt says it where it was learnt.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.PLATFORM_UNREACHABLE)),
            a_rollback_attempt := an_attempt_at(_a_rollback_action())
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            a_rollback_attempt, an_admission_of(a_rollback_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(a_rollback_attempt)
        )) \
        .then(all_of(
            the_verdict_reached_is(Verdict.PLATFORM_UNREACHABLE),
            _the_platform_answered_as_unreachable_is(DEPLOYMENT_PLATFORM)
        ))


@pytest.mark.unit
def test_the_platform_answered_is_the_one_the_action_acted_through(
    take: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # Derived from the action, not named. The same verdict off a flag revert means
    # the flag provider is what did not answer, and an attempt that named the
    # deployment platform either way would have the walk pass over three
    # candidates that were never affected - and keep reaching for the one that
    # was.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.PLATFORM_UNREACHABLE)),
            a_flag_reverting_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            a_flag_reverting_attempt, an_admission_of(a_flag_reverting_attempt.action),
            still_wanted=wanted_throughout,
            replay=_receipts_nobody_keeps(a_flag_reverting_attempt)
        )) \
        .then(_the_platform_answered_as_unreachable_is(FLAG_PROVIDER))


@pytest.mark.unit
def test_an_escalated_action_says_nothing_about_any_platform(
    take: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The half that keeps the two above honest. An attempt that named a platform
    # on every failure would write one off whenever a single call was refused,
    # and four mitigations would go out of reach on the strength of one
    # rejection.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.ESCALATED)),
            a_rollback_attempt := an_attempt_at(_a_rollback_action())
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            a_rollback_attempt, an_admission_of(a_rollback_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(a_rollback_attempt)
        )) \
        .then(_the_platform_answered_as_unreachable_is(None))


@pytest.mark.unit
def test_the_action_row_records_the_undo_descriptor_the_write_returned(
    take: MagicMock,
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # The descriptor the write tier returned, not the one proposed: it is the
    # record of what actually changed, and it is what a human reading the
    # incident afterwards would have to act on.
    some_undo_descriptor = FlagUndo(flag=SOME_FLAG_THE_CANDIDATE_BLAMES,
                                    was_enabled=False,
                                    environment="production")

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED,
                                                 some_undo_descriptor)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(the_action_row_records_the_way_back(some_undo_descriptor, ledger))


@pytest.mark.unit
@pytest.mark.parametrize("performed", [True, False], ids=["performed", "never-performed"])
def test_the_action_row_records_whether_the_action_was_performed(
    *, performed: bool,
    take: MagicMock,
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # What says the candidate was tried where nothing was judged: a person's
    # ending stops a test before the write and during the wait alike, and only
    # the second tried the candidate.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.STOPPED, judged=False,
                                                 performed=performed)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor(),
                                        about=a_determined_hypothesis(a_random_id()))
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(the_action_row_records_whether_it_was_performed(expected=performed,
                                                              ledger=ledger))


@pytest.mark.unit
@pytest.mark.parametrize("left_behind_known", [True, False], ids=["known", "not-known"])
def test_the_action_row_records_whether_what_the_attempt_left_is_known(
    *, left_behind_known: bool,
    take: MagicMock,
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # What tells a refusal that asked for no change from one whose answer was
    # lost: both are not performed, both may carry nothing, and only the first
    # may be written up as having changed nothing.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.ESCALATED, judged=False,
                                                 performed=False,
                                                 left_behind_known=left_behind_known)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor(),
                                        about=a_determined_hypothesis(a_random_id()))
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(the_action_row_records_whether_what_it_left_is_known(
            expected=left_behind_known, ledger=ledger
        ))


@pytest.mark.unit
def test_a_candidate_passed_over_untested_keeps_why_on_its_row_and_its_line(
    take: MagicMock,
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # The tier had nowhere to take the action, so nothing was tested - and the
    # tier's own sentence is the one thing a reader of the list or the line has
    # for why this explanation was never tried. Untested, so no verdict on it.
    some_candidate = a_determined_hypothesis(a_random_id())
    some_reason = "[io-shop] has no revision before the one it is running"

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.NOT_ATTEMPTED, judged=False,
                                                 performed=False,
                                                 not_performed_because=some_reason)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor(),
                                        about=some_candidate)
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            the_candidate_was_left_untested_because(some_candidate, some_reason,
                                                    ledger),
            the_verdict_s_line_says_why_it_was_not_performed(some_reason, ledger)
        ))


@pytest.mark.unit
def test_the_action_row_and_its_line_keep_what_putting_it_back_did(
    take: MagicMock,
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # The row, so the cleanup after the incident does not put it back a second
    # time; the line, because nothing else live says the flag went back.
    some_flag_put_back = "was put back ON"

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.REFUTED,
                                                 undo_descriptor=FlagUndo(
                                                     flag=DONT_CARE_FLAG, was_enabled=True
                                                 ),
                                                 undone=Undone.RESTORED,
                                                 undone_detail=some_flag_put_back)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor(),
                                        about=a_determined_hypothesis(a_random_id()))
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(_putting_it_back_was_kept_as(Undone.RESTORED, some_flag_put_back, ledger))


@pytest.mark.unit
@pytest.mark.parametrize("reconciliation_put_back", [True, False, None],
                         ids=["its-reconciliation-came-back", "its-reconciliation-did-not",
                              "nobody-can-say"])
def test_the_action_row_keeps_whether_putting_it_back_restored_its_reconciliation(
    *, reconciliation_put_back: bool | None,
    take: MagicMock,
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # A put-back not established may have left either half of it; the row
    # keeps which, so the account does not name a stopped sync that was resumed.
    dont_care_what_it_said = "was only partly put back"

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.ESCALATED,
                                                 undo_descriptor=FlagUndo(
                                                     flag=DONT_CARE_FLAG, was_enabled=True
                                                 ),
                                                 undone=Undone.NOT_ESTABLISHED,
                                                 undone_detail=dont_care_what_it_said,
                                                 reconciliation_put_back=reconciliation_put_back)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor(),
                                        about=a_determined_hypothesis(a_random_id()))
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(
            _whether_its_reconciliation_came_back_was_kept_as(expected=reconciliation_put_back,
                                                              ledger=ledger)
        )


@pytest.mark.unit
def test_a_candidate_abandoned_mid_verification_is_not_recorded_as_tested(
    take: MagicMock,
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # Withdrawn is not a verdict about the hypothesis. The action was taken and
    # then abandoned, so nothing was measured - and marking the candidate tested
    # would leave the incident claiming an explanation was ruled out by an
    # experiment that never finished.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.STOPPED)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor(),
                                        about=a_determined_hypothesis(a_random_id()))
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(_the_candidate_learned_nothing(ledger))


@pytest.mark.unit
def test_a_candidate_nothing_was_measured_for_is_not_recorded_as_tested(
    take: MagicMock,
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # The same claim as the test above it, arriving under a word that does not
    # say so. An action whose window ran out with the service never once read
    # escalates - and so does a refutation whose change could not be put back,
    # which watched the service and found it still bad. One verdict, two
    # opposite experiments, and only the second tested anything.
    #
    # So the row is decided on what the outcome says was judged rather than on
    # the verdict. Marked tested, this candidate would be an explanation the
    # incident claims to have ruled out on no reading at all - and what reads it
    # afterwards is the memory that orders a later incident's candidates.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.ESCALATED, judged=False)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor(),
                                        about=a_determined_hypothesis(a_random_id()))
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(_the_candidate_learned_nothing(ledger))


@pytest.mark.unit
def test_an_abandoned_action_still_records_what_would_put_it_back(
    take: MagicMock,
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # The candidate learns nothing, but the action row must: the flag is still
    # changed, and the undo descriptor is the only record of what would restore
    # it. Without it the withdrawal has nothing to unwind.
    some_undo_descriptor = FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True)

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.STOPPED, some_undo_descriptor)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor(),
                                        about=a_determined_hypothesis(a_random_id()))
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(the_action_row_records_the_outcome(str(Verdict.STOPPED), ledger),
                     the_action_row_records_the_way_back(some_undo_descriptor, ledger)))


@pytest.mark.unit
def test_the_candidate_that_was_acted_on_records_what_the_attempt_settled(
    take: MagicMock,
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # An action was taken and the service was measured afterwards, so this
    # candidate was genuinely tested - and the verdict is the answer it was
    # tested for. Without it the incident records a list of explanations and no
    # sign of which one the walk was on.
    some_candidate = a_determined_hypothesis(a_random_id())

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.REFUTED)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor(),
                                        about=some_candidate)
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(the_candidate_was_tested_and_settled(some_candidate, str(Verdict.REFUTED),
                                                   ledger))


@pytest.mark.unit
def test_the_moment_an_action_was_taken_is_answered_with_the_verdict(
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # A later round is told when each attempt was made, beside the flag
    # provider's record of the same change. Dated by the moment the walk moved
    # on from it - after the verification wait - the two disagreed
    # by the length of that wait, and the round read two changes where there
    # was one.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: the_action_came_back(take, Verdict.REFUTED)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins(publisher=published.append)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(_the_answer_carries_the_moment_the_action_was_announced(published))


@pytest.mark.unit
def test_the_attempt_says_when_it_invokes_the_mitigator(
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The line the timeline and the write-up name the agent by. Without it an
    # action appears on both that nobody was called in to take.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_attempt := an_attempt_at(_a_rollback_action())
        ) \
        .when(lambda: Attempts(**stand_ins(publisher=published.append)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(the_agents_invoked_were([Actor.MITIGATION], published))


@pytest.mark.unit
@pytest.mark.parametrize("verdict", [Verdict.PLATFORM_UNREACHABLE, Verdict.NOT_ATTEMPTED,
                                     Verdict.ESCALATED, Verdict.STOPPED],
                         ids=lambda verdict: verdict.value)
def test_an_attempt_that_ended_before_its_write_announces_no_action(
    verdict: Verdict,
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # Announced ahead of the write, a rollback the platform never answered was
    # told as "Rolled back" on every page and in every write-up. Its verdict is
    # what says it was reached for and not done - and with nothing changed,
    # there is no moment of change for a later round to be told about.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: the_action_came_back(take, verdict, judged=False,
                                                 performed=False)),
            an_attempt := an_attempt_at(_a_rollback_action())
        ) \
        .when(lambda: Attempts(**stand_ins(publisher=published.append)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            no_action_was_announced(published),
            no_moment_of_change_is_reported(),
            _the_verdict_names_the_action_not_done(an_attempt, ledger)
        ))


@pytest.mark.unit
def test_the_verdict_on_a_change_made_says_it_was_made(
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The same line, for the action that was performed: the verdict names it,
    # and says it was done.
    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(_the_verdict_names_the_action_done(an_attempt, ledger))


@pytest.mark.unit
@pytest.mark.parametrize("judged", [True, False], ids=["read", "never-read"])
def test_the_verdict_says_whether_the_action_was_judged(
    *, judged: bool,
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # An escalation is a wait nobody could read and a refutation whose undo
    # failed alike; only the second judged anything, and the line has to say
    # which it was.
    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: the_action_came_back(take, Verdict.ESCALATED, judged=judged)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(_the_verdict_says_it_was_judged(expected=judged, ledger=ledger))


@pytest.mark.unit
def test_the_plan_is_made_before_the_claim_and_written_on_it(
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The claim carries what the write will compare the estate with - the change
    # and when the state it was worked out from was read - and it carries it
    # from the moment it is written, before anything in the estate moves. A plan
    # made after the claim leaves a claim a resumed attempt has nothing to
    # compare with, for exactly the stretch it is likeliest to be resumed in.
    happened: list[str] = []
    some_plan = Planned(descriptor=_a_scale_out_of_three(), since=SOME_MOMENT_THE_PLAN_WAS_READ)

    Scenario() \
        .given(
            calling(lambda: _noting_when_it_is_claimed(ledger, happened)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            planning := _planning_answering(some_plan, happened),
            an_attempt := an_attempt_at(ScaleOut(application=SOME_APPLICATION))
        ) \
        .when(lambda: Attempts(**stand_ins(plan=planning)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            happened_in_order(happened, ["planned", "claimed"]),
            _the_claim_carries(some_plan, ledger)
        ))


@pytest.mark.unit
def test_the_action_is_taken_on_the_plan_its_claim_carries(
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The same plan, and not one worked out again: the write compares the estate
    # with what the claim recorded, so a second plan would be compared against a
    # state nothing wrote down.
    some_plan = Planned(descriptor=_a_scale_out_of_three(), since=SOME_MOMENT_THE_PLAN_WAS_READ)

    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_attempt := an_attempt_at(ScaleOut(application=SOME_APPLICATION))
        ) \
        .when(lambda: Attempts(**stand_ins(plan=_planning_answering(some_plan))).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(the_action_was_taken_on(some_plan, take))


@pytest.mark.unit
def test_an_action_with_nothing_to_plan_is_claimed_and_taken_with_no_plan(
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # A restart leaves nothing for a write to compare, so its claim carries no
    # plan and no moment one was read at - rather than a plan of nothing.
    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_attempt := an_attempt_at(RestartService(service=SOME_APPLICATION))
        ) \
        .when(lambda: Attempts(**stand_ins(plan=_planning_answering(None))).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            _the_claim_carries(None, ledger),
            the_action_was_taken_on(None, take)
        ))


@pytest.mark.unit
def test_an_action_on_a_plan_is_dated_from_its_claim_not_from_the_plan_s_read(
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The latest moment known to come before the write was sent, on the
    # attempt's own clock as the arrival and the deadlines are. The plan is read
    # first, then the claim is written, and only then is the action taken - so
    # the claim is later than the plan's read and still before the write. The
    # write's answer can come back a minute after the service acted, and the
    # service restores what it reports from its own minute, so the wait asks
    # whether the incident was ever watched up to this moment, never the answer.
    some_plan = Planned(descriptor=_a_scale_out_of_three(), since=SOME_MOMENT_THE_PLAN_WAS_READ)

    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_attempt := an_attempt_at(ScaleOut(application=SOME_APPLICATION))
        ) \
        .when(lambda: Attempts(**stand_ins(
            plan=_planning_answering(some_plan),
            now=a_clock_frozen_at(SOME_MOMENT_THE_CLAIM_WAS_WRITTEN)
        )).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            _the_claim_was_written_at(SOME_MOMENT_THE_CLAIM_WAS_WRITTEN, ledger),
            the_action_was_dated_from(SOME_MOMENT_THE_CLAIM_WAS_WRITTEN, take)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("verdict", [Verdict.NOT_ATTEMPTED, Verdict.PLATFORM_UNREACHABLE,
                                     Verdict.ESCALATED],
                         ids=lambda verdict: verdict.value)
def test_a_plan_refused_is_recorded_as_the_attempt_and_the_action_is_not_taken(
    verdict: Verdict,
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The refusals the write used to raise are raised at the plan, and the
    # record of the attempt is what it was: a claim, settled with the refusal
    # as its verdict and nothing performed - so the cap on attempts per subject,
    # the write-up and the memory of what was tried all read the same row they
    # read before. The claim carries no plan, since none was made.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            an_attempt := an_attempt_at(ScaleOut(application=SOME_APPLICATION))
        ) \
        .when(lambda: Attempts(**stand_ins(
            plan=_planning_answering(a_plan_refused_as(verdict)),
            publisher=published.append
        )).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            _the_claim_carries(None, ledger),
            the_action_row_records_the_outcome(verdict, ledger),
            the_action_row_records_whether_it_was_performed(expected=False, ledger=ledger),
            _the_verdict_names_the_action_not_done(an_attempt, ledger),
            the_verdict_reached_is(verdict),
            no_action_was_announced(published),
            no_moment_of_change_is_reported()
        ))


@pytest.mark.unit
def test_a_plan_refused_as_spent_passes_the_candidate_over_untested_saying_why(
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # As a spent write did: the tier's own sentence on the candidate's row and
    # on the verdict's line, and no verdict on the explanation.
    some_candidate = a_determined_hypothesis(a_random_id())

    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            an_attempt := an_attempt_at(ScaleOut(application=SOME_APPLICATION),
                                        about=some_candidate)
        ) \
        .when(lambda: Attempts(**stand_ins(
            plan=_planning_answering(a_plan_refused_as(Verdict.NOT_ATTEMPTED))
        )).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            the_candidate_was_left_untested_because(some_candidate, SOME_REFUSAL_AT_THE_PLAN,
                                                    ledger),
            the_verdict_s_line_says_why_it_was_not_performed(SOME_REFUSAL_AT_THE_PLAN, ledger)
        ))


@pytest.mark.unit
def test_a_plan_whose_platform_was_not_there_answers_with_the_platform(
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # A platform that could not be asked for a plan has taken every action
    # through it away, as one that could not be asked for the write had.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            an_attempt := an_attempt_at(_a_rollback_action())
        ) \
        .when(lambda: Attempts(**stand_ins(
            plan=_planning_answering(a_plan_refused_as(Verdict.PLATFORM_UNREACHABLE)),
            publisher=published.append
        )).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            _the_platform_answered_as_unreachable_is(DEPLOYMENT_PLATFORM),
            _the_platform_was_published_as_unavailable(
                DEPLOYMENT_PLATFORM, the_actions_through(DEPLOYMENT_PLATFORM), published
            )
        ))


@pytest.mark.unit
def test_a_plan_refused_after_a_person_ended_the_incident_is_recorded_as_the_stop(
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith,
    still_wanted: MagicMock
) -> None:
    # Taking an action asks whether anybody still wants it before anything
    # else, and a refused plan never reaches that question - so the attempt
    # asks it in its place. A person who ended the incident gets the attempt
    # read as the stop it was, rather than as a refusal nobody was waiting on.
    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: no_longer_wanted(still_wanted)),
            an_attempt := an_attempt_at(ScaleOut(application=SOME_APPLICATION))
        ) \
        .when(lambda: Attempts(**stand_ins(
            plan=_planning_answering(a_plan_refused_as(Verdict.NOT_ATTEMPTED))
        )).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=still_wanted, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            the_action_row_records_the_outcome(Verdict.STOPPED, ledger),
            the_action_row_records_whether_it_was_performed(expected=False, ledger=ledger),
            the_verdict_reached_is(Verdict.STOPPED)
        ))


@pytest.mark.unit
def test_an_attempt_that_claimed_the_action_takes_it(
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The other half, so the guard cannot pass by never acting at all: an
    # attempt that got the claim is the one attempt, and it does the work.
    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(_the_action_was_taken(take),
                     _no_earlier_attempt_was_read(ledger)))


@pytest.mark.unit
@pytest.mark.parametrize("verdict", [Verdict.CONFIRMED, Verdict.REFUTED])
def test_the_action_is_taken_while_acting_for_the_row_this_attempt_claimed(
    verdict: Verdict,
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # Every write the action makes is marked with the row its claim wrote, so
    # what it changed names the row that says what was done to it. A refuted
    # change is put back inside the same taking, and its putting back is
    # marked as the same action's.
    happened: list[str] = []

    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: the_action_came_back(take, verdict)),
            calling(lambda: noting_when_it_is_taken(take, happened)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins(acting_for=Acting(happened))).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(
            happened_in_order(happened, [
                f"acting for {THE_ACTION_THIS_ATTEMPT_CLAIMED}",
                "taken",
                f"no longer acting for {THE_ACTION_THIS_ATTEMPT_CLAIMED}"
            ])
        )


@pytest.mark.unit
def test_a_change_that_could_not_be_put_on_the_claim_does_not_stop_the_attempt(
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The change is made by now, and the wait is what judges it. Abandoning
    # the attempt over an early copy of the record would leave the world
    # changed and unmeasured - and the settlement writes the same facts again.
    # That the failed write is logged is the step's own
    # (`test_attempt_steps.py`).
    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: the_claim_cannot_be_written(ledger)),
            take := _an_agent_that_tells_of_the_change(
                FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True), Verdict.CONFIRMED
            ),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins(take=take)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            the_verdict_reached_is(Verdict.CONFIRMED),
            the_action_row_records_the_outcome(Verdict.CONFIRMED, ledger)
        ))


@pytest.mark.unit
def test_a_change_that_could_not_be_put_on_the_claim_of_a_lost_run_stops_the_attempt(
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The one write before the wait that is not an early copy of anything: it
    # says the run is another claim's now. Waiting on the change from here
    # would be a walk nobody holds measuring production for minutes, and the
    # settlement after it would be refused for the same reason.
    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: the_claim_is_refused_for_a_lost_run(ledger)),
            take := _an_agent_that_tells_of_the_change(
                FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True), Verdict.CONFIRMED
            ),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(attempting(lambda: Attempts(**stand_ins(take=take)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        ), even=RunLost)) \
        .then(all_of(
            an_error_was_raised(RunLost),
            nothing_was_settled(ledger)
        ))


# A cache entry a discard names, which nothing in a case reads.
DONT_CARE_CACHE_KEY = "kuki:1"


@pytest.mark.unit
@pytest.mark.parametrize(("some_action", "its_plan"), [
    # Lambdas, so the builders they call can be defined further down.
    pytest.param(RestartService(service=SOME_APPLICATION), lambda dont_care_action: None,
                 id="restart"),
    pytest.param(DiscardCacheEntries(service=SOME_APPLICATION, keys=(DONT_CARE_CACHE_KEY,)),
                 lambda dont_care_action: None, id="discard"),
    pytest.param(RollBackDeployment(application=SOME_APPLICATION),
                 lambda action: a_plan_for(action), id="rollback-on-its-plan")
])
def test_an_action_whose_answer_was_lost_after_it_was_sent_is_kept_as_nobody_can_say(
    some_action: Action,
    its_plan: Callable[[Action], Planned[Any] | None],
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # Asked for and never answered: a restart or a discard the transport would
    # not ask again, or a rollback asked again that got no answer either. The
    # change may have been made, or not. The claim keeps that nobody can say -
    # the same answer a resumed attempt gives a claim it cannot account for, so
    # the attempt resumed after this one reads it and asks nothing again - with
    # what may be out there: the plan, for a rollback, whose way back it is;
    # nothing, for a restart or a discard, which plan none. The incident goes
    # to a person. No verdict is written: there is no outcome to write, and a
    # settled row would say the attempt ended in one. Nothing is announced,
    # since nothing is known to have been done.
    published: list[IncidentEvent] = []
    the_plan = its_plan(some_action)

    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            take := an_agent_whose_answer_was_lost(),
            an_attempt := an_attempt_at(some_action)
        ) \
        .when(lambda: Attempts(**stand_ins(take=take, plan=_planning_answering(the_plan),
                                           publisher=published.append)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            the_claim_was_advanced_to(
                ActionProgress.UNKNOWN, an_attempt.incident_id, an_attempt.hypothesis, ledger,
                undo_descriptor=the_plan.descriptor if the_plan is not None else None
            ),
            it_was_handed_over_because(A_CHANGE_LOST_AFTER_IT_WAS_ASKED_FOR),
            the_course_taken_was(Course.ATTEMPTED),
            no_verdict_was_written(ledger),
            no_action_was_announced(published)
        ))


@pytest.mark.unit
def test_the_verdict_on_a_change_made_says_the_number_of_the_candidate_it_was_for(
    take: MagicMock,
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # The number every telling says the candidate by. The move to mitigating
    # names no candidate, so the lines about the attempt are where a reader
    # learns which cause the action answered - and a reader told nothing takes
    # it for the leader's. The announcement's own number is the step's
    # (`test_attempt_steps.py`); the verdict's line is written here.
    a_second_rounds_candidate = a_determined_hypothesis(a_random_id()).model_copy(
        update={"number": SOME_LATER_CANDIDATE_S_NUMBER})

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor(),
                                        about=a_second_rounds_candidate)
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(_the_verdict_was_for_candidate(SOME_LATER_CANDIDATE_S_NUMBER, ledger))


@pytest.mark.unit
def test_an_attempt_that_ended_before_its_write_says_the_candidate_it_was_for(
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # Announced by nothing else: the verdict's line is the one saying what was
    # reached for, so it is the one saying for which candidate.
    a_second_rounds_candidate = a_determined_hypothesis(a_random_id()).model_copy(
        update={"number": SOME_LATER_CANDIDATE_S_NUMBER})

    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: the_action_came_back(take, Verdict.ESCALATED, judged=False,
                                                 performed=False)),
            an_attempt := an_attempt_at(_a_rollback_action(), about=a_second_rounds_candidate)
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(_the_verdict_was_for_candidate(SOME_LATER_CANDIDATE_S_NUMBER, ledger))


@pytest.mark.unit
def test_the_attempt_says_what_verdict_came_back(
    take: MagicMock,
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # The verdict is what the action was for, and it arrives after it - two
    # lines in the narration, because they are two moments. It travels with the
    # verdict's own write rather than separately, so the two cannot disagree.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.REFUTED)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(_the_verdict_was_narrated(str(Verdict.REFUTED), ledger))


@pytest.mark.unit
def test_an_attempt_nobody_is_listening_to_does_the_same_thing(
    take: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The account is never part of the work, at this level as at every other.
    # One clock for both runs, because when the action was taken is part of it.
    an_attempt = an_attempt_at(an_action_with_an_undo_descriptor())

    def run(publisher: Publisher) -> AttemptAnswer:
        return Attempts(**stand_ins(publisher=publisher,
                                    now=a_clock_frozen_at(DONT_CARE_MOMENT_IT_WAS_TAKEN))).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED))
        ) \
        .when(
            lambda: (
                run(_a_listener()),
                run(nobody)
            )
        ) \
        .then(_both_runs_did_the_same_work())


# ---------------------------------------------------------------------------
# A claim refused because another change of Argus's to the subject is open
# ---------------------------------------------------------------------------

# Another incident whose change to the same thing is in progress or may still
# be in place, and how a line names it: the first eight characters of its id.
ANOTHER_INCIDENT_HOLDING_IT = "7b3d5f1e-0000-4000-8000-0000000000b2"
ANOTHER_INCIDENT_SAID_AS = ANOTHER_INCIDENT_HOLDING_IT[:8]
NO_HOLDER_FOUND = None

# Why the claim was refused, in the refusal's own sentence, and the clause that
# follows it by whose the other change is - none, where no holder was found.
WHY_THE_SUBJECT_WAS_OPEN = why_it_was_refused(Refusal.SUBJECT_ALREADY_OPEN)
HELD_BY_ANOTHER_INCIDENT = f" - incident {ANOTHER_INCIDENT_SAID_AS}'s"
HELD_BY_THIS_INCIDENT = " - this incident's own, from earlier"
HELD_BY_NOBODY_FOUND = ""

# Every holder a refused claim can name - another incident, the incident the
# claim was for, or nobody found - given the attempt, with the clause each is
# said with.
EVERY_HOLDER_OF_AN_OPEN_SUBJECT = [
    pytest.param(lambda dont_care_attempt: ANOTHER_INCIDENT_HOLDING_IT,
                 HELD_BY_ANOTHER_INCIDENT, id="another-incident"),
    pytest.param(lambda attempt: attempt.incident_id, HELD_BY_THIS_INCIDENT, id="this-incident"),
    pytest.param(lambda dont_care_attempt: NO_HOLDER_FOUND, HELD_BY_NOBODY_FOUND,
                 id="none-found")
]


@pytest.mark.unit
@pytest.mark.parametrize(("holder", "clause"), EVERY_HOLDER_OF_AN_OPEN_SUBJECT)
def test_a_claim_refused_for_an_open_subject_is_handed_over_saying_whose_the_change_is(
    holder: Callable[[AttemptFor], str | None],
    clause: str,
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The database refused the claim: another change of Argus's to the same
    # thing is in progress or may still be in place, and acting beside it is
    # what this guards against. Nothing is taken and no action row is written;
    # the candidate is recorded untested, the refusal is published naming the
    # holder, and the incident is handed over - in one sentence, said the same
    # way by the candidate's row, the answer and the line.
    published: list[IncidentEvent] = []
    some_candidate = a_determined_hypothesis(a_random_id())
    an_attempt = an_attempt_at(an_action_with_an_undo_descriptor(), about=some_candidate)
    open_in = holder(an_attempt)
    said = f"{WHY_THE_SUBJECT_WAS_OPEN}{clause}"

    Scenario() \
        .given(
            calling(lambda: _the_subject_is_open_in(ledger, open_in)),
            an_attempt
        ) \
        .when(lambda: Attempts(**stand_ins(publisher=published.append)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            nothing_was_settled(ledger),
            the_candidate_was_left_untested_because(some_candidate, said, ledger),
            _the_subject_s_refusal_was_told(ledger, some_candidate, open_in),
            _no_refusal_was_told_beside_the_ledger(published),
            it_was_handed_over_because(said),
            the_course_taken_was(Course.REFUSED)
        ))


@pytest.mark.unit
def test_a_resumed_attempt_whose_claim_is_refused_for_an_open_subject_is_handed_over_the_same_way(
    take: MagicMock,
    ledger: MagicMock,
    estate: Resuming,
    stand_ins: _StandInsWith
) -> None:
    # An attempt resumed after its worker died claims as any attempt does, and
    # the claim's answer decides: refused for an open subject, nothing of an
    # earlier attempt is read - there is no claim of this attempt's to resume -
    # and it is handed over as the live attempt is.
    published: list[IncidentEvent] = []
    some_candidate = a_determined_hypothesis(a_random_id())
    said = f"{WHY_THE_SUBJECT_WAS_OPEN}{HELD_BY_ANOTHER_INCIDENT}"

    Scenario() \
        .given(
            calling(lambda: _the_subject_is_open_in(ledger, ANOTHER_INCIDENT_HOLDING_IT)),
            an_attempt := a_resumed_attempt(about=some_candidate)
        ) \
        .when(lambda: Attempts(**stand_ins(publisher=published.append)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            nothing_was_settled(ledger),
            _no_earlier_attempt_was_read(ledger),
            nothing_was_read_of_the_estate(estate),
            the_candidate_was_left_untested_because(some_candidate, said, ledger),
            _the_subject_s_refusal_was_told(ledger, some_candidate,
                                            ANOTHER_INCIDENT_HOLDING_IT),
            _no_refusal_was_told_beside_the_ledger(published),
            it_was_handed_over_because(said),
            the_course_taken_was(Course.REFUSED)
        ))


# Somewhere the register does not list, so the autonomy policy refuses an action
# aimed at it - and the sentence that refusal is said in.
SOME_SERVICE_NOBODY_LISTED = "kuki-billing"
WHY_IT_WAS_OUT_OF_REACH = why_it_was_refused(Refusal.OUTSIDE_WHAT_ARGUS_MAY_TOUCH)


@pytest.mark.unit
def test_the_action_is_taken_as_the_admission_it_was_handed(
    take: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # What the agent is handed is the policy's admission of the action, not the
    # action: the write accepts nothing else, so an attempt that handed over the
    # bare proposal could not be type-checked, and one that handed over an
    # admission of something else would have taken a different action.
    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_attempt := an_attempt_at(the_proposal := an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins()).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(it_was_taken_as_the_admission_of(the_proposal, take))


@pytest.mark.unit
def test_an_action_handed_a_refusal_with_no_earlier_claim_is_never_taken(
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The gate asked the same policy and was told yes, so an action handed a
    # refusal here came some way the gate did not stand on - an edge into the
    # step past it, or a declared set narrowed under a resumed walk. With no
    # earlier attempt holding a claim, nothing is planned, claimed or taken;
    # the candidate is kept as untested and the refusal published as the
    # gate's are; and the incident goes to a person rather than to the next
    # candidate, since whatever let this through is not a judgement on this
    # candidate alone.
    published: list[IncidentEvent] = []
    plan = _a_plan_nobody_checks()
    some_candidate = a_determined_hypothesis(a_random_id())

    Scenario() \
        .given(
            calling(lambda: _no_earlier_attempt_holds_a_claim(ledger)),
            # Answering as an agent would, so an attempt that took it anyway
            # says so in the assertions rather than in a crash on a stand-in's
            # reply.
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_attempt_aimed_outside_the_estate := an_attempt_at(
                RestartService(service=SOME_SERVICE_NOBODY_LISTED), about=some_candidate
            )
        ) \
        .when(lambda: Attempts(**stand_ins(plan=plan, publisher=published.append)).attempt(
            an_attempt_aimed_outside_the_estate, Refusal.OUTSIDE_WHAT_ARGUS_MAY_TOUCH,
            still_wanted=wanted_throughout,
            replay=_receipts_nobody_keeps(an_attempt_aimed_outside_the_estate)
        )) \
        .then(all_of(
            the_action_was_not_taken(take),
            _nothing_was_planned_or_claimed(plan, ledger),
            the_candidate_was_left_untested_because(some_candidate, WHY_IT_WAS_OUT_OF_REACH,
                                                    ledger),
            _the_refusal_told_was(Refusal.OUTSIDE_WHAT_ARGUS_MAY_TOUCH, some_candidate,
                                  ledger),
            _no_refusal_was_told_beside_the_ledger(published),
            it_was_handed_over_because(WHY_IT_WAS_OUT_OF_REACH),
            the_course_taken_was(Course.REFUSED)
        ))


@pytest.mark.unit
def test_a_put_back_that_could_not_be_put_on_the_claim_as_owed_does_not_stop_the_attempt(
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The change made being recorded early is the reasoning here too: the
    # put-back is what the refutation is owed, and the settlement writes the
    # verdict whatever the early copy did. Abandoning the attempt over it
    # would leave a refuted change standing. That the failed write is logged
    # is the step's own (`test_attempt_steps.py`).
    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: the_put_back_cannot_be_owed(ledger)),
            take := _an_agent_that_owes_a_put_back(FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True),
                                                   SOME_FINDING),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins(take=take)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            the_verdict_reached_is(Verdict.REFUTED),
            the_action_row_records_the_outcome(Verdict.REFUTED, ledger)
        ))


@pytest.mark.unit
def test_a_put_back_that_could_not_be_put_on_the_claim_of_a_lost_run_stops_the_attempt(
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The run is another claim's now: the put-back is that walk's to make or
    # not, and a settlement from here would be refused for the same reason.
    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: the_put_back_is_refused_for_a_lost_run(ledger)),
            take := _an_agent_that_owes_a_put_back(FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True),
                                                   SOME_FINDING),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(attempting(lambda: Attempts(**stand_ins(take=take)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        ), even=RunLost)) \
        .then(all_of(
            an_error_was_raised(RunLost),
            nothing_was_settled(ledger)
        ))


# ---------------------------------------------------------------------------
# A resumed attempt: what the attempt reads, and what it hands the resume
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_an_attempt_refused_the_claim_hands_the_resume_the_claim_it_read(
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # Refused the claim, the attempt is a resumed one, and how far the earlier
    # attempt got is on the row it reads - so that row, and the attempt it is
    # for, are what the resume picks the attempt up from.
    resume = _a_resume_nobody_checks()

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(nothing_recorded=None),
            calling(lambda: _an_earlier_attempt_holds(an_earlier_claim, ledger)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins(resume_with=resume)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(_the_resume_was_handed_the_claim(an_attempt, an_earlier_claim, resume))


@pytest.mark.unit
def test_an_attempt_refused_the_claim_hands_the_resume_what_it_was_handed_to_act_with(
    take: MagicMock,
    ledger: MagicMock,
    acting_for: ports.ActingFor,
    estate: Resuming,
    still_wanted: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # The resume carries the earlier attempt on with the live attempt's own
    # steps, so it is handed every collaborator the live attempt acts with -
    # the clock, the listener, the walk's question and the incident's receipts
    # included - and none it does not.
    resume = _a_resume_nobody_checks()
    published: list[IncidentEvent] = []
    receipts: Kept[ReplayEntry] = Kept()
    a_clock = a_clock_frozen_at(SOME_NOW)

    Scenario() \
        .given(
            calling(lambda: _an_earlier_attempt_holds(
                an_earlier_attempt_s_claim(nothing_recorded=None), ledger
            )),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins(resume_with=resume, publisher=published.append,
                                           now=a_clock)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=still_wanted, replay=Replay(an_attempt.incident_id, receipts.take)
        )) \
        .then(all_of(
            _the_resume_was_handed_the_collaborators(
                resume, estate=estate, ledger=ledger, take=take,
                still_wanted=still_wanted, acting_for=acting_for,
                publisher=published.append, now=a_clock
            ),
            _the_resume_was_handed_the_receipts_of(an_attempt, resume, receipts)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("this_attempt_s_planning", "planned", "refused"), [
    pytest.param(lambda: DONT_CARE_PLAN, lambda: DONT_CARE_PLAN, lambda: None, id="a-plan"),
    pytest.param(lambda: a_plan_refused_as(Verdict.NOT_ATTEMPTED), lambda: None,
                 lambda: a_plan_refused_as(Verdict.NOT_ATTEMPTED), id="a-refused-plan"),
    pytest.param(lambda: None, lambda: None, lambda: None, id="nothing-to-plan")
])
def test_an_attempt_refused_the_claim_hands_the_resume_the_admission_and_its_own_plan(
    this_attempt_s_planning: Callable[[], Planned[Any] | Outcome | None],
    planned: Callable[[], Planned[Any] | None],
    refused: Callable[[], Outcome | None],
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # The attempt plans before it claims, so an attempt refused the claim has a
    # plan of its own, or the tier's refusal of one - what the resume takes the
    # action on where the earlier claim carries none, or records as the attempt.
    # And the policy admitted the action, which only an admission can say.
    resume = _a_resume_nobody_checks()

    Scenario() \
        .given(
            calling(lambda: _an_earlier_attempt_holds(
                an_earlier_attempt_s_claim(nothing_recorded=None), ledger
            )),
            an_attempt := an_attempt_at(the_proposal := an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins(
            plan=_planning_answering(this_attempt_s_planning()),
            resume_with=resume
        )).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            _the_resume_was_handed_the_admission_of(the_proposal, resume),
            _the_resume_was_handed_this_attempt_s_plan(planned(), refused(), resume)
        ))


@pytest.mark.unit
def test_an_attempt_handed_a_refusal_hands_an_earlier_claim_to_the_resume_unplanned(
    stand_ins: _StandInsWith,
    ledger: MagicMock
) -> None:
    # A refusal is about writing anew, and an earlier attempt may have written
    # already: its claim is read rather than claimed, and handed to the resume
    # with the refusal in place of an admission - and with no plan, since a plan
    # is the first step of a write that will not follow.
    resume = _a_resume_nobody_checks()
    plan = _a_plan_nobody_checks()

    Scenario() \
        .given(
            an_earlier_claim := an_earlier_attempt_s_claim(nothing_recorded=None),
            calling(lambda: _an_earlier_attempt_holds(an_earlier_claim, ledger)),
            an_attempt_aimed_outside_the_estate := an_attempt_at(
                RestartService(service=SOME_SERVICE_NOBODY_LISTED)
            )
        ) \
        .when(lambda: Attempts(**stand_ins(plan=plan, resume_with=resume)).attempt(
            an_attempt_aimed_outside_the_estate, Refusal.OUTSIDE_WHAT_ARGUS_MAY_TOUCH,
            still_wanted=wanted_throughout,
            replay=_receipts_nobody_keeps(an_attempt_aimed_outside_the_estate)
        )) \
        .then(all_of(
            _the_resume_was_handed_the_claim(an_attempt_aimed_outside_the_estate,
                                             an_earlier_claim, resume),
            _the_resume_was_handed_the_refusal(Refusal.OUTSIDE_WHAT_ARGUS_MAY_TOUCH, resume),
            _the_resume_was_handed_this_attempt_s_plan(None, None, resume),
            _nothing_was_planned_or_claimed(plan, ledger)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("proposing", "admitting"), [
    pytest.param(lambda: an_action_with_an_undo_descriptor(),
                 lambda action: an_admission_of(action), id="this-attempt-holds-the-claim"),
    pytest.param(lambda: RestartService(service=SOME_SERVICE_NOBODY_LISTED),
                 lambda dont_care_action: Refusal.OUTSIDE_WHAT_ARGUS_MAY_TOUCH,
                 id="a-refusal-with-no-earlier-claim")
])
def test_an_attempt_with_no_earlier_attempt_to_pick_up_never_resumes(
    proposing: Callable[[], Action],
    admitting: Callable[[Action], Admitted[Action] | Refusal],
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # An attempt that won the claim is the one attempt, and a refused one with
    # no earlier claim has nothing anybody began: neither has anything to
    # resume.
    resume = _a_resume_nobody_checks()

    Scenario() \
        .given(
            calling(lambda: _this_attempt_holds_the_claim(ledger)),
            calling(lambda: _no_earlier_attempt_holds_a_claim(ledger)),
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_attempt := an_attempt_at(proposing())
        ) \
        .when(lambda: Attempts(**stand_ins(resume_with=resume)).attempt(
            an_attempt, admitting(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(_nothing_was_resumed(resume))


@pytest.mark.unit
def test_an_attempt_refused_the_claim_answers_with_what_the_resume_answered(
    take: MagicMock,
    ledger: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # What the resume made of the earlier attempt is the attempt's answer, as
    # it stands: the attempt adds nothing to it and records nothing of its own.
    resume = _a_resume_nobody_checks()
    what_the_resume_answered = HandedOver(course=Course.RESUMED,
                                          detail="dont care what the resume said")

    Scenario() \
        .given(
            calling(lambda: _an_earlier_attempt_holds(
                an_earlier_attempt_s_claim(nothing_recorded=None), ledger
            )),
            calling(lambda: setattr(resume, "return_value", what_the_resume_answered)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins(resume_with=resume)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=_receipts_nobody_keeps(an_attempt)
        )) \
        .then(all_of(
            _the_answer_is(what_the_resume_answered),
            the_action_was_not_taken(take),
            nothing_was_settled(ledger)
        ))


# ---- receipts (spec §4 principle 6) ----


@pytest.mark.unit
def test_the_action_is_planned_and_taken_under_the_incident_s_receipts(
    take: MagicMock,
    stand_ins: _StandInsWith
) -> None:
    # Every call the Mitigator makes is filed under the incident it was made
    # for, and the agent is not told which incident that is any other way - so
    # the attempt hands it the receipts it was handed, bound to the incident.
    receipts: Kept[ReplayEntry] = Kept()
    plan = _a_plan_nobody_checks()

    Scenario() \
        .given(
            calling(lambda: the_action_came_back(take, Verdict.CONFIRMED)),
            an_attempt := an_attempt_at(an_action_with_an_undo_descriptor())
        ) \
        .when(lambda: Attempts(**stand_ins(plan=plan)).attempt(
            an_attempt, an_admission_of(an_attempt.action),
            still_wanted=wanted_throughout, replay=Replay(an_attempt.incident_id, receipts.take)
        )) \
        .then(all_of(
            it_was_handed_the_receipts_of(an_attempt.incident_id, plan, receipts),
            it_was_handed_the_receipts_of(an_attempt.incident_id, take, receipts)
        ))


def _receipts_nobody_keeps(attempt: AttemptFor) -> Replay:
    """The incident's receipts, filed nowhere - for a case about something
    else."""
    return Replay(attempt.incident_id, records_nothing)


def _no_earlier_attempt_holds_a_claim(ledger: MagicMock) -> None:
    ledger.claimed_action.return_value = None


def _this_attempt_holds_the_claim(ledger: MagicMock) -> None:
    ledger.claim.return_value = Claimed(action_id=THE_ACTION_THIS_ATTEMPT_CLAIMED)


def _noting_when_it_is_claimed(ledger: MagicMock, happened: list[str]) -> None:
    """This attempt wins the claim, noting into `happened` when it was asked."""
    def claiming(*dont_care_args: object, **dont_care_keywords: object) -> Claimed:
        happened.append("claimed")

        return Claimed(action_id=THE_ACTION_THIS_ATTEMPT_CLAIMED)

    ledger.claim.side_effect = claiming


def _the_subject_is_open_in(ledger: MagicMock, open_in: str | None) -> None:
    """The claim refused: another change of Argus's to the subject is open, in
    `open_in` - `None` where none was found."""
    ledger.claim.return_value = SubjectOpen(open_in=open_in)


def _an_earlier_attempt_holds(claimed: ClaimedAction, ledger: MagicMock) -> None:
    """The claim refused this attempt, and reading it answers `claimed`."""
    ledger.claim.return_value = AlreadyClaimed()
    ledger.claimed_action.return_value = claimed


def _a_plan_nobody_checks() -> MagicMock:
    """A plan for whatever action is asked, in a case about something else."""
    return _planning_answering(DONT_CARE_PLAN)


def _planning_answering(answer: Planned[Any] | Outcome | None,
                        happened: list[str] | None = None) -> MagicMock:
    """The write tier answering every action's plan with `answer` - a plan, an
    outcome for a plan it refused, or nothing for an action with no plan -
    noting into `happened`, where a case gives one, when it was asked."""
    def planning(dont_care_action: Action, /,
                 **dont_care_keywords: object) -> Planned[Any] | Outcome | None:
        if happened is not None:
            happened.append("planned")

        return answer

    plan = cast(MagicMock, create_autospec(ports.PlanAction, instance=True))
    plan.side_effect = planning

    return plan


def _a_resume_nobody_checks() -> MagicMock:
    """A resume of an earlier attempt, answering as a stand-in does where a
    case gives it nothing to answer."""
    return cast(MagicMock, create_autospec(ResumeTheAttempt, instance=True))


def _a_scale_out_of_three() -> ReplicaUndo:
    return ReplicaUndo(application=SOME_APPLICATION, was_replicas=3, replicas_asked_for=6,
                       was_reconciling_itself=True)


def _a_rollback_action() -> RollBackDeployment:
    """An action on the deployment platform, for the cases about which platform.

    A rollback rather than the flag revert every other case here uses, because
    that is the whole subject: the platform answered has to be the one this
    action acts through, and a suite that only ever attempted flag reverts would
    pass with the platform hardcoded.
    """
    return RollBackDeployment(application="dont-care-application")


def _a_listener() -> Publisher:
    """A subscriber that does nothing with what it hears. What matters is that
    somebody is listening, not what they make of it."""
    published: list[IncidentEvent] = []

    return published.append


def _an_agent_that_tells_of_the_change(undo_descriptor: UndoDescriptor,
                                       verdict: Verdict) -> ports.TakeAction:
    """An agent that makes the change, says so with what would put it back,
    and then reaches `verdict` - as the real one does, in that order."""
    def take(dont_care_admitted: Admitted[Action], /, *,
             change_made: ChangeMade = lambda _: None,
             **dont_care_keywords: object) -> Outcome:
        change_made(undo_descriptor)

        return Outcome(verdict=verdict, detail="dont care", undo_descriptor=undo_descriptor,
                       left_behind_known=True)

    return cast(ports.TakeAction, take)


def _an_agent_that_owes_a_put_back(undo_descriptor: UndoDescriptor,
                                   because: str) -> ports.TakeAction:
    """An agent that makes the change, says so, finds against it, says it is
    owed back with what it found, and puts it back - as the real one does, in
    that order."""
    def take(dont_care_admitted: Admitted[Action], /, *,
             change_made: ChangeMade = lambda _: None,
             put_back_owed: PutBackOwed = lambda _: None,
             **dont_care_keywords: object) -> Outcome:
        change_made(undo_descriptor)
        put_back_owed(because)

        return Outcome(verdict=Verdict.REFUTED, detail="dont care", because=because,
                       undo_descriptor=undo_descriptor, undone=Undone.RESTORED,
                       left_behind_known=True)

    return cast(ports.TakeAction, take)


def _nothing_was_planned_or_claimed(plan: MagicMock,
                                    ledger: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        asked = {name: called.call_args_list
                 for name, called in (("planned", plan), ("claimed", ledger.claim))
                 if called.called}

        if asked:
            raise AssertionError(f"Expected nothing planned or claimed, got {asked}.")

        return True

    return assertion


def _the_refusal_told_was(refusal: Refusal,
                          candidate: Hypothesis,
                          ledger: MagicMock) -> Assertion[AttemptAnswer]:
    """One refusal handed to the ledger to tell, with the reason it writes: about
    `candidate` - by its id and the number a reader knows it by - saying
    `refusal`."""
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        refusals = [(event.hypothesis_id, event.candidate_number, event.refusal)
                    for event in _the_refusals_told(ledger)]
        wanted = [(candidate.id, candidate.number, refusal)]

        if refusals != wanted:
            raise AssertionError(f"Expected the refusals told {wanted}, got {refusals}.")

        return True

    return assertion


def _the_subject_s_refusal_was_told(ledger: MagicMock,
                                    candidate: Hypothesis,
                                    open_in: str | None) -> Assertion[AttemptAnswer]:
    """One refusal for an open subject handed to the ledger to tell, with the
    reason it writes: about `candidate` - by its id and the number a reader
    knows it by - naming `open_in`."""
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        refusals = [(event.hypothesis_id, event.candidate_number, event.refusal, event.open_in)
                    for event in _the_refusals_told(ledger)]
        wanted = [(candidate.id, candidate.number, Refusal.SUBJECT_ALREADY_OPEN, open_in)]

        if refusals != wanted:
            raise AssertionError(f"Expected the refusals told {wanted}, got {refusals}.")

        return True

    return assertion


def _the_refusals_told(ledger: MagicMock) -> list[ActionRefused]:
    return [call.kwargs["narrating"] for call in ledger.pass_over.call_args_list]


def _no_refusal_was_told_beside_the_ledger(published: list[IncidentEvent]
                                           ) -> Assertion[AttemptAnswer]:
    """The ledger tells the refusal in the commit that writes its reason, and
    one published beside it would be the same refusal told twice."""
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        refusals = [event for event in published if isinstance(event, ActionRefused)]

        if refusals:
            raise AssertionError(f"Expected no refusal told but by the ledger, got {refusals}.")

        return True

    return assertion


def _no_earlier_attempt_was_read(ledger: MagicMock) -> Assertion[AttemptAnswer]:
    """An attempt holding the claim, or refused it for an open subject, has no
    earlier attempt to ask about, and asking anyway would mean the guard was
    reading state it had already ruled out."""
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        if ledger.claimed_action.called:
            raise AssertionError(
                f"Expected no earlier attempt read, got {ledger.claimed_action.call_args_list}."
            )

        return True

    return assertion


def _the_claim_carries(planned: Planned[Any] | None,
                       ledger: MagicMock) -> Assertion[AttemptAnswer]:
    """The claim was written carrying this plan, with the moment its state was
    read - or none, for an action with nothing to plan or a plan refused."""
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        if ledger.claim.call_args is None:
            raise AssertionError(f"Expected a claim carrying the plan [{planned}], none was "
                                 f"written.")

        carried = ledger.claim.call_args.kwargs.get("planned")

        if carried != planned:
            raise AssertionError(
                f"Expected the claim to carry the plan [{planned}], it carried "
                f"[{carried}]."
            )

        return True

    return assertion


def _the_claim_was_written_at(moment: datetime,
                              ledger: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        written_at = ledger.claim.call_args.kwargs.get("at")

        if written_at != moment:
            raise AssertionError(
                f"Expected the claim written at [{moment}], it was written at [{written_at}]."
            )

        return True

    return assertion


def _the_reason_reported_is(expected: str) -> Assertion[AttemptAnswer]:
    def assertion(answer: AttemptAnswer) -> bool:
        reported = answer.because if isinstance(answer, Reached) else None

        if reported != expected:
            raise AssertionError(
                f"Expected the attempt to report the reason [{expected}], "
                f"it reported [{reported}]."
            )

        return True

    return assertion


def _the_answer_carries_the_moment_the_action_was_announced(
        published: list[IncidentEvent]) -> Assertion[AttemptAnswer]:
    def assertion(answer: AttemptAnswer) -> bool:
        announced = [event.at for event in published if isinstance(event, ActionTaken)]
        carried = answer.acted_at if isinstance(answer, Reached) else None

        if announced != [carried]:
            raise AssertionError(
                f"Expected the attempt to answer with the moment its one action was "
                f"announced, {announced}, got [{carried}].")

        return True

    return assertion


def _the_verdict_names_the_action_not_done(attempt: AttemptFor,
                                           ledger: MagicMock) -> Assertion[AttemptAnswer]:
    return _the_verdict_names(attempt, ledger, performed=False)


def _the_verdict_names_the_action_done(attempt: AttemptFor,
                                       ledger: MagicMock) -> Assertion[AttemptAnswer]:
    return _the_verdict_names(attempt, ledger, performed=True)


def _the_verdict_names(attempt: AttemptFor,
                       ledger: MagicMock,
                       *, performed: bool) -> Assertion[AttemptAnswer]:
    """The verdict's line names the action it was reached about, and whether it
    was done - for an attempt that ended before its write, the only line that
    says what was reached for."""
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        narrating = the_settlement(ledger)["narrating"]
        said = (narrating.action_type, narrating.subject, narrating.performed)
        wanted = (attempt.action.action_type, attempt.action.subject, performed)
        if said != wanted:
            raise AssertionError(f"Expected the verdict to name {wanted}, it named {said}.")

        return True

    return assertion


def _the_verdict_says_it_was_judged(*, expected: bool,
                                    ledger: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        said = the_settlement(ledger)["narrating"].judged
        if said is not expected:
            raise AssertionError(f"Expected the verdict to say judged is {expected}, "
                                 f"it said {said}.")

        return True

    return assertion


def _putting_it_back_was_kept_as(expected: Undone,
                                 said: str,
                                 ledger: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        kept = the_settlement(ledger)
        narrating = kept["narrating"]
        found = (kept["undone"], narrating.undone, narrating.undone_detail)

        if found != (expected, expected, said):
            raise AssertionError(
                f"Expected the row and the line to keep the undo as [{expected}] "
                f"saying [{said}], got row [{found[0]}] and line [{found[1]}] "
                f"saying [{found[2]}]."
            )

        return True

    return assertion


def _whether_its_reconciliation_came_back_was_kept_as(*, expected: bool | None,
                                                      ledger: MagicMock
                                                      ) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        kept = the_settlement(ledger).get("reconciliation_put_back")

        if kept is not expected:
            raise AssertionError(
                f"Expected the row to keep its sync put back as [{expected}], got [{kept}]."
            )

        return True

    return assertion


def _the_candidate_learned_nothing(ledger: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        learnt = [call.kwargs["learnt"] for call in ledger.settle.call_args_list]

        if learnt != [None]:
            raise AssertionError(
                f"Expected the attempt settled once, leaving the candidate untouched, it "
                f"was settled with {learnt}."
            )

        return True

    return assertion


def _the_action_was_taken(take: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        if not take.called:
            raise AssertionError("Expected the action to be taken, it was not.")

        return True

    return assertion


def _the_subject_recorded_is(service: str,
                             ledger: MagicMock,
                             published: list[IncidentEvent]) -> Assertion[AttemptAnswer]:
    """The row and the announcement both name what the action acted on.

    Both, because they are read by different people and drift apart quietly:
    the row is what the attempt cap counts and what the write-up quotes, and
    the event is what a reader watching the incident sees happen.
    """
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        claimed = ledger.claim.call_args.kwargs["subject"]
        if claimed != service:
            raise AssertionError(
                f"Expected the claim to record [{service}], got [{claimed}]."
            )

        announced = [event for event in published if isinstance(event, ActionTaken)]
        if [event.subject for event in announced] != [service]:
            raise AssertionError(
                f"Expected one action announced against [{service}], got "
                f"{[event.subject for event in announced]}."
            )

        return True

    return assertion


def _the_claim_is_dated_before_the_announcement(ledger: MagicMock,
                                                published: list[IncidentEvent]
                                                ) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        claimed = ledger.claim.call_args.kwargs["at"]
        announced = [event.at for event in published if isinstance(event, ActionTaken)]

        if claimed != SOME_MOMENT_THE_CLAIM_WAS_WRITTEN or len(announced) != 1 \
                or not announced[0] > claimed:
            raise AssertionError(
                f"Expected the claim dated [{SOME_MOMENT_THE_CLAIM_WAS_WRITTEN}] by the "
                f"attempt's clock and the one action announced after it, got the claim at "
                f"[{claimed}] and announcements at {announced}."
            )

        return True

    return assertion


def _the_verdict_was_for_candidate(number: int,
                                   ledger: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        said = the_settlement(ledger)["narrating"].candidate_number
        if said != number:
            raise AssertionError(
                f"Expected the verdict's line to be for candidate {number}, and it was "
                f"for {said}."
            )

        return True

    return assertion


def _the_verdict_was_narrated(expected: str,
                              ledger: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        narrating = the_settlement(ledger)["narrating"]
        if not isinstance(narrating, VerdictReached):
            raise AssertionError(
                f"Expected the verdict to be narrated as one, it was narrated as "
                f"[{type(narrating).__name__}]."
            )

        if narrating.outcome != expected:
            raise AssertionError(
                f"Expected the narration to report [{expected}], it reported "
                f"[{narrating.outcome}]."
            )

        return True

    return assertion


def _both_runs_did_the_same_work() -> Assertion[tuple[AttemptAnswer, AttemptAnswer]]:
    def assertion(runs: tuple[AttemptAnswer, AttemptAnswer]) -> bool:
        listened_to, unheard = runs
        if listened_to != unheard:
            raise AssertionError(
                f"Expected the same work with nobody listening, got {unheard} "
                f"instead of {listened_to}."
            )

        return True

    return assertion


def _the_platform_answered_as_unreachable_is(
    expected: Platform | None
) -> Assertion[AttemptAnswer]:
    """The platform the attempt learnt does not answer, as its answer carries it
    - `None` where it learnt none, so a single refused call writes no platform
    off."""
    def assertion(answer: AttemptAnswer) -> bool:
        if not isinstance(answer, Reached):
            raise AssertionError(
                f"Expected a verdict carrying [{expected}] as unreachable, the attempt "
                f"handed the incident over: [{answer}]."
            )

        if answer.unreachable != expected:
            raise AssertionError(
                f"Expected the attempt to answer with [{expected}] as unreachable, it "
                f"answered with [{answer.unreachable}]."
            )

        return True

    return assertion


def _the_platform_published_as_unavailable(
    published: list[IncidentEvent]
) -> PlatformUnavailable | None:
    """The one event about a platform, if exactly one was published.

    `None` where none was, and an assertion failure where more than one was:
    "at least one" is not the claim - the fact is about the platform, and
    repeating it per candidate teaches a reader to skim the sentence that
    explains the outcome.
    """
    about_a_platform = [
        event for event in published
        if isinstance(event, PlatformUnavailable)
    ]

    if len(about_a_platform) > 1:
        raise AssertionError(
            f"Expected one event about the platform, {len(about_a_platform)} "
            f"were published."
        )

    return about_a_platform[0] if about_a_platform else None


def _the_platform_was_published_as_unavailable(
    platform: str, took_away: Sequence[str], published: list[IncidentEvent]
) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        said = _the_platform_published_as_unavailable(published)

        if said is None:
            raise AssertionError(
                f"Expected [{platform}] published as unavailable, and nothing "
                f"about any platform was published."
            )

        if (said.platform, list(said.actions_unavailable)) != (
            platform, list(took_away)
        ):
            raise AssertionError(
                f"Expected [{platform}] published as having taken away "
                f"{list(took_away)}, and what was published was "
                f"[{said.platform}] taking away {list(said.actions_unavailable)}."
            )

        return True

    return assertion


def _no_platform_was_published_as_unavailable(
    published: list[IncidentEvent]
) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        said = _the_platform_published_as_unavailable(published)

        if said is not None:
            raise AssertionError(
                f"Expected nothing published about a platform, and {said} was."
            )

        return True

    return assertion


def _the_resumed(resume: MagicMock) -> Any:
    """The one call the resume was asked, failing where it was asked none or
    more than one."""
    if resume.call_count != 1:
        raise AssertionError(
            f"Expected the earlier attempt resumed once, it was resumed "
            f"{resume.call_count} times: {resume.call_args_list}."
        )

    return resume.call_args


def _the_resume_was_handed_the_claim(attempt: AttemptFor,
                                     claimed: ClaimedAction,
                                     resume: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        handed = _the_resumed(resume).args[:2]

        if handed != (attempt, claimed):
            raise AssertionError(
                f"Expected the resume handed the attempt and the claim [{claimed}], it was "
                f"handed {handed}."
            )

        return True

    return assertion


def _the_resume_was_handed_the_collaborators(resume: MagicMock,
                                             **expected: object) -> Assertion[AttemptAnswer]:
    """The collaborators the resume was handed are the attempt's, each the one
    named in `expected` - every one but the receipts, which a case reads by
    filing through them."""
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        collaborators = _the_resumed(resume).args[2]

        if not isinstance(collaborators, AttemptCollaborators):
            raise AssertionError(
                f"Expected the resume handed the attempt's collaborators, it was handed a "
                f"[{type(collaborators).__name__}]: [{collaborators}]."
            )

        differing = {name: getattr(collaborators, name) for name, wanted in expected.items()
                     if getattr(collaborators, name) != wanted}

        if differing:
            raise AssertionError(
                f"Expected the resume handed the collaborators the attempt was built and "
                f"handed with, these differed: {differing}."
            )

        return True

    return assertion


def _the_resume_was_handed_the_receipts_of(attempt: AttemptFor,
                                           resume: MagicMock,
                                           receipts: Kept[ReplayEntry]
                                           ) -> Assertion[AttemptAnswer]:
    """The receipts the resume was handed file under this incident into the
    recorder the attempt was handed - seen by filing one through them and
    reading where it went."""
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        replay = cast(AttemptCollaborators, _the_resumed(resume).args[2]).replay
        already = len(receipts.taken)
        replay.record(call_type=CallType.MCP, target=A_PROBE, request={}, response={})
        filed = [entry.incident_id for entry in receipts.taken[already:]]

        if filed != [attempt.incident_id]:
            raise AssertionError(
                f"Expected the resume's receipts to file under [{attempt.incident_id}] into "
                f"the recorder the attempt was handed, they filed {filed}."
            )

        return True

    return assertion


def _the_resume_was_handed_the_admission_of(action: Action,
                                            resume: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        handed = _the_resumed(resume).kwargs.get("admission")

        if not isinstance(handed, Admitted) or handed.action != action:
            raise AssertionError(
                f"Expected the resume handed the admission of [{action}], it was handed a "
                f"[{type(handed).__name__}]: [{handed}]."
            )

        return True

    return assertion


def _the_resume_was_handed_the_refusal(refusal: Refusal,
                                       resume: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        handed = _the_resumed(resume).kwargs.get("admission")

        if handed is not refusal:
            raise AssertionError(
                f"Expected the resume handed the refusal [{refusal}], it was handed "
                f"[{handed}]."
            )

        return True

    return assertion


def _the_resume_was_handed_this_attempt_s_plan(planned: Planned[Any] | None,
                                               refused: Outcome | None,
                                               resume: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        handed = _the_resumed(resume).kwargs
        wanted = {"planned": planned, "refused": refused}
        got = {name: handed.get(name, "nothing at all") for name in wanted}

        if got != wanted:
            raise AssertionError(
                f"Expected the resume handed this attempt's plan {wanted}, it was handed "
                f"{got}."
            )

        return True

    return assertion


def _nothing_was_resumed(resume: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        if resume.called:
            raise AssertionError(
                f"Expected no earlier attempt resumed, got {resume.call_args_list}."
            )

        return True

    return assertion


def _the_answer_is(expected: AttemptAnswer) -> Assertion[AttemptAnswer]:
    def assertion(answer: AttemptAnswer) -> bool:
        if answer is not expected:
            raise AssertionError(
                f"Expected the attempt to answer with what the resume answered, [{expected}], "
                f"it answered [{answer}]."
            )

        return True

    return assertion
