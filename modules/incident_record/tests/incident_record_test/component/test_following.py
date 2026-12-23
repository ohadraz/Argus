"""Whether a reader has passed an incident's first line, asked of the log and the
reader's place as the database holds them.

A write-up asks it of a reader it cannot see, to wait for it: a reader at the
incident's first line or past it has passed it, one short of it or one that
never looked has not, and an incident that published nothing has no line to
pass.
"""

from __future__ import annotations

import psycopg
import pytest
from argus_testkit import Assertion, Scenario, calling
from core import utc_now
from core.models import Actor, Alert
from incident_events import AgentInvoked
from incident_record.following import has_passed, place_for
from incident_record.repository import events, incidents
from postgres import connect_from_env

from incident_record_test.framework.publishing import publish

A_READER = "slack"

# Where the log starts, said out loud: a reader that has never looked is at the
# beginning, and these tests read from there rather than from a place they had
# to arrange.
THE_BEGINNING = 0

# Bigger than anything published here, so one look reads the whole log.
A_GENEROUS_BATCH = 100


@pytest.mark.component
def test_a_reader_at_an_incident_s_first_line_has_passed_it(
        a_clean_database: None) -> None:
    # What a write-up waits on: a reader moves past a line only once it has dealt
    # with it, so a reader at the incident's first line has said it or recorded
    # that it never will.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        publish(conn,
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
        publish(conn,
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
        publish(conn,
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
        publish(conn, AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR))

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
