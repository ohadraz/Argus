"""What the walk's writes leave in the rows, through the role it makes them with.

What came of a candidate is written onto it, and taking back a step takes its
candidates and the lines it will say again, answering how much it had written.
"""

from __future__ import annotations

import psycopg
import pytest
from argus_testkit import Assertion, Scenario, all_of, calling, the_answer_was
from core.models import Alert, IncidentStatus
from incident_events import ActionTaken, Actor, AgentInvoked, IncidentEvent, StatusChanged
from incident_record import TheWalksWrites, incident_reads_on, the_walks_writes_on, within_step
from incident_record.repository import events
from investigation_contract import FailureMode, Hypothesis
from mitigation_contract import REVERT_FEATURE_FLAG
from postgres import connect_from_env

from incident_record_test.framework.builders import an_incident_created_for

DONT_CARE_ALERT = Alert(service="kuki-service", alert_name="HighErrorRate")
SOME_SUMMARY = "a feature flag was toggled on just before the errors began"
SOME_CONFIDENCE = 0.9
SOME_RESULT = "refuted: the errors went on after the flag was put back"
SOME_STEP = 4
# One line and one candidate, written in the step taken back.
WHAT_THE_STEP_WROTE = 2


@pytest.mark.integration
def test_what_came_of_a_candidate_is_written_onto_it() -> None:
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        some_candidate = _a_candidate_of(incident_id)
        writes = the_walks_writes_on(conn)

        Scenario() \
            .given(
                calling(lambda: _written_within_a_step(writes, some_candidate)),
                calling(lambda: writes.outcome(some_candidate.id, tested=True,
                                               result=SOME_RESULT))
            ) \
            .when(lambda: incident_reads_on(conn).candidates(incident_id)) \
            .then(_the_only_candidate_came_to(tested=True, result=SOME_RESULT))


@pytest.mark.integration
def test_taking_back_a_step_takes_its_lines_and_its_candidates() -> None:
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        writes = the_walks_writes_on(conn)

        Scenario() \
            .given(calling(lambda: _a_step_that_said_and_formed(conn, incident_id))) \
            .when(lambda: writes.take_back_step(incident_id, SOME_STEP)) \
            .then(all_of(
                the_answer_was(WHAT_THE_STEP_WROTE),
                _nothing_of_the_step_is_left(conn, incident_id)
            ))


@pytest.mark.integration
def test_taking_back_a_step_answers_what_it_had_written_and_not_only_what_went() -> None:
    # What an attempt did stands, and the step still spoke: asked only what went,
    # a step picked up from its attempt would be told again with nothing saying
    # why.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        writes = the_walks_writes_on(conn)
        an_action = ActionTaken(incident_id=incident_id, hypothesis_id=None,
                                action_type=REVERT_FEATURE_FLAG, subject="kuki-flag",
                                candidate_number=None)
        said_after_it = StatusChanged(incident_id=incident_id,
                                      to_status=IncidentStatus.ESCALATED,
                                      reported=None)
        what_the_step_said: list[IncidentEvent] = [an_action, said_after_it]

        Scenario() \
            .given(calling(lambda: _said_within_a_step(conn, *what_the_step_said))) \
            .when(lambda: writes.take_back_step(incident_id, SOME_STEP)) \
            .then(all_of(
                the_answer_was(len(what_the_step_said)),
                _the_lines_left_are(conn, incident_id, [an_action])
            ))


def _said_within_a_step(conn: psycopg.Connection, *said: IncidentEvent) -> None:
    with within_step(SOME_STEP):
        for line in said:
            events.record(conn, line)


def _the_lines_left_are(conn: psycopg.Connection,
                        incident_id: str,
                        expected: list[IncidentEvent]) -> Assertion[object]:
    def assertion(_answer: object) -> bool:
        left = incident_reads_on(conn).account(incident_id)

        if left != expected:
            raise AssertionError(f"Expected the lines left to be {expected}, got {left}.")

        return True

    return assertion


def _a_candidate_of(incident_id: str) -> Hypothesis:
    return Hypothesis(incident_id=incident_id,
                      summary=SOME_SUMMARY,
                      failure_mode=FailureMode.FEATURE_FLAG_TOGGLE,
                      confidence=SOME_CONFIDENCE,
                      supporting_evidence=[])


def _written_within_a_step(writes: TheWalksWrites, candidate: Hypothesis) -> None:
    """A candidate written as the walk writes one: inside a step."""
    with within_step(SOME_STEP):
        writes.hypothesis(candidate)


def _a_step_that_said_and_formed(conn: psycopg.Connection, incident_id: str) -> None:
    """One line said and one candidate formed, both inside the step."""
    with within_step(SOME_STEP):
        events.record(conn, AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR))
        the_walks_writes_on(conn).hypothesis(_a_candidate_of(incident_id))


def _the_only_candidate_came_to(*, tested: bool, result: str) -> Assertion[list[Hypothesis]]:
    def assertion(candidates: list[Hypothesis]) -> bool:
        came_to = [(candidate.tested, candidate.result) for candidate in candidates]

        if came_to != [(tested, result)]:
            raise AssertionError(
                f"Expected one candidate, come to {(tested, result)}, and the "
                f"candidates came to {came_to}."
            )

        return True

    return assertion


def _nothing_of_the_step_is_left(conn: psycopg.Connection,
                                 incident_id: str) -> Assertion[object]:
    def assertion(_answer: object) -> bool:
        reads = incident_reads_on(conn)
        left = (reads.account(incident_id), reads.candidates(incident_id))

        if left != ([], []):
            raise AssertionError(
                f"Expected nothing of the step to be left, and found {left}."
            )

        return True

    return assertion
