"""The relay over the real log, which is the thing that actually runs.

`relaying` decides what gets said and in what order and knows about no database
at all, and the log and the place it reads through are `incident_record`' and
tested there. What is left to ask here is the two together: that everything
published is said once, that a second look with nothing new says nothing, and
that a line is tried until every message of it was taken or refused for good -
with none of those the chat platform took posted again.

A component test rather than an integration one: what talks to postgres is
`incident_record`' repositories, which have integration tests of their own.
This is one module through its own front door with the infrastructure it cannot
fake behind it, and the chat platform a mock of its port: which one a deployment
talks in is its root's to choose.
"""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import Mock

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    attempting,
    calling,
    one_record_was_logged,
)
from chat_platform import Posted
from communication.relaying import Relay
from communication.saying import a_briefing, a_chat_destination, a_destination_per_register
from communication.saying_record import saying_record_over
from core import utc_now
from core.models import (
    CHAT_THREAD,
    Alert,
    IncidentStatus,
    a_chat_resolution_offer,
    a_chat_withdrawal_offer,
    the_place_of,
)
from incident_events import (
    EVENT_SHAPES,
    AlertAcknowledged,
    ExecutiveSynopsisWritten,
    IncidentEvent,
    PostmortemWritten,
    StatusChanged,
)
from incident_record import CHAT_RELAY, events_since, place_for
from incident_record.repository import events, incidents, references
from postgres import Connections, connect_from_env

from communication_test.framework.assertions import (
    it_said_nothing,
    it_said_something,
    the_gaps_written_down_are,
    the_lines_said_were,
)
from communication_test.framework.builders import (
    a_destination_that_takes_everything,
    a_relay_saying_everything_to,
    an_incident_with_a_synopsis,
    three_steps_of,
)
from communication_test.framework.chat import (
    THE_CHAT_PLATFORM,
    TOLD_TO_WAIT,
    a_chat,
    the_channels_posted_to,
    the_lines_posted,
    the_posts_asked_for_were,
)

A_WAR_ROOM = "C-war-room"
# Where write-ups are kept, somewhere other than where incidents are worked.
AN_ARCHIVE = "C-postmortems"
# Two people an executive synopsis is sent to, in the order they are configured.
A_MEMBER = "U-some-member"
ANOTHER_MEMBER = "U-another-member"
# The messages two offers were made in, and what the platform answers a rewrite of the
# one it no longer holds.
AN_OFFER_HELD = "some-offer"
AN_OFFER_GONE = "another-offer"
NO_SUCH_MESSAGE = "some-refusal"
DONT_CARE_ALERT = Alert(service="io-shop", alert_name="HighErrorRate")
DONT_CARE_PROSE = "dont care"
DONT_CARE_MESSAGE = "dont care"
DONT_CARE_BRIEFED_TO = ""
DONT_CARE_ARGUS_AT = ""


@pytest.mark.component
def test_a_relay_over_the_real_log_says_what_was_published_and_then_stops(
        a_clean_database: None) -> None:
    # The two seams and the flow together: everything published is said
    # once, and a second look with nothing new to say says nothing.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        a_destination = a_destination_that_takes_everything()

        Scenario() \
            .given(
                a_relay := a_relay_saying_everything_to(
                    a_destination,
                    backlog=events_since(connect_from_env),
                    place=place_for(connect_from_env, CHAT_RELAY)),
                calling(lambda: _publish(conn, *three_steps_of(incident_id))),
                calling(lambda: a_relay.say_what_is_new())
            ) \
            .when(lambda: a_relay.say_what_is_new()) \
            .then(all_of(
                it_said_nothing(),
                the_lines_said_were(a_destination, ["onset-detected",
                                                    "action-taken",
                                                    "status-changed"])
            ))


@pytest.mark.component
def test_an_incident_whose_alert_cannot_be_read_is_still_told_and_so_is_the_next(
        a_clean_database: None) -> None:
    # Its first line carries the alert, so it is passed over. The line saying
    # it was escalated is one a person has to hear - and looking up the names
    # in that line reads the account the unreadable one is in. Raised there,
    # every start of the relay would end at the same line, and no incident
    # would be told of again.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")
    another_alert = Alert(service="io-shop", alert_name="HighLatency")
    chat = a_chat()

    with connect_from_env() as conn:
        unreadable_id = incidents.create(conn, some_alert, at=utc_now())
        next_id = incidents.create(conn, another_alert, at=utc_now())
        opened = AlertAcknowledged(incident_id=unreadable_id, alert=some_alert, at=utc_now())
        escalated = StatusChanged(incident_id=unreadable_id, to_status=IncidentStatus.ESCALATED,
                                  reported=None)
        the_next_opened = AlertAcknowledged(incident_id=next_id, alert=another_alert,
                                            at=utc_now())

        Scenario() \
            .given(
                a_relay := _a_relay_to_the_war_room(chat),
                calling(lambda: _publish(conn, opened, escalated, the_next_opened)),
                calling(lambda: _rewritten(conn, opened, "payload = '{}'"))
            ) \
            .when(lambda: a_relay.say_what_is_new()) \
            .then(all_of(
                it_said_something(),
                _the_lines_say(chat, ["escalated", another_alert.alert_name]),
                _the_relay_has_got_to(conn, the_next_opened)
            ))


@pytest.mark.component
def test_a_line_before_one_a_newer_release_wrote_is_said_and_the_relay_waits_after_it(
        a_clean_database: None, caplog: pytest.LogCaptureFixture) -> None:
    # An upgrade part-way through: the incident's later line is one this relay
    # cannot read yet, and the earlier one it can. Looking up the earlier one's
    # names reads both.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")
    chat = a_chat()

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        opened = AlertAcknowledged(incident_id=incident_id, alert=some_alert, at=utc_now())
        escalated = StatusChanged(incident_id=incident_id, to_status=IncidentStatus.ESCALATED,
                                  reported=None)

        Scenario() \
            .given(
                a_relay := _a_relay_to_the_war_room(chat),
                calling(lambda: _publish(conn, opened, escalated)),
                calling(lambda: _rewritten(conn, escalated,
                                           f"shape = {EVENT_SHAPES.current(escalated.kind) + 1}"))
            ) \
            .when(lambda: a_relay.say_what_is_new()) \
            .then(all_of(
                it_said_something(),
                _the_lines_say(chat, [some_alert.alert_name]),
                _the_relay_has_got_to(conn, opened),
                one_record_was_logged(
                    caplog, "communication.relaying", logging.ERROR,
                    "relay waiting: an event was written by a newer release")
            ))


@pytest.mark.component
def test_a_line_whose_place_cannot_be_moved_is_posted_once_however_often_it_is_tried(
        a_clean_database: None) -> None:
    # A database with no room left answers every read and refuses every write.
    # The line is in the channel and the place cannot say so, so every look
    # finds it again - every two seconds, for as long as it lasts.
    a_database = _ADatabaseThatRefusesWrites()
    chat = a_chat()

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        opened = AlertAcknowledged(incident_id=incident_id, alert=DONT_CARE_ALERT, at=utc_now())

        Scenario() \
            .given(
                a_relay := _a_relay_to_the_war_room(chat, place_kept_in=a_database),
                calling(lambda: _publish(conn, opened)),
                calling(attempting(lambda: a_relay.say_what_is_new())),
                calling(attempting(lambda: a_relay.say_what_is_new())),
                calling(lambda: _it_has_reached(chat, A_WAR_ROOM)),
                calling(a_database.takes_writes_again)
            ) \
            .when(lambda: a_relay.say_what_is_new()) \
            .then(all_of(
                it_said_something(),
                the_posts_asked_for_were(chat, [A_WAR_ROOM]),
                _the_relay_has_got_to(conn, opened)
            ))


@pytest.mark.component
def test_a_first_line_whose_thread_could_not_be_kept_is_posted_once_and_its_thread_kept(
        a_clean_database: None) -> None:
    # Not only the place: the first line's message is the thread every later
    # line replies in. Remembered as said and no more, the line would be done
    # with and the rest of the incident would have no thread to join.
    some_message = "some-message"
    a_database = _ADatabaseThatRefusesWrites()
    chat = a_chat(posting=[Posted(message=some_message)])

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        opened = AlertAcknowledged(incident_id=incident_id, alert=DONT_CARE_ALERT, at=utc_now())

        Scenario() \
            .given(
                a_relay := _a_relay_to_the_war_room(chat, thread_kept_in=a_database),
                calling(lambda: _publish(conn, opened)),
                calling(attempting(lambda: a_relay.say_what_is_new())),
                calling(lambda: _it_has_reached(chat, A_WAR_ROOM)),
                calling(a_database.takes_writes_again)
            ) \
            .when(lambda: a_relay.say_what_is_new()) \
            .then(all_of(
                it_said_something(),
                the_posts_asked_for_were(chat, [A_WAR_ROOM]),
                _the_thread_kept_is(conn, incident_id, (A_WAR_ROOM, some_message)),
                _the_relay_has_got_to(conn, opened)
            ))


@pytest.mark.component
def test_a_write_up_and_the_pointer_to_it_both_land_and_each_once(
        a_clean_database: None) -> None:
    # One line in two channels. The archive has the write-up and the database
    # would not keep its thread, so the war room was not told yet: the next look
    # owes the war room its pointer, and the archive nothing. Remembered as a
    # line and not by channel, the pointer would be taken for the write-up said
    # again, and the war room would never hear that one exists.
    a_database = _ADatabaseThatRefusesWrites()
    chat = a_chat()

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        written = _the_write_up_of(incident_id)

        Scenario() \
            .given(
                a_relay := _a_relay_filing_write_ups(chat, archive_kept_in=a_database),
                calling(lambda: _publish(conn, written)),
                calling(attempting(lambda: a_relay.say_what_is_new())),
                calling(lambda: _it_has_reached(chat, AN_ARCHIVE)),
                calling(a_database.takes_writes_again)
            ) \
            .when(lambda: a_relay.say_what_is_new()) \
            .then(all_of(
                it_said_something(),
                the_posts_asked_for_were(chat, [AN_ARCHIVE, A_WAR_ROOM]),
                _the_relay_has_got_to(conn, written)
            ))


@pytest.mark.component
def test_a_pointer_told_to_wait_lands_on_a_later_look(
        a_clean_database: None) -> None:
    # The write-up is in the archive and nobody in the war room knows it. The
    # line is not finished until they do, and the write-up is not filed again
    # while it waits. The first look fails to keep the archive's thread, so that
    # the wait after it is met by the pointer: the only post left to make.
    a_database = _ADatabaseThatRefusesWrites()
    chat = a_chat(posting=[Posted(message=DONT_CARE_MESSAGE), TOLD_TO_WAIT])

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        written = _the_write_up_of(incident_id)

        Scenario() \
            .given(
                a_relay := _a_relay_filing_write_ups(chat, archive_kept_in=a_database),
                calling(lambda: _publish(conn, written)),
                calling(attempting(lambda: a_relay.say_what_is_new())),
                calling(lambda: _it_has_reached(chat, AN_ARCHIVE)),
                calling(a_database.takes_writes_again),
                calling(lambda: a_relay.say_what_is_new())
            ) \
            .when(lambda: a_relay.say_what_is_new()) \
            .then(all_of(
                it_said_something(),
                the_posts_asked_for_were(chat, [AN_ARCHIVE, A_WAR_ROOM, A_WAR_ROOM]),
                the_gaps_written_down_are(conn, incident_id, []),
                _the_relay_has_got_to(conn, written)
            ))


@pytest.mark.component
def test_a_button_told_to_wait_goes_on_a_later_look_and_one_refused_is_written_down_once(
        a_clean_database: None) -> None:
    # Two offers the ending leaves with nothing to answer. The platform asks for
    # the first to be rewritten later, and does not hold the second. The line
    # waits for the first, and the second is refused on each of the looks that
    # takes. The first look fails to keep the thread, so that the ending itself
    # is posted before either is rewritten.
    refused = Posted(message=None, refusal=NO_SUCH_MESSAGE)
    a_database = _ADatabaseThatRefusesWrites()
    chat = a_chat(rewriting=[TOLD_TO_WAIT, refused, Posted(message=AN_OFFER_HELD), refused])

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        resolved = StatusChanged(incident_id=incident_id, to_status=IncidentStatus.RESOLVED,
                                 reported=None)

        Scenario() \
            .given(
                a_relay := _a_relay_to_the_war_room(chat, thread_kept_in=a_database),
                calling(lambda: _two_offers_are_remembered_on(conn, incident_id)),
                calling(lambda: _publish(conn, resolved)),
                calling(attempting(lambda: a_relay.say_what_is_new())),
                calling(a_database.takes_writes_again),
                calling(lambda: a_relay.say_what_is_new())
            ) \
            .when(lambda: a_relay.say_what_is_new()) \
            .then(all_of(
                it_said_something(),
                the_posts_asked_for_were(chat, [A_WAR_ROOM]),
                _the_rewrites_asked_for_were(chat, [AN_OFFER_HELD, AN_OFFER_GONE,
                                                    AN_OFFER_HELD, AN_OFFER_GONE]),
                the_gaps_written_down_are(conn, incident_id, [(A_WAR_ROOM, NO_SUCH_MESSAGE)]),
                _the_relay_has_got_to(conn, resolved)
            ))


@pytest.mark.component
def test_a_synopsis_that_stopped_part_way_is_sent_to_nobody_twice(
        a_clean_database: None) -> None:
    # The first person has it, the database would not keep that they do, and the
    # second was not reached. The next look sends it to the second alone.
    a_database = _ADatabaseThatRefusesWrites()
    chat = a_chat()

    with connect_from_env() as conn:
        written = ExecutiveSynopsisWritten(incident_id=an_incident_with_a_synopsis(conn))

        Scenario() \
            .given(
                a_relay := Relay(
                    backlog=events_since(connect_from_env),
                    place=place_for(connect_from_env, CHAT_RELAY),
                    chat=chat,
                    saying_through=lambda chat: a_briefing(
                        saying_record_over(a_database),
                        sent_to=f"{A_MEMBER},{ANOTHER_MEMBER}", chat=chat,
                        argus_at=DONT_CARE_ARGUS_AT)),
                calling(lambda: _publish(conn, written)),
                calling(attempting(lambda: a_relay.say_what_is_new())),
                calling(lambda: _it_has_reached(chat, A_MEMBER)),
                calling(a_database.takes_writes_again)
            ) \
            .when(lambda: a_relay.say_what_is_new()) \
            .then(all_of(
                it_said_something(),
                the_posts_asked_for_were(chat, [A_MEMBER, ANOTHER_MEMBER]),
                _the_relay_has_got_to(conn, written)
            ))


class _ADatabaseThatRefusesWrites:
    """The suite's own database, answering every read and refusing every write
    until it is told to take them again - as one with no room left does."""

    def __init__(self) -> None:
        self._refusing = True

    def __call__(self) -> psycopg.Connection:
        conn = connect_from_env()
        conn.read_only = self._refusing

        return conn

    def takes_writes_again(self) -> None:
        self._refusing = False


def _a_relay_to_the_war_room(chat: Mock,
                             *,
                             place_kept_in: Connections = connect_from_env,
                             thread_kept_in: Connections = connect_from_env) -> Relay:
    """The relay over the real log, saying every line to the war room - with its
    place, and what it keeps of the incident, each written where the case
    says."""
    return Relay(
        backlog=events_since(connect_from_env),
        place=place_for(place_kept_in, CHAT_RELAY),
        chat=chat,
        saying_through=lambda chat: a_chat_destination(saying_record_over(thread_kept_in),
                                                       channel=A_WAR_ROOM, chat=chat)
    )


def _a_relay_filing_write_ups(chat: Mock, *, archive_kept_in: Connections) -> Relay:
    """The relay over the real log, with the destinations its process builds:
    write-ups go to an archive of their own, and the war room is told so. What
    is kept of the archive is written where the case says."""
    return Relay(
        backlog=events_since(connect_from_env),
        place=place_for(connect_from_env, CHAT_RELAY),
        chat=chat,
        saying_through=lambda chat: a_destination_per_register(
            conversation=a_chat_destination(saying_record_over(connect_from_env),
                                            channel=A_WAR_ROOM, chat=chat),
            archive=a_chat_destination(saying_record_over(archive_kept_in),
                                       channel=AN_ARCHIVE, chat=chat),
            briefing=a_briefing(saying_record_over(connect_from_env),
                                sent_to=DONT_CARE_BRIEFED_TO, chat=chat,
                                argus_at=DONT_CARE_ARGUS_AT),
            argus_at=DONT_CARE_ARGUS_AT,
            filed_in=AN_ARCHIVE)
    )


def _the_write_up_of(incident_id: str) -> IncidentEvent:
    return PostmortemWritten(incident_id=incident_id,
                             executive_summary=DONT_CARE_PROSE,
                             cause_in_plain_words=DONT_CARE_PROSE)


def _two_offers_are_remembered_on(conn: psycopg.Connection, incident_id: str) -> None:
    """An offer to resolve and an offer to withdraw, each remembered by the
    incident - which has no thread, so its next line is the one that opens
    it."""
    references.add(conn, incident_id, [
        a_chat_resolution_offer(THE_CHAT_PLATFORM, A_WAR_ROOM, AN_OFFER_HELD),
        a_chat_withdrawal_offer(THE_CHAT_PLATFORM, A_WAR_ROOM, AN_OFFER_GONE)
    ])
    conn.commit()


def _it_has_reached(chat: Mock, channel: str) -> None:
    """Refuses to go on unless the tries before this got as far as a post.

    They were expected to fail, and one that failed before it posted anything
    would leave a case that only one post was ever made in.
    """
    reached = the_channels_posted_to(chat)

    if channel not in reached:
        raise AssertionError(
            f"Expected a message in [{channel}] before the next look, the channels reached "
            f"were {reached}."
        )


def _the_rewrites_asked_for_were(chat: Mock, messages: list[str]) -> Assertion[Any]:
    """These messages of the war room asked to be rewritten, in that order. A
    rewrite leaves no button."""
    def assertion(_: Any) -> bool:
        asked_for = [asked.args[:2] for asked in chat.rewrite.call_args_list]
        expected = [(A_WAR_ROOM, message) for message in messages]

        if asked_for != expected:
            raise AssertionError(f"Expected {expected} rewritten, got {asked_for}.")

        return True

    return assertion


def _the_thread_kept_is(conn: psycopg.Connection,
                        incident_id: str,
                        expected: tuple[str, str]) -> Assertion[Any]:
    """The one thread the incident is told in, as its channel and message."""
    def assertion(_: Any) -> bool:
        kept = [the_place_of(value)
                for value in references.get_values_for(conn, incident_id, CHAT_THREAD)]

        if kept != [expected]:
            raise AssertionError(f"Expected the thread {expected} kept, got {kept}.")

        return True

    return assertion


def _rewritten(conn: psycopg.Connection, event: IncidentEvent, assignment: str) -> None:
    """The event's row with one column set by hand, and committed - standing in
    for a row a newer release or a step gone wrong left behind, which the
    repository itself never writes."""
    conn.execute(f"UPDATE incident_event SET {assignment} WHERE id = %s", (event.id,))
    conn.commit()


def _the_lines_say(chat: Mock, expected: list[str]) -> Assertion[Any]:
    """One line for each of `expected`, in that order, each saying it."""
    def assertion(_: Any) -> bool:
        said = [line.text for line in the_lines_posted(chat)]

        if (len(said) != len(expected)
                or any(words.lower() not in text.lower()
                       for words, text in zip(expected, said, strict=True))):
            raise AssertionError(f"Expected lines saying {expected}, got {said}.")

        return True

    return assertion


def _the_relay_has_got_to(conn: psycopg.Connection, event: IncidentEvent) -> Assertion[Any]:
    """The relay's place is at `event`: dealt with, and nothing after it."""
    def assertion(_: Any) -> bool:
        row = conn.execute("SELECT seq FROM incident_event WHERE id = %s",
                           (event.id,)).fetchone()
        expected = row[0] if row is not None else None
        place = place_for(connect_from_env, CHAT_RELAY).where()

        if place != expected:
            raise AssertionError(
                f"Expected the relay to have got to [{event.kind}], at [{expected}], "
                f"and it is at [{place}]."
            )

        return True

    return assertion


def _publish(conn: psycopg.Connection, *published: IncidentEvent) -> None:
    """Publishes events and lets them land, as every real publisher does."""
    for event in published:
        events.record(conn, event)

    conn.commit()
