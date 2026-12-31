"""Two relays running at once over one log, as while a new copy replaces the old one.

What is said, and that one relay says a line once however often it tries, is
`communication`'s and tested there. This is about the pass as the root makes it: whose
turn it is, which is a lock in the database, asked of a real one.

Nothing here runs side by side. The second relay makes its pass from inside the first
one's post, which is the moment the two would meet at.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import create_autospec

import psycopg
import pytest
from apps.relay import the_relays_pass
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    calling,
    the_answer_was,
    these_were_collected,
)
from chat_platform import ChatPlatformWrites, Line, Posted
from communication import Relay, a_chat_destination, saying_record_over
from core import utc_now
from core.models import Alert, IncidentStatus
from incident_events import AlertAcknowledged, IncidentEvent, StatusChanged
from incident_record import CHAT_RELAY, events_since, place_for
from incident_record.repository import events, incidents
from postgres import connect_from_env

SOME_ALERT = Alert(service="io-shop", alert_name="HighErrorRate")
DONT_CARE_CHANNEL = "C-dont-care"
DONT_CARE_MESSAGE = "1760000100.000200"
DONT_CARE_PLATFORM = "Slack"


@pytest.mark.component
def test_a_line_one_relay_is_posting_is_posted_by_no_other(a_clean_database: None) -> None:
    # The second finds it in the log, since the first moves its place past a line only
    # once it is said. Posted by both, each incident is told twice, in two threads.
    posted = Kept[str]()
    what_the_second_said = Kept[bool]()
    the_second = _a_relays_pass(posted)

    with connect_from_env() as conn:
        two_lines = _two_lines_of_an_incident(conn)

        Scenario() \
            .given(
                calling(lambda: _published(conn, two_lines)),
                the_first := _a_relays_pass(
                    posted, meanwhile=lambda: what_the_second_said.take(the_second())
                )
            ) \
            .when(the_first) \
            .then(all_of(
                the_answer_was(expected=True),
                _each_line_was_posted_once(posted, how_many=len(two_lines)),
                these_were_collected(what_the_second_said, [False])
            ))


@pytest.mark.component
def test_a_relay_refused_its_turn_says_only_what_the_other_left_once_it_is_done(
        a_clean_database: None) -> None:
    # The old copy is stopped once the new one runs, and the new one goes on from where
    # it got to: it has the turn once the old one gives it back, and says nothing again.
    posted = Kept[str]()
    the_second = _a_relays_pass(posted)

    with connect_from_env() as conn:
        first_line, second_line = _two_lines_of_an_incident(conn)

        Scenario() \
            .given(
                calling(lambda: _published(conn, [first_line])),
                calling(_a_relays_pass(posted, meanwhile=lambda: _made(the_second))),
                calling(lambda: _published(conn, [second_line]))
            ) \
            .when(the_second) \
            .then(all_of(
                the_answer_was(expected=True),
                _each_line_was_posted_once(posted, how_many=len([first_line, second_line]))
            ))


@pytest.mark.component
def test_the_log_is_told_of_the_unstarted_before_what_is_new_in_it_is_said(
        a_clean_database: None) -> None:
    # Told after, the line waits for the pass after this one.
    happened = Kept[str]()

    def said() -> bool:
        happened.take("said")

        return True

    Scenario() \
        .given(happened) \
        .when(
            lambda: the_relays_pass(connect_from_env, said,
                                    tell_of_the_unstarted=lambda: happened.take("told"))
        ) \
        .then(all_of(
            the_answer_was(expected=True),
            these_were_collected(happened, ["told", "said"])
        ))


@pytest.mark.component
def test_a_relay_refused_its_turn_tells_the_log_nothing(a_clean_database: None) -> None:
    # Two that each found an incident untold would each tell of it.
    told = Kept[str]()

    def the_other_ones_pass() -> bool:
        return the_relays_pass(connect_from_env, lambda: True,
                               tell_of_the_unstarted=lambda: told.take("told"))

    Scenario() \
        .given(told) \
        .when(
            lambda: the_relays_pass(connect_from_env, the_other_ones_pass,
                                    tell_of_the_unstarted=lambda: None)
        ) \
        .then(all_of(
            the_answer_was(expected=False),
            these_were_collected(told, [])
        ))


def _two_lines_of_an_incident(conn: psycopg.Connection) -> list[IncidentEvent]:
    """That an incident's alert was acknowledged and that it was escalated: two things a
    person is meant to hear, not published yet."""
    incident_id = incidents.create(conn, SOME_ALERT, at=utc_now())
    conn.commit()

    return [
        AlertAcknowledged(incident_id=incident_id, alert=SOME_ALERT, at=utc_now()),
        StatusChanged(incident_id=incident_id, to_status=IncidentStatus.ESCALATED, reported=None)
    ]


def _published(conn: psycopg.Connection, lines: list[IncidentEvent]) -> None:
    for line in lines:
        events.record(conn, line)

    conn.commit()


def _made(a_pass: Callable[[], bool]) -> None:
    """`a_pass`, made for what it does and not for what it says."""
    a_pass()


def _a_relays_pass(posted: Kept[str],
                   meanwhile: Callable[[], None] = lambda: None) -> Callable[[], bool]:
    """A relay as its process holds it, and the pass its root makes with it: over the real
    log, each line it posts kept in `posted`, and `meanwhile` happening while it posts the
    first of them."""
    relay = Relay(
        backlog=events_since(connect_from_env),
        place=place_for(connect_from_env, CHAT_RELAY),
        chat=_a_chat_platform(posted, meanwhile),
        saying_through=lambda chat: a_chat_destination(saying_record_over(connect_from_env),
                                                       channel=DONT_CARE_CHANNEL, chat=chat)
    )

    return lambda: the_relays_pass(connect_from_env, relay.say_what_is_new,
                                   tell_of_the_unstarted=lambda: None)


def _a_chat_platform(posted: Kept[str], meanwhile: Callable[[], None]) -> Any:
    """A chat platform that takes every message, `meanwhile` happening before it has
    answered to the first."""
    still_to_happen = [meanwhile]

    def post(_channel: str, line: Line, **_: object) -> Posted:
        if still_to_happen:
            still_to_happen.pop()()

        posted.take(line.text)

        return Posted(DONT_CARE_MESSAGE)

    chat = create_autospec(ChatPlatformWrites, instance=True)
    chat.name = DONT_CARE_PLATFORM
    chat.post.side_effect = post

    return chat


def _each_line_was_posted_once(posted: Kept[str], how_many: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if len(posted.taken) != how_many or len(set(posted.taken)) != how_many:
            raise AssertionError(
                f"Expected {how_many} lines posted, each once, and what was posted is "
                f"{posted.taken}."
            )

        return True

    return assertion
