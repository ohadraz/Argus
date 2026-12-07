"""A reader's two seams over the event log, against the database they are
seams over.

Every process that follows the log - the relay telling Slack, the intent reader
reading what people wrote - reads it through a backlog and keeps its place in a
row, and neither knows the other exists. So these ask the one question their
callers' unit tests cannot: that what was published really comes back, that
the place really outlives the process that moved it, and whether a reader has
passed an incident's first line - which a write-up asks of a reader it cannot
see, to wait for it.
"""

from __future__ import annotations

import psycopg
import pytest
from argus_testkit import Assertion, Scenario, calling
from core import utc_now
from core.events import AgentInvoked, IncidentEvent, OnsetDetected, StatusChanged
from core.models import Actor, Alert, IncidentStatus
from incident_record.following import events_since, has_passed, place_for
from incident_record.repository import events, incidents
from postgres import connect_from_env

A_READER = "slack"

# Where the log starts, said out loud: a reader that has never looked is at the
# beginning, and these tests read from there rather than from a place they had
# to arrange.
THE_BEGINNING = 0

# Bigger than anything published here - what is under test is the wiring, not
# how much of the log fits in one look.
A_GENEROUS_BATCH = 100

# A place far enough along to be unmistakable in a failure message, and
# meaningless otherwise.
SOME_PLACE = 4321


@pytest.mark.component
def test_the_log_hands_back_what_was_published_after_a_place(
        a_clean_database: None) -> None:
    # The seam is a function over the repository, and the repository is what
    # decides what "after" means. What this asks is only that a reader is
    # reading the real log rather than an empty one.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        the_log = events_since(connect_from_env)

        Scenario() \
            .given(
                calling(lambda: _publish(
                    conn,
                    AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR),
                    OnsetDetected(incident_id=incident_id, onset="2026-08-30T10:03:00Z"),
                    StatusChanged(incident_id=incident_id, to_status=IncidentStatus.RESOLVED)
                ))
            ) \
            .when(lambda: the_log(THE_BEGINNING, A_GENEROUS_BATCH)) \
            .then(_the_kinds_read_back_were(["agent-invoked",
                                             "onset-detected",
                                             "status-changed"]))


@pytest.mark.component
def test_a_place_moved_on_is_where_the_next_process_starts(
        a_clean_database: None) -> None:
    # The reason the place is a seam over a row rather than an attribute: the
    # reader that reads it next is a different process from the one that moved
    # it, and usually a different machine.
    a_place = place_for(connect_from_env, A_READER)

    Scenario() \
        .given(
            calling(lambda: a_place.move_to(SOME_PLACE))
        ) \
        .when(lambda: place_for(connect_from_env, A_READER).where()) \
        .then(_the_place_is(SOME_PLACE))


@pytest.mark.component
def test_a_reader_at_an_incident_s_first_line_has_passed_it(
        a_clean_database: None) -> None:
    # What a write-up waits on: a reader moves past a line only once it has dealt
    # with it, so a reader at the incident's first line has said it or recorded
    # that it never will.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        _publish(conn,
                 AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR),
                 AgentInvoked(incident_id=incident_id, agent=Actor.MITIGATION))
        its_first_line = _its_first_line(conn, incident_id)

    Scenario() \
        .given(
            calling(lambda: place_for(connect_from_env, A_READER).move_to(its_first_line))
        ) \
        .when(lambda: has_passed(connect_from_env, A_READER, incident_id)) \
        .then(_it_has_passed(expected=True))


@pytest.mark.component
def test_a_reader_at_a_later_line_of_the_incident_has_passed_its_first(
        a_clean_database: None) -> None:
    # Where a working relay usually is by the time a write-up asks: it has said
    # the incident's later lines too, so its place is past the first one rather
    # than on it.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        _publish(conn,
                 AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR),
                 AgentInvoked(incident_id=incident_id, agent=Actor.MITIGATION))
        its_last_line = _its_last_line(conn)

    Scenario() \
        .given(
            calling(lambda: place_for(connect_from_env, A_READER).move_to(its_last_line))
        ) \
        .when(lambda: has_passed(connect_from_env, A_READER, incident_id)) \
        .then(_it_has_passed(expected=True))


@pytest.mark.component
def test_a_reader_short_of_an_incident_s_first_line_has_not_passed_it(
        a_clean_database: None) -> None:
    # Past another incident's lines is not past this one's: the log is every
    # incident's, and a reader can be anywhere in it.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        an_earlier_incident_id = incidents.create(conn, some_alert, at=utc_now())
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        _publish(conn,
                 AgentInvoked(incident_id=an_earlier_incident_id, agent=Actor.INVESTIGATOR),
                 AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR))
        the_earlier_incident_s_line = _its_first_line(conn, an_earlier_incident_id)

    Scenario() \
        .given(
            calling(lambda: place_for(connect_from_env, A_READER).move_to(
                the_earlier_incident_s_line))
        ) \
        .when(lambda: has_passed(connect_from_env, A_READER, incident_id)) \
        .then(_it_has_passed(expected=False))


@pytest.mark.component
def test_a_reader_that_never_looked_has_not_passed_an_incident(
        a_clean_database: None) -> None:
    # A reader with no place kept is at the beginning of the log - a relay that
    # has yet to say its first line, or one started after the log was emptied -
    # and is waited for like any other reader still behind.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        _publish(conn, AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR))

    Scenario() \
        .when(lambda: has_passed(connect_from_env, A_READER, incident_id)) \
        .then(_it_has_passed(expected=False))


@pytest.mark.component
def test_an_incident_that_published_nothing_has_been_passed(
        a_clean_database: None) -> None:
    # Nothing published is nothing to say: a reader cannot fall behind a line
    # that does not exist, and a caller waiting for it would wait for nothing.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())

    Scenario() \
        .when(lambda: has_passed(connect_from_env, A_READER, incident_id)) \
        .then(_it_has_passed(expected=True))


def _publish(conn: psycopg.Connection, *published: IncidentEvent) -> None:
    """Publishes events and lets them land, as every real publisher does."""
    for event in published:
        events.record(conn, event)

    conn.commit()


def _the_kinds_read_back_were(
    expected: list[str]
) -> Assertion[list[events.RecordedEvent | events.UnreadableEvent]]:
    def assertion(read_back: list[events.RecordedEvent | events.UnreadableEvent]) -> bool:
        # One that could not be read is listed as what stopped it.
        kinds = [entry.event.kind if isinstance(entry, events.RecordedEvent)
                 else str(entry.unreadable) for entry in read_back]
        if kinds != expected:
            raise AssertionError(f"Expected the kinds {expected}, got {kinds}.")

        return True

    return assertion


def _its_first_line(conn: psycopg.Connection, incident_id: str) -> int:
    """Where the incident's account begins in the log - which a case that has
    just published it holds to be somewhere."""
    first = events.get_first_seq_of(conn, incident_id)

    if first is None:
        raise AssertionError(
            f"Expected incident [{incident_id}] to have a first line in the log, having "
            f"just published one, and it has none."
        )

    return first


def _its_last_line(conn: psycopg.Connection) -> int:
    """Where the log's last line is - in a case that published one incident's
    lines alone, that incident's last, and past its first where it said two."""
    read_back = events.get_since(conn, THE_BEGINNING, A_GENEROUS_BATCH)

    if len(read_back) < 2:
        raise AssertionError(
            f"Expected the log to hold at least two lines, having just published two, "
            f"and it holds {len(read_back)}."
        )

    return read_back[-1].seq


def _it_has_passed(*, expected: bool) -> Assertion[bool]:
    def assertion(passed: object) -> bool:
        if passed is not expected:
            raise AssertionError(
                f"Expected the reader to have passed the incident's first line: "
                f"{expected}; it reports {passed}."
            )

        return True

    return assertion


def _the_place_is(expected: int) -> Assertion[int]:
    def assertion(place: int) -> bool:
        if place != expected:
            raise AssertionError(f"Expected the place {expected}, got {place}.")

        return True

    return assertion
