"""An incident's history, as a write-up asks the record for it.

What each part of the incident is read as is `test_snapshot.py`'s. Here is what
the history adds to it: that the whole is read at one moment, over the
connections it was built on, and that what the incident spent is read apart from
it - as of when it is asked, and not of when the incident was read.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from argus_testkit import Assertion, Scenario, all_of, calling, the_answer_was
from core.models import Alert
from core.replay import CallType, ReplayEntry
from incident_record import HistoryOnRecord, the_snapshot_of
from incident_record.history import ReadingAt
from incident_record.repository import replay
from postgres import Connections, UnitOfWork, at_one_moment, connect_from_env
from postmortem_contract import IncidentSnapshot

from incident_record_test.framework.builders import an_incident_created_for

DONT_CARE_ALERT = Alert(service="kuki-service", alert_name="HighErrorRate")
DONT_CARE_MODEL = "kuki-model"
# An incident no row was ever written for.
NO_SUCH_INCIDENT = "00000000-0000-4000-8000-000000000000"


@pytest.mark.component
def test_an_incident_is_read_whole_at_the_moment_the_history_was_handed() -> None:
    # Over the connections it was built on: the moment is how they are read,
    # never where they come from.
    entered: list[Connections] = []

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)

    Scenario() \
        .given(
            a_history := HistoryOnRecord(connect_from_env, _a_moment_noted_in(entered))
        ) \
        .when(
            lambda: a_history.whole(incident_id)
        ) \
        .then(all_of(
            _it_is_the_snapshot_of(incident_id),
            _read_at_a_moment_of(entered, [connect_from_env])
        ))


@pytest.mark.component
def test_an_incident_is_read_at_one_moment_unless_the_history_is_handed_another() -> None:
    Scenario() \
        .when(
            lambda: HistoryOnRecord(connect_from_env).reading_at
        ) \
        .then(
            _it_is(at_one_moment)
        )


@pytest.mark.component
def test_an_incident_nobody_opened_has_no_history() -> None:
    Scenario() \
        .given(
            a_history := HistoryOnRecord(connect_from_env)
        ) \
        .when(
            lambda: a_history.whole(NO_SUCH_INCIDENT)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.component
def test_the_tokens_spent_count_the_calls_made_since_the_incident_was_read() -> None:
    # A write-up's own calls are made after it reads the incident, and what the
    # incident cost includes them.
    some_tokens_spent_before = 9_148
    some_tokens_spent_since = 1_204

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)

    a_history = HistoryOnRecord(connect_from_env)

    Scenario() \
        .given(
            calling(lambda: _a_model_call_spending(some_tokens_spent_before, incident_id)),
            calling(lambda: a_history.whole(incident_id)),
            calling(lambda: _a_model_call_spending(some_tokens_spent_since, incident_id))
        ) \
        .when(
            lambda: a_history.tokens_spent(incident_id)
        ) \
        .then(
            the_answer_was(some_tokens_spent_before + some_tokens_spent_since)
        )


def _a_model_call_spending(tokens: int, incident_id: str) -> None:
    """One model call filed in the replay log, and committed."""
    with connect_from_env() as conn:
        replay.record(conn, ReplayEntry(
            incident_id=incident_id,
            call_type=CallType.LLM,
            target=DONT_CARE_MODEL,
            request={},
            response={"input_tokens": tokens, "output_tokens": 0}
        ))


def _a_moment_noted_in(entered: list[Connections]) -> ReadingAt:
    """A stand-in for the moment a history is read at, noting in `entered` the
    connections each was taken over, and handing out one of theirs."""
    @contextmanager
    def a_moment(connections: Connections) -> Iterator[UnitOfWork]:
        entered.append(connections)
        with connections() as work:
            yield work

    return a_moment


def _it_is_the_snapshot_of(incident_id: str) -> Assertion[IncidentSnapshot | None]:
    def assertion(read: IncidentSnapshot | None) -> bool:
        with connect_from_env() as conn:
            expected = the_snapshot_of(conn, incident_id)

        if expected is None or read != expected:
            raise AssertionError(
                f"Expected the history to hold the incident [{incident_id}] whole, as "
                f"[{expected}], got [{read}]."
            )

        return True

    return assertion


def _read_at_a_moment_of(entered: list[Connections],
                         expected: list[Connections]) -> Assertion[object]:
    def assertion(_read: object) -> bool:
        if entered != expected:
            raise AssertionError(
                f"Expected the incident read once, at a moment over {expected}, and it was "
                f"read at {len(entered)}, over {entered}"
            )

        return True

    return assertion


def _it_is(expected: object) -> Assertion[object]:
    def assertion(found: object) -> bool:
        if found is not expected:
            raise AssertionError(
                f"Expected an incident to be read at [{expected}] unless the history is "
                f"handed another moment, and it is read at [{found}]."
            )

        return True

    return assertion
