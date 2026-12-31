"""An incident's history, as each write-up asks the record for it.

What each part of the incident is read as is `test_snapshot.py`'s. Here is what
the history adds to it: that the whole is read at one moment, over the
connections it was built on; that a written-up incident - its alert, its stored
postmortem and its account - is read at one too, and is none without its
postmortem; and that what the incident spent is read apart from either - as of
when it is asked, and not of when the incident was read.
"""

from __future__ import annotations

from collections.abc import Generator, Iterator
from contextlib import contextmanager
from datetime import timedelta

import psycopg
import pytest
from argus_testkit import Assertion, Scenario, all_of, calling, the_answer_was
from core import utc_now
from core.models import Alert, IncidentStatus
from core.replay import CallType, ReplayEntry
from incident_events import AlertAcknowledged, IncidentEvent, StatusChanged
from incident_record import HistoryOnRecord, the_snapshot_of
from incident_record.history import ReadingAt
from incident_record.repository import events, postmortems, replay
from postgres import Connections, UnitOfWork, at_one_moment, connect_from_env
from postmortem_contract import IncidentSnapshot, PostmortemDocument, WrittenUpIncident

from incident_record_test.framework.builders import (
    a_postmortem_document,
    a_postmortem_document_with_every_field,
    an_incident_created_for,
)

DONT_CARE_ALERT = Alert(service="kuki-service", alert_name="HighErrorRate")
DONT_CARE_MODEL = "kuki-model"
# An incident no row was ever written for.
NO_SUCH_INCIDENT = "00000000-0000-4000-8000-000000000000"


@pytest.mark.component
def test_an_incident_is_read_whole_at_the_moment_the_history_was_handed() -> None:
    # Over the connections it was built on: the moment is how they are read,
    # never where they come from.
    entered: list[Connections] = []
    left: list[Connections] = []

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)

    Scenario() \
        .given(
            a_history := HistoryOnRecord(connect_from_env, _a_moment_noted_in(entered, left))
        ) \
        .when(
            lambda: a_history.whole(incident_id)
        ) \
        .then(all_of(
            _it_is_the_snapshot_of(incident_id),
            _read_at_a_moment_of(connect_from_env, entered, left)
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
def test_a_written_up_incident_holds_its_alert_its_stored_postmortem_and_its_account() -> None:
    # The account in the order it was said: the line said last is dated the
    # earlier, so an account put in the order of its dates comes back turned
    # round.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")
    a_document = a_postmortem_document_with_every_field()

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, some_alert)
        said_first = AlertAcknowledged(incident_id=incident_id, alert=some_alert)
        said_last = StatusChanged(incident_id=incident_id, to_status=IncidentStatus.RESOLVED,
                                  at=said_first.at - timedelta(minutes=1),
                                  reported=None)
        events.record(conn, said_first)
        events.record(conn, said_last)
        postmortems.record(conn, incident_id, a_document, at=utc_now())

    Scenario() \
        .given(
            a_history := HistoryOnRecord(connect_from_env)
        ) \
        .when(
            lambda: a_history.written_up(incident_id)
        ) \
        .then(
            _it_is_written_up_as(some_alert, incident_id, a_document, [said_first, said_last])
        )


@pytest.mark.component
def test_a_written_up_incident_is_read_at_the_one_moment_the_history_was_handed() -> None:
    # Every part of it: the history's own connections refuse here, so a part
    # read anywhere but at the moment is refused. And the moment is over once
    # the answer is back, since what the asker does next waits on other systems.
    entered: list[Connections] = []
    left: list[Connections] = []
    some_connections = _connections_no_read_may_open()

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        postmortems.record(conn, incident_id, a_postmortem_document(), at=utc_now())

    Scenario() \
        .given(
            a_history := HistoryOnRecord(some_connections, _a_moment_noted_in(entered, left))
        ) \
        .when(
            lambda: a_history.written_up(incident_id)
        ) \
        .then(all_of(
            _there_is_one(),
            _read_at_a_moment_of(some_connections, entered, left)
        ))


@pytest.mark.component
def test_an_incident_with_no_postmortem_is_not_written_up() -> None:
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)

    Scenario() \
        .given(
            a_history := HistoryOnRecord(connect_from_env)
        ) \
        .when(
            lambda: a_history.written_up(incident_id)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.component
def test_an_incident_nobody_opened_is_not_written_up() -> None:
    Scenario() \
        .given(
            a_history := HistoryOnRecord(connect_from_env)
        ) \
        .when(
            lambda: a_history.written_up(NO_SUCH_INCIDENT)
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
            response={},
            input_tokens=tokens,
            output_tokens=0
        ))


def _a_moment_noted_in(entered: list[Connections], left: list[Connections]) -> ReadingAt:
    """A stand-in for the moment a history is read at, noting the connections
    each was taken over - in `entered` as it opens, and in `left` as the reading
    is done with it.

    It hands out a connection of its own rather than one of theirs, so a case
    can hand the history connections that open none."""
    @contextmanager
    def a_moment(connections: Connections) -> Iterator[UnitOfWork]:
        entered.append(connections)
        with connect_from_env() as work:
            yield work
        left.append(connections)

    return a_moment


def _connections_no_read_may_open() -> Connections:
    @contextmanager
    def no_connections() -> Generator[psycopg.Connection]:
        raise AssertionError(
            "Expected every part read at the moment, and one opened a connection of its own.")
        yield

    return no_connections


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


def _it_is_written_up_as(alert: Alert,
                         incident_id: str,
                         document: PostmortemDocument,
                         account: list[IncidentEvent]) -> Assertion[WrittenUpIncident | None]:
    """The incident written up, its postmortem `document` as stored: the same in
    every field, once it is a row of this incident's."""
    def assertion(read: WrittenUpIncident | None) -> bool:
        if read is None:
            raise AssertionError(
                f"Expected the incident [{incident_id}] written up, got none.")

        stored = PostmortemDocument.model_validate(read.postmortem.model_dump())
        wanted = {"alert": alert, "postmortem's incident": incident_id,
                  "postmortem": document, "account": account}
        got = {"alert": read.alert, "postmortem's incident": read.postmortem.incident_id,
               "postmortem": stored, "account": read.account}
        wrong = {part: (expected, got[part]) for part, expected in wanted.items()
                 if got[part] != expected}
        if wrong:
            raise AssertionError(
                f"Expected the incident [{incident_id}] written up as it is on record, and "
                f"{sorted(wrong)} differed, in (expected, got) {wrong}")

        return True

    return assertion


def _there_is_one() -> Assertion[WrittenUpIncident | None]:
    def assertion(read: WrittenUpIncident | None) -> bool:
        if read is None:
            raise AssertionError("Expected an incident written up, got none.")

        return True

    return assertion


def _read_at_a_moment_of(expected: Connections,
                         entered: list[Connections],
                         left: list[Connections]) -> Assertion[object]:
    """That one moment was read at, taken over `expected`, and that it was over
    by the time the answer came back."""
    def assertion(_read: object) -> bool:
        if entered != [expected]:
            raise AssertionError(
                f"Expected the incident read once, at a moment over [{expected}], and it was "
                f"read at {len(entered)}, over {entered}"
            )

        if left != entered:
            raise AssertionError(
                f"Expected the moment the incident was read at to be over with the answer, "
                f"and of {len(entered)} opened {len(left)} were."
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
