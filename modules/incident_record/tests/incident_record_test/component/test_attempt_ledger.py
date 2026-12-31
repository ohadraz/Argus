"""The rows a mitigation attempt writes as it goes, and reads back, through
the ledger the worker builds over its connections (`AttemptsOnRecord`).

Each write is committed on its own, before the attempt goes on, because a
worker can die between any two of them and the row is what the next walk
resumes from - so every case here reads what was written from a connection of
its own. Three of the writes say anything. A change made and its line are one
unit, kept whole or not at all: the row is what tells the next walk that the
line is there. The settlement, whose verdict, what the candidate learnt and the
line reporting them are one write, and a refusal that passes the candidate over,
whose reason and line are one, each keep the row where the line fails alone
(spec §4 principle 8).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Final

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    the_answer_was,
)
from core import utc_now
from core.stored import NOT_RECORDED
from incident_events import (
    ActionRefused,
    ActionTaken,
    IncidentEvent,
    Publisher,
    VerdictReached,
)
from incident_record import AttemptsOnRecord, events_into_connection
from incident_record.repository import events, hypotheses, taken_actions
from investigation_contract import FailureMode, Hypothesis
from mitigation_contract import (
    REVERT_FEATURE_FLAG,
    ActionProgress,
    AlreadyClaimed,
    CandidateResult,
    ClaimAnswer,
    Claimed,
    ClaimedAction,
    FlagUndo,
    Planned,
    Refusal,
    SubjectOpen,
    UndoDescriptor,
    Undone,
    Verdict,
)
from postgres import UnitOfWork, connect_from_env
from postgres.driver import driver_of

from incident_record_test.framework.builders import DONT_CARE_ALERT, an_incident_created_for

DONT_CARE_ACTION: Final = REVERT_FEATURE_FLAG
DONT_CARE_FLAG = "dont-care-flag"
DONT_CARE_UNDO_DESCRIPTOR = FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True)
# What the watch found that left a change owing its put-back, in its words.
SOME_FINDING = "the rule that fired was still firing when the time it allows ran out"
# Why a candidate was passed over untested, in the refusal's words.
SOME_REASON_IT_WAS_REFUSED = "another change to this may still be in place"
DONT_CARE_REFUSAL: Final = Refusal.SUBJECT_ALREADY_OPEN
DONT_CARE_SUMMARY = "kukibuki hypothesis"
DONT_CARE_CONFIDENCE = 0.75

# The plan a resumed attempt takes its action on, read by the platform at its
# own moment - and the plan a claim already carried, read earlier.
THIS_ATTEMPT_S_PLAN: Planned[UndoDescriptor] = Planned(
    descriptor=FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True),
    since=datetime(2026, 11, 18, 13, 4, tzinfo=UTC)
)
THE_PLAN_THE_CLAIM_CARRIES: Planned[UndoDescriptor] = Planned(
    descriptor=FlagUndo(flag=DONT_CARE_FLAG, was_enabled=False),
    since=THIS_ATTEMPT_S_PLAN.since - timedelta(minutes=1)
)


@pytest.mark.component
def test_a_verdict_is_not_durable_before_the_line_that_narrates_it() -> None:
    # An outcome recorded and not yet narrated is a verdict a reader would find
    # with nothing beside it saying what reached it. Asserted from a second
    # connection asked *while* the line is being written - the only vantage
    # point from which two writes and one write look different.
    some_outcome = Verdict.CONFIRMED

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=DONT_CARE_FLAG)

    seen_mid_write: list[str | None] = []

    ledger = AttemptsOnRecord(
        connect_from_env,
        publisher_for=lambda work: _a_publisher_that_looks_at_the_action(
            seen_mid_write, incident_id, a_candidate.id, events_into_connection(work)
        )
    )

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.settle(
                incident_id,
                hypothesis_id=a_candidate.id,
                outcome=some_outcome,
                undo_descriptor=DONT_CARE_UNDO_DESCRIPTOR,
                performed=True,
                left_behind_known=True,
                undone=None,
                reconciliation_put_back=None,
                learnt=None,
                untold=None,
                narrating=VerdictReached(
                    incident_id=incident_id,
                    hypothesis_id=a_candidate.id,
                    outcome=some_outcome,
                    candidate_number=None,
                    action_type=NOT_RECORDED,
                    subject=NOT_RECORDED,
                    performed=True
                )
            )
        ) \
        .then(all_of(
            _nothing_outside_saw_the_outcome(seen_mid_write, some_outcome),
            _the_action_records_the_outcome(incident_id, a_candidate.id, some_outcome),
            _the_narration_reports_the_verdict(incident_id, some_outcome)
        ))


@pytest.mark.component
def test_what_a_candidate_learnt_is_written_in_the_commit_that_settles_its_action() -> None:
    # Written after it, a worker dying between the two left an action settled
    # and its candidate untested for good: the step run again reads the verdict
    # back and settles nothing. So it is asked as the line is being written -
    # there on the settlement's own connection, and not yet on any other.
    some_outcome = Verdict.REFUTED
    what_it_learnt = CandidateResult(tested=True, result=some_outcome)

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=DONT_CARE_FLAG)

    seen = _SeenMidWrite()
    ledger = AttemptsOnRecord(connect_from_env,
                              publisher_for=partial(_a_publisher_that_looks_at_the_candidate,
                                                    seen, incident_id))

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.settle(
                incident_id,
                hypothesis_id=a_candidate.id,
                outcome=some_outcome,
                undo_descriptor=DONT_CARE_UNDO_DESCRIPTOR,
                performed=True,
                left_behind_known=True,
                undone=None,
                reconciliation_put_back=None,
                learnt=what_it_learnt,
                untold=None,
                narrating=VerdictReached(
                    incident_id=incident_id,
                    hypothesis_id=a_candidate.id,
                    outcome=some_outcome,
                    candidate_number=None,
                    action_type=NOT_RECORDED,
                    subject=NOT_RECORDED,
                    performed=True
                )
            )
        ) \
        .then(all_of(
            _the_candidate_was_seen_mid_write(seen, by_the_write=what_it_learnt,
                                              from_outside=None),
            _the_candidate_on_file_learnt(incident_id, what_it_learnt)
        ))


@pytest.mark.component
def test_a_settlement_that_judged_nothing_leaves_its_candidate_as_it_was() -> None:
    some_outcome = Verdict.STOPPED

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=DONT_CARE_FLAG)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.settle(
                incident_id,
                hypothesis_id=a_candidate.id,
                outcome=some_outcome,
                undo_descriptor=DONT_CARE_UNDO_DESCRIPTOR,
                performed=True,
                left_behind_known=True,
                undone=None,
                reconciliation_put_back=None,
                learnt=None,
                untold=None,
                narrating=VerdictReached(
                    incident_id=incident_id,
                    hypothesis_id=a_candidate.id,
                    outcome=some_outcome,
                    candidate_number=None,
                    action_type=NOT_RECORDED,
                    subject=NOT_RECORDED,
                    performed=True
                )
            )
        ) \
        .then(all_of(
            _the_action_records_the_outcome(incident_id, a_candidate.id, some_outcome),
            _the_candidate_on_file_learnt(incident_id, None)
        ))


@pytest.mark.component
def test_a_candidate_passed_over_keeps_why_in_the_commit_that_tells_the_refusal() -> None:
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)

    passed_over = CandidateResult(tested=False, result=SOME_REASON_IT_WAS_REFUSED)
    seen = _SeenMidWrite()
    ledger = AttemptsOnRecord(connect_from_env,
                              publisher_for=partial(_a_publisher_that_looks_at_the_candidate,
                                                    seen, incident_id))

    Scenario() \
        .given(
            the_refusal := _a_refusal_of(a_candidate)
        ) \
        .when(
            lambda: ledger.pass_over(a_candidate.id, because=SOME_REASON_IT_WAS_REFUSED,
                                     narrating=the_refusal)
        ) \
        .then(all_of(
            _the_candidate_was_seen_mid_write(seen, by_the_write=passed_over,
                                              from_outside=None),
            _the_candidate_on_file_learnt(incident_id, passed_over),
            _the_account_reads([the_refusal], incident_id)
        ))


@pytest.mark.component
def test_a_candidate_passed_over_keeps_why_where_the_refusal_could_not_be_told() -> None:
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)

    ledger = AttemptsOnRecord(connect_from_env,
                              publisher_for=lambda dont_care_work: _nobody_can_write)

    Scenario() \
        .given(
            the_refusal := _a_refusal_of(a_candidate)
        ) \
        .when(
            lambda: ledger.pass_over(a_candidate.id, because=SOME_REASON_IT_WAS_REFUSED,
                                     narrating=the_refusal)
        ) \
        .then(all_of(
            _the_candidate_on_file_learnt(
                incident_id, CandidateResult(tested=False, result=SOME_REASON_IT_WAS_REFUSED)
            ),
            _nothing_was_narrated(incident_id)
        ))


@pytest.mark.component
def test_a_verdict_survives_a_narration_that_could_not_be_written() -> None:
    # The savepoint, from the side that costs something. The flag has already
    # been put back or left as it was by the time this row is written, and the
    # verdict is what says which - losing it to a sentence nobody could write
    # would make the account load-bearing (spec §4 principle 8).
    some_outcome = Verdict.REFUTED

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=DONT_CARE_FLAG)

    ledger = AttemptsOnRecord(connect_from_env,
                              publisher_for=lambda dont_care_work: _nobody_can_write)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.settle(
                incident_id,
                hypothesis_id=a_candidate.id,
                outcome=some_outcome,
                undo_descriptor=DONT_CARE_UNDO_DESCRIPTOR,
                performed=True,
                left_behind_known=True,
                undone=None,
                reconciliation_put_back=None,
                learnt=None,
                untold=None,
                narrating=VerdictReached(
                    incident_id=incident_id,
                    hypothesis_id=a_candidate.id,
                    outcome=some_outcome,
                    candidate_number=None,
                    action_type=NOT_RECORDED,
                    subject=NOT_RECORDED,
                    performed=True
                )
            )
        ) \
        .then(all_of(
            _the_action_records_the_outcome(incident_id, a_candidate.id, some_outcome),
            _nothing_was_narrated(incident_id)
        ))


@pytest.mark.component
def test_a_verdict_keeps_whether_its_put_back_restored_the_reconciliation() -> None:
    # A put-back not established may have left either half: the row keeps
    # whether the sync came back, beside what putting it back did.
    some_outcome = Verdict.ESCALATED

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=DONT_CARE_FLAG)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.settle(
                incident_id,
                hypothesis_id=a_candidate.id,
                outcome=some_outcome,
                undo_descriptor=DONT_CARE_UNDO_DESCRIPTOR,
                performed=True,
                left_behind_known=True,
                undone=Undone.NOT_ESTABLISHED,
                reconciliation_put_back=True,
                learnt=None,
                untold=None,
                narrating=VerdictReached(
                    incident_id=incident_id,
                    hypothesis_id=a_candidate.id,
                    outcome=some_outcome,
                    candidate_number=None,
                    action_type=NOT_RECORDED,
                    subject=NOT_RECORDED,
                    performed=True
                )
            )
        ) \
        .then(
            _the_action_keeps_its_reconciliation_as(incident_id, a_candidate.id, expected=True)
        )


@pytest.mark.component
def test_a_change_nobody_was_told_of_is_told_as_it_is_settled_before_its_verdict() -> None:
    # The write that would have said it failed, and the attempt went on. The
    # verdict's line reads as the verdict on something, so what it is on is told
    # first.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=DONT_CARE_FLAG)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            the_change_s_line := _the_line_for_a_change_made_for(a_candidate),
            the_verdict_s_line := _the_line_for_a_verdict_on(a_candidate)
        ) \
        .when(
            lambda: ledger.settle(
                incident_id,
                hypothesis_id=a_candidate.id,
                outcome=the_verdict_s_line.outcome,
                undo_descriptor=DONT_CARE_UNDO_DESCRIPTOR,
                performed=True,
                left_behind_known=True,
                undone=None,
                reconciliation_put_back=None,
                learnt=None,
                untold=the_change_s_line,
                narrating=the_verdict_s_line
            )
        ) \
        .then(
            _the_account_reads([the_change_s_line, the_verdict_s_line], incident_id)
        )


@pytest.mark.component
def test_a_settlement_stands_with_its_verdict_told_where_the_change_still_cannot_be() -> None:
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=DONT_CARE_FLAG)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=_a_publisher_refusing_a_change)

    Scenario() \
        .given(
            the_verdict_s_line := _the_line_for_a_verdict_on(a_candidate)
        ) \
        .when(
            lambda: ledger.settle(
                incident_id,
                hypothesis_id=a_candidate.id,
                outcome=the_verdict_s_line.outcome,
                undo_descriptor=DONT_CARE_UNDO_DESCRIPTOR,
                performed=True,
                left_behind_known=True,
                undone=None,
                reconciliation_put_back=None,
                learnt=None,
                untold=_the_line_for_a_change_made_for(a_candidate),
                narrating=the_verdict_s_line
            )
        ) \
        .then(all_of(
            _the_action_records_the_outcome(incident_id, a_candidate.id,
                                            the_verdict_s_line.outcome),
            _the_account_reads([the_verdict_s_line], incident_id)
        ))


@pytest.mark.component
def test_a_change_told_after_all_is_not_told_a_second_time_as_it_is_settled() -> None:
    # A commit whose answer was lost: the attempt was told the write failed, and
    # the row and the line stand. The line is the same line, so the account
    # refuses it a second time.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=DONT_CARE_FLAG)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            the_change_s_line := _the_line_for_a_change_made_for(a_candidate),
            the_verdict_s_line := _the_line_for_a_verdict_on(a_candidate),
            calling(lambda: ledger.mark_performed(
                incident_id, hypothesis_id=a_candidate.id,
                undo_descriptor=DONT_CARE_UNDO_DESCRIPTOR, performed_at=utc_now(),
                narrating=the_change_s_line))
        ) \
        .when(
            lambda: ledger.settle(
                incident_id,
                hypothesis_id=a_candidate.id,
                outcome=the_verdict_s_line.outcome,
                undo_descriptor=DONT_CARE_UNDO_DESCRIPTOR,
                performed=True,
                left_behind_known=True,
                undone=None,
                reconciliation_put_back=None,
                learnt=None,
                untold=the_change_s_line,
                narrating=the_verdict_s_line
            )
        ) \
        .then(
            _the_account_reads([the_change_s_line, the_verdict_s_line], incident_id)
        )


@pytest.mark.component
def test_a_change_made_and_its_line_are_there_together_for_anybody_who_reads_them_next(
) -> None:
    # Written before the wait so that a worker dying during it leaves the change
    # on record - which is only so if it is committed by the time the wait
    # begins, and so seen from another connection. The line with it: a resumed
    # attempt that finds the row says nothing, since the row says it was said.
    some_flag = "monthly-spend-feature"
    some_way_back = FlagUndo(flag=some_flag, was_enabled=True)
    dont_care_moment_it_was_made = utc_now()

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=some_flag)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            its_line := _the_line_for_a_change_made_for(a_candidate)
        ) \
        .when(
            lambda: ledger.mark_performed(incident_id, hypothesis_id=a_candidate.id,
                                          undo_descriptor=some_way_back,
                                          performed_at=dont_care_moment_it_was_made,
                                          narrating=its_line)
        ) \
        .then(all_of(
            _the_action_is_seen_as(incident_id, ActionProgress.PERFORMED, some_way_back),
            _the_account_reads([its_line], incident_id)
        ))


@pytest.mark.component
def test_a_change_made_whose_line_cannot_be_written_leaves_the_claim_where_it_was() -> None:
    # Kept alone, the row would say the line is there, and nobody would ever
    # say it. So the claim stands as it was, and the failure is the attempt's to
    # hear of: it still has the line to say.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=DONT_CARE_FLAG)

    ledger = AttemptsOnRecord(connect_from_env,
                              publisher_for=lambda dont_care_work: _nobody_can_write)

    Scenario() \
        .given(
            its_line := _the_line_for_a_change_made_for(a_candidate)
        ) \
        .when(attempting(
            lambda: ledger.mark_performed(incident_id, hypothesis_id=a_candidate.id,
                                          undo_descriptor=DONT_CARE_UNDO_DESCRIPTOR,
                                          performed_at=utc_now(),
                                          narrating=its_line)
        )) \
        .then(all_of(
            an_error_was_raised(RuntimeError),
            _the_claim_is_all_there_is(incident_id),
            _nothing_was_narrated(incident_id)
        ))


@pytest.mark.component
def test_a_change_made_is_on_the_claim_with_the_moment_it_was_made() -> None:
    # The attempt's moment for the change, committed with it before the wait, so
    # a walk resumed after a worker died there watches it afresh from then.
    some_flag = "monthly-spend-feature"
    some_way_back = FlagUndo(flag=some_flag, was_enabled=True)
    some_moment_it_was_made = utc_now()

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=some_flag)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.mark_performed(incident_id, hypothesis_id=a_candidate.id,
                                          undo_descriptor=some_way_back,
                                          performed_at=some_moment_it_was_made,
                                          narrating=_the_line_for_a_change_made_for(a_candidate))
        ) \
        .then(
            _the_action_is_seen_made_at(incident_id, some_moment_it_was_made)
        )


@pytest.mark.component
def test_a_claim_nobody_can_account_for_is_on_it_for_anybody_who_reads_it_next() -> None:
    # What a resumed attempt learnt of a claim - that nobody can say whether its
    # change was made - is committed on it, so the next walk to find it reads
    # the answer rather than asking again; and dated nowhere, there being no
    # change anybody can date.
    some_flag = "monthly-spend-feature"
    some_way_back = FlagUndo(flag=some_flag, was_enabled=True)

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=some_flag)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.mark_unaccounted(incident_id, hypothesis_id=a_candidate.id,
                                            undo_descriptor=some_way_back)
        ) \
        .then(all_of(
            _the_action_is_seen_as(incident_id, ActionProgress.UNKNOWN, some_way_back),
            _the_action_is_seen_made_at(incident_id, None),
            _nothing_was_narrated(incident_id)
        ))


@pytest.mark.component
def test_a_change_owed_back_is_on_the_claim_for_anybody_who_reads_it_next() -> None:
    # Written before the put-back so a worker dying during it leaves the change
    # owed back on record - which is only so if it is committed by then, and so
    # seen from another connection.
    some_flag = "monthly-spend-feature"
    some_way_back = FlagUndo(flag=some_flag, was_enabled=True)

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=some_flag)
        taken_actions.advance(conn, incident_id, hypothesis_id=a_candidate.id,
                              to=ActionProgress.PERFORMED, undo_descriptor=some_way_back,
                              performed_at=utc_now())

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.owe_a_put_back(incident_id, hypothesis_id=a_candidate.id,
                                          because=SOME_FINDING)
        ) \
        .then(all_of(
            _the_action_is_seen_as(incident_id, ActionProgress.PUTTING_BACK, some_way_back),
            _nothing_was_narrated(incident_id)
        ))


@pytest.mark.component
def test_a_claim_won_answers_with_the_row_it_wrote() -> None:
    # The id the attempt marks the action's writes with, which is only worth
    # anything if it is the row's own.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.claim(incident_id, hypothesis_id=a_candidate.id,
                                 action_type=DONT_CARE_ACTION, subject=DONT_CARE_FLAG,
                                 at=utc_now(), subject_of=None,
                                              planned=None)
        ) \
        .then(
            _the_id_of_the_row_for(incident_id, a_candidate.id)
        )


@pytest.mark.component
def test_a_claim_lost_to_an_earlier_attempt_answers_with_no_row() -> None:
    # The row is the earlier attempt's: an attempt handed its id would mark its
    # writes as somebody else's action.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=DONT_CARE_FLAG)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.claim(incident_id, hypothesis_id=a_candidate.id,
                                 action_type=DONT_CARE_ACTION, subject=DONT_CARE_FLAG,
                                 at=utc_now(), subject_of=None,
                                              planned=None)
        ) \
        .then(
            _no_row_was_answered()
        )


@pytest.mark.component
def test_a_claim_on_a_subject_another_incident_holds_open_answers_naming_it() -> None:
    # The repository's answer reaches the attempt as it was given: which
    # incident holds the subject open is what the attempt says to a person.
    with connect_from_env() as conn:
        holding_incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        its_candidate = _a_candidate_of(holding_incident_id)
        hypotheses.record(conn, its_candidate)
        _claimed_with_no_plan(conn, holding_incident_id, its_candidate, subject=DONT_CARE_FLAG)
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.claim(incident_id, hypothesis_id=a_candidate.id,
                                 action_type=DONT_CARE_ACTION, subject=DONT_CARE_FLAG,
                                 at=utc_now(), subject_of=None,
                                              planned=None)
        ) \
        .then(
            the_answer_was(SubjectOpen(open_in=holding_incident_id))
        )


@pytest.mark.component
def test_a_plan_is_put_on_a_claim_written_with_none_for_anybody_who_reads_it_next() -> None:
    # A claim whose plan was refused carries none, and the resumed attempt
    # plans for itself: that plan is committed onto the claim before the write,
    # so the write compares with what the claim holds - and seen from another
    # connection, with nothing said about it.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=DONT_CARE_FLAG)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.plan(incident_id, hypothesis_id=a_candidate.id,
                                planned=THIS_ATTEMPT_S_PLAN)
        ) \
        .then(all_of(
            _the_claim_is_planned_as(incident_id, THIS_ATTEMPT_S_PLAN),
            _nothing_was_narrated(incident_id)
        ))


@pytest.mark.component
@pytest.mark.parametrize(
    ("a_plan_already_on_it", "moved_on"),
    [
        pytest.param(THE_PLAN_THE_CLAIM_CARRIES, False, id="a-claim-carrying-a-plan"),
        pytest.param(None, True, id="a-row-moved-past-its-claim")
    ]
)
def test_this_attempt_s_plan_leaves_a_planned_or_moved_on_row_as_it_was(
    a_plan_already_on_it: Planned[UndoDescriptor] | None,
    *, moved_on: bool
) -> None:
    # A plan already on a claim is the one its write compares with, and a row
    # past its claim says more than a plan: neither is written over.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        taken_actions.claim(conn, incident_id, hypothesis_id=a_candidate.id,
                            action_type=DONT_CARE_ACTION, subject=DONT_CARE_FLAG,
                            at=utc_now(), subject_of=None,
                                               planned=a_plan_already_on_it)
        if moved_on:
            taken_actions.advance(conn, incident_id, hypothesis_id=a_candidate.id,
                                  to=ActionProgress.UNKNOWN, undo_descriptor=None,
                                  performed_at=None)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.plan(incident_id, hypothesis_id=a_candidate.id,
                                planned=THIS_ATTEMPT_S_PLAN)
        ) \
        .then(
            _the_claim_is_planned_as(incident_id, a_plan_already_on_it)
        )


# ---------------------------------------------------------------------------
# What a resumed attempt reads off the claim
# ---------------------------------------------------------------------------


@pytest.mark.component
def test_a_claim_found_by_a_resumed_attempt_says_how_far_it_got() -> None:
    # What the resumed attempt decides on: a change already told as made needs
    # nobody asked about it.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=DONT_CARE_FLAG)
        taken_actions.advance(conn, incident_id, hypothesis_id=a_candidate.id,
                              to=ActionProgress.PERFORMED, undo_descriptor=None, performed_at=None)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.claimed_action(incident_id, a_candidate.id)
        ) \
        .then(
            _it_got_as_far_as(ActionProgress.PERFORMED)
        )


@pytest.mark.component
def test_a_claim_found_by_a_resumed_attempt_names_its_row() -> None:
    # A resumed attempt that acts again acts for the earlier attempt's row, and
    # marks its writes with it - so the row has to come back with the claim.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=DONT_CARE_FLAG)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.claimed_action(incident_id, a_candidate.id)
        ) \
        .then(
            _it_names_the_row_for(incident_id, a_candidate.id)
        )


@pytest.mark.component
def test_a_claim_owed_back_comes_back_with_its_way_back_when_it_was_made_and_why() -> None:
    # Putting-back (held): a resumed attempt puts the change back from what the
    # claim says - the way back, the watch's finding - and dates it by when it
    # was made. Each has to come back with the claim, as the row holds it.
    some_flag = "monthly-spend-feature"
    some_way_back = FlagUndo(flag=some_flag, was_enabled=True)
    some_moment_it_was_made = utc_now()

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=some_flag)
        taken_actions.advance(conn, incident_id, hypothesis_id=a_candidate.id,
                              to=ActionProgress.PERFORMED, undo_descriptor=some_way_back,
                              performed_at=some_moment_it_was_made)
        taken_actions.owe_a_put_back(conn, incident_id, hypothesis_id=a_candidate.id,
                                     because=SOME_FINDING)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.claimed_action(incident_id, a_candidate.id)
        ) \
        .then(
            _it_came_back_carrying(undo_descriptor=some_way_back,
                                   performed_at=some_moment_it_was_made,
                                   put_back_because=SOME_FINDING)
        )


@pytest.mark.component
def test_a_claim_and_nothing_more_comes_back_carrying_nothing_of_a_change() -> None:
    # The other half: a claim the attempt never got past says nothing of a
    # change, rather than carrying one somebody could read as made.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = _a_candidate_of(incident_id)
        hypotheses.record(conn, a_candidate)
        _claimed_with_no_plan(conn, incident_id, a_candidate, subject=DONT_CARE_FLAG)

    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: ledger.claimed_action(incident_id, a_candidate.id)
        ) \
        .then(
            _it_came_back_carrying(undo_descriptor=None, performed_at=None,
                                   put_back_because=None)
        )


def _a_candidate_of(incident_id: str) -> Hypothesis:
    """A candidate that named a cause, which is all a claim asks of one."""
    return Hypothesis(incident_id=incident_id,
                      summary=DONT_CARE_SUMMARY,
                      failure_mode=FailureMode.FEATURE_FLAG_TOGGLE,
                      confidence=DONT_CARE_CONFIDENCE,
                      supporting_evidence=[])


def _the_line_for_a_change_made_for(candidate: Hypothesis) -> ActionTaken:
    return ActionTaken(incident_id=candidate.incident_id, hypothesis_id=candidate.id,
                       candidate_number=candidate.number, action_type=DONT_CARE_ACTION,
                       subject=DONT_CARE_FLAG)


def _the_line_for_a_verdict_on(candidate: Hypothesis) -> VerdictReached:
    return VerdictReached(incident_id=candidate.incident_id, hypothesis_id=candidate.id,
                          outcome=Verdict.CONFIRMED,
                          candidate_number=None,
                          action_type=NOT_RECORDED,
                          subject=NOT_RECORDED,
                          performed=True)


def _claimed_with_no_plan(conn: psycopg.Connection,
                          incident_id: str,
                          candidate: Hypothesis,
                          *, subject: str) -> None:
    """The claim an attempt left on its candidate before it made anything, with
    no plan on it - what every case about the row afterwards starts from."""
    taken_actions.claim(conn, incident_id, hypothesis_id=candidate.id,
                        action_type=DONT_CARE_ACTION, subject=subject,
                        at=utc_now(), subject_of=None,
                                           planned=None)


def _a_refusal_of(candidate: Hypothesis) -> ActionRefused:
    return ActionRefused(incident_id=candidate.incident_id, hypothesis_id=candidate.id,
                         refusal=DONT_CARE_REFUSAL,
                         candidate_number=None)


@dataclass
class _SeenMidWrite:
    """What an incident's one candidate had learnt while the line beside it was
    being written, each time it was looked at - `None` where nothing."""

    by_the_write: list[CandidateResult | None] = field(default_factory=list)
    from_outside: list[CandidateResult | None] = field(default_factory=list)


def _a_publisher_that_looks_at_the_candidate(seen: _SeenMidWrite,
                                             incident_id: str,
                                             work: UnitOfWork) -> Publisher:
    """Reads the candidate back twice as the line is written - on the connection
    the line goes out on, and on a second one, which sees only what is
    committed - then lets the real subscriber write."""
    def publisher(event: IncidentEvent) -> None:
        seen.by_the_write.append(_the_candidate_on(driver_of(work), incident_id))

        with connect_from_env() as another_connection:
            seen.from_outside.append(_the_candidate_on(another_connection, incident_id))

        events_into_connection(work)(event)

    return publisher


def _the_candidate_on(conn: psycopg.Connection, incident_id: str) -> CandidateResult | None:
    [candidate] = hypotheses.get_all_by_incident(conn, incident_id)

    return (CandidateResult(tested=candidate.tested, result=candidate.result)
            if candidate.result is not None else None)


def _the_candidate_was_seen_mid_write(seen: _SeenMidWrite,
                                      *,
                                      by_the_write: CandidateResult | None,
                                      from_outside: CandidateResult | None
                                      ) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        expected = ([by_the_write], [from_outside])
        got = (seen.by_the_write, seen.from_outside)

        if got != expected:
            raise AssertionError(
                f"Expected the candidate seen while its line was written, by the write and "
                f"from outside it, as {expected}, got {got}."
            )

        return True

    return assertion


def _the_candidate_on_file_learnt(incident_id: str,
                                  expected: CandidateResult | None) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            on_file = _the_candidate_on(conn, incident_id)

        if on_file != expected:
            raise AssertionError(
                f"Expected the candidate on file to have learnt [{expected}], got [{on_file}]."
            )

        return True

    return assertion


def _the_account_reads(expected: list[IncidentEvent], incident_id: str) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            told = events.get_by_incident(conn, incident_id)

        if told != expected:
            raise AssertionError(f"Expected the account to read {expected}, got {told}.")

        return True

    return assertion


def _nobody_can_write(dont_care_event: IncidentEvent) -> None:
    """A subscriber having the worst day it can have."""
    raise RuntimeError("the event store refused the write")


def _a_publisher_refusing_a_change(work: UnitOfWork) -> Publisher:
    """Writes every line but the one saying a change was made."""
    def publisher(event: IncidentEvent) -> None:
        if isinstance(event, ActionTaken):
            _nobody_can_write(event)

        events_into_connection(work)(event)

    return publisher


def _a_publisher_that_looks_at_the_action(seen: list[str | None],
                                          incident_id: str,
                                          hypothesis_id: str,
                                          then_publishing: Publisher) -> Publisher:
    """Reads the action back from a second connection while the first still
    holds the outcome open, then lets the real subscriber write."""
    def publisher(event: IncidentEvent) -> None:
        with connect_from_env() as another_connection:
            taken = taken_actions.get_action_for_hypothesis(
                another_connection, incident_id, hypothesis_id
            )

            if taken is None:
                raise AssertionError(
                    f"No action found for candidate [{hypothesis_id}] to look at."
                )

            seen.append(taken.outcome)

        then_publishing(event)

    return publisher


def _nothing_outside_saw_the_outcome(seen: list[str | None],
                                     outcome: str) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        if not seen:
            raise AssertionError(
                "Expected the narration to have been written at all - nothing "
                "looked from outside, so nothing was asserted."
            )

        if outcome in seen:
            raise AssertionError(
                f"Expected a reader outside the transaction to see no [{outcome}] "
                f"while it was still being written, got {seen}."
            )

        return True

    return assertion


def _the_action_records_the_outcome(incident_id: str,
                                    hypothesis_id: str,
                                    outcome: str) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            taken = taken_actions.get_action_for_hypothesis(conn, incident_id, hypothesis_id)

        if taken is None:
            raise AssertionError(f"No action found for candidate [{hypothesis_id}].")

        if taken.outcome != outcome:
            raise AssertionError(
                f"Expected the action to record [{outcome}], got [{taken.outcome}]."
            )

        return True

    return assertion


def _the_action_keeps_its_reconciliation_as(incident_id: str,
                                            hypothesis_id: str,
                                            *, expected: bool | None) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            taken = taken_actions.get_action_for_hypothesis(conn, incident_id, hypothesis_id)

        if taken is None:
            raise AssertionError(
                f"Expected an action for candidate [{hypothesis_id}], got none."
            )

        if taken.reconciliation_put_back is not expected:
            raise AssertionError(
                f"Expected the action to keep its sync put back as [{expected}], got "
                f"[{taken.reconciliation_put_back}]."
            )

        return True

    return assertion


def _the_narration_reports_the_verdict(incident_id: str,
                                       outcome: str) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            narrated = events.get_by_incident(conn, incident_id)

        reached = [event.outcome
                   for event in narrated
                   if isinstance(event, VerdictReached)]

        if outcome not in reached:
            raise AssertionError(
                f"Expected the stream to report the verdict [{outcome}], got "
                f"{reached}."
            )

        return True

    return assertion


def _nothing_was_narrated[R](incident_id: str) -> Assertion[R]:
    def assertion(_result: R) -> bool:
        with connect_from_env() as conn:
            narrated = events.get_by_incident(conn, incident_id)

        if narrated:
            raise AssertionError(
                f"Expected nothing said of the incident, got "
                f"{[type(event).__name__ for event in narrated]}."
            )

        return True

    return assertion


def _the_action_is_seen_as(incident_id: str,
                           progress: ActionProgress,
                           undo_descriptor: UndoDescriptor) -> Assertion[None]:
    """The incident's one action as a connection of its own reads it."""
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            seen = [(taken.progress, taken.undo_descriptor)
                    for taken in taken_actions.get_by_incident(conn, incident_id)]

        if seen != [(progress, undo_descriptor)]:
            raise AssertionError(f"Expected one action seen as [{progress}] carrying "
                                 f"[{undo_descriptor}], got {seen}.")

        return True

    return assertion


def _the_claim_is_all_there_is(incident_id: str) -> Assertion[Exception | None]:
    """The incident's one action still a claim, saying nothing of a change."""
    def assertion(_error: Exception | None) -> bool:
        with connect_from_env() as conn:
            seen = [(taken.progress, taken.undo_descriptor, taken.performed_at)
                    for taken in taken_actions.get_by_incident(conn, incident_id)]

        if seen != [(ActionProgress.CLAIMED, None, None)]:
            raise AssertionError(f"Expected one action still at its claim, carrying nothing "
                                 f"of a change, got {seen}.")

        return True

    return assertion


def _the_action_is_seen_made_at(incident_id: str,
                                expected: datetime | None) -> Assertion[None]:
    """When the incident's one action was made, as a connection of its own
    reads it - `None` where it is dated nowhere."""
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            seen = [taken.performed_at
                    for taken in taken_actions.get_by_incident(conn, incident_id)]

        if seen != [expected]:
            raise AssertionError(f"Expected one action seen as made at [{expected}], "
                                 f"got {seen}.")

        return True

    return assertion


def _the_claim_is_planned_as(incident_id: str,
                             expected: Planned[UndoDescriptor] | None) -> Assertion[None]:
    """The plan the incident's one claim carries, as a connection of its own
    reads it."""
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            seen = [taken.planned
                    for taken in taken_actions.get_by_incident(conn, incident_id)]

        if seen != [expected]:
            raise AssertionError(f"Expected one claim carrying the plan [{expected}], "
                                 f"got {seen}.")

        return True

    return assertion


def _the_row_for(incident_id: str, hypothesis_id: str) -> str:
    """The id of the one action row the candidate has, read off the table."""
    with connect_from_env() as conn:
        row = taken_actions.get_action_for_hypothesis(conn, incident_id, hypothesis_id)

    if row is None:
        raise AssertionError(
            f"Expected an action row for candidate [{hypothesis_id}], got none."
        )

    return row.id


def _the_id_of_the_row_for(incident_id: str, hypothesis_id: str) -> Assertion[ClaimAnswer]:
    def assertion(answered: ClaimAnswer) -> bool:
        expected = Claimed(action_id=_the_row_for(incident_id, hypothesis_id))

        if answered != expected:
            raise AssertionError(
                f"Expected the claim answered [{expected}], got [{answered}]."
            )

        return True

    return assertion


def _no_row_was_answered() -> Assertion[ClaimAnswer]:
    def assertion(answered: ClaimAnswer) -> bool:
        if answered != AlreadyClaimed():
            raise AssertionError(
                f"Expected the claim answered as already claimed, got [{answered}]."
            )

        return True

    return assertion


def _it_names_the_row_for(incident_id: str,
                          hypothesis_id: str) -> Assertion[ClaimedAction | None]:
    def assertion(claimed: ClaimedAction | None) -> bool:
        expected = _the_row_for(incident_id, hypothesis_id)
        found = claimed.action_id if claimed is not None else None

        if found != expected:
            raise AssertionError(
                f"Expected the claim read back naming its row [{expected}], got [{found}]."
            )

        return True

    return assertion


def _it_got_as_far_as(expected: ActionProgress) -> Assertion[ClaimedAction | None]:
    def assertion(claimed: ClaimedAction | None) -> bool:
        found = claimed.progress if claimed is not None else None
        if found is not expected:
            raise AssertionError(f"Expected the claim read back as [{expected}], "
                                 f"got [{found}].")

        return True

    return assertion


def _it_came_back_carrying(*,
                           undo_descriptor: UndoDescriptor | None,
                           performed_at: datetime | None,
                           put_back_because: str | None
                           ) -> Assertion[ClaimedAction | None]:
    def assertion(claimed: ClaimedAction | None) -> bool:
        wanted = {"undo_descriptor": undo_descriptor, "performed_at": performed_at,
                  "put_back_because": put_back_because}
        if claimed is None:
            raise AssertionError(f"Expected the claim read back carrying {wanted}, got none.")

        wrong = {name: (expected, getattr(claimed, name))
                 for name, expected in wanted.items() if getattr(claimed, name) != expected}
        if wrong:
            raise AssertionError(
                f"Expected the claim read back carrying {wanted}, and {wrong} differed "
                f"(expected, got)."
            )

        return True

    return assertion
