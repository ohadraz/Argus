"""The relay over the real log, which is the thing that actually runs.

`relaying` decides what gets said and in what order and knows about no database
at all, and the log and the place it reads through are `incident_record`' and
tested there. What is left to ask here is the two together: that everything
published is said once, and that a second look with nothing new says
nothing.

A component test rather than an integration one: what talks to postgres is
`incident_record`' repositories, which have integration tests of their own.
This is one module through its own front door with the infrastructure it cannot
fake behind it.
"""

from __future__ import annotations

import logging
from typing import Any

import psycopg
import pytest
from argus_testkit import Assertion, Scenario, all_of, as_handed, calling, one_record_was_logged
from chat_platform.slack import Slack, SlackSettings
from communication.relaying import Destination, relay_once
from communication.saying import a_chat_destination
from core import utc_now
from core.models import Alert, IncidentStatus
from core.stored import SHIPPED
from incident_events import AlertAcknowledged, IncidentEvent, StatusChanged
from incident_record.following import CHAT_RELAY, events_since, place_for
from incident_record.repository import events, incidents
from postgres import connect_from_env
from slack_sdk import WebClient

from communication_test.framework.assertions import it_said, the_lines_said_were
from communication_test.framework.builders import (
    a_destination_that_takes_everything,
    three_steps_of,
)
from communication_test.framework.slack import messages_posted_to

A_WAR_ROOM = "C-war-room"
DONT_CARE_TOKEN = "xoxb-dont-care"
DONT_CARE_SIGNING_SECRET = ""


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
                calling(lambda: _publish(conn, *three_steps_of(incident_id))),
                calling(lambda: relay_once(events_since(connect_from_env),
                                           place_for(connect_from_env, CHAT_RELAY),
                                           a_destination))
            ) \
            .when(lambda: relay_once(events_since(connect_from_env),
                                     place_for(connect_from_env, CHAT_RELAY),
                                     a_destination)) \
            .then(all_of(
                it_said(0),
                the_lines_said_were(a_destination, ["onset-detected",
                                                    "action-taken",
                                                    "status-changed"])
            ))


@pytest.mark.component
def test_an_incident_whose_alert_cannot_be_read_is_still_told_and_so_is_the_next(
        slack: str, a_clean_database: None) -> None:
    # Its first line carries the alert, so it is passed over. The line saying
    # it was escalated is one a person has to hear - and looking up the names
    # in that line reads the account the unreadable one is in. Raised there,
    # every start of the relay would end at the same line, and no incident
    # would be told of again.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")
    another_alert = Alert(service="io-shop", alert_name="HighLatency")

    with connect_from_env() as conn:
        unreadable_id = incidents.create(conn, some_alert, at=utc_now())
        next_id = incidents.create(conn, another_alert, at=utc_now())
        opened = AlertAcknowledged(incident_id=unreadable_id, alert=some_alert, at=utc_now())
        escalated = StatusChanged(incident_id=unreadable_id, to_status=IncidentStatus.ESCALATED)
        the_next_opened = AlertAcknowledged(incident_id=next_id, alert=another_alert,
                                            at=utc_now())

        Scenario() \
            .given(
                calling(lambda: _publish(conn, opened, escalated, the_next_opened)),
                calling(lambda: _rewritten(conn, opened, "payload = '{}'"))
            ) \
            .when(lambda: relay_once(events_since(connect_from_env),
                                     place_for(connect_from_env, CHAT_RELAY),
                                     _the_war_room(slack))) \
            .then(all_of(
                it_said(2),
                _slack_was_told_of(slack, ["escalated", another_alert.alert_name]),
                _the_relay_has_got_to(conn, the_next_opened)
            ))


@pytest.mark.component
def test_a_line_before_one_a_newer_release_wrote_is_said_and_the_relay_waits_after_it(
        slack: str, a_clean_database: None, caplog: pytest.LogCaptureFixture) -> None:
    # An upgrade part-way through: the incident's later line is one this relay
    # cannot read yet, and the earlier one it can. Looking up the earlier one's
    # names reads both.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        opened = AlertAcknowledged(incident_id=incident_id, alert=some_alert, at=utc_now())
        escalated = StatusChanged(incident_id=incident_id, to_status=IncidentStatus.ESCALATED)

        Scenario() \
            .given(
                calling(lambda: _publish(conn, opened, escalated)),
                calling(lambda: _rewritten(conn, escalated,
                                           f"shape = {SHIPPED.current(escalated.kind) + 1}"))
            ) \
            .when(lambda: relay_once(events_since(connect_from_env),
                                     place_for(connect_from_env, CHAT_RELAY),
                                     _the_war_room(slack))) \
            .then(all_of(
                it_said(1),
                _slack_was_told_of(slack, [some_alert.alert_name]),
                _the_relay_has_got_to(conn, opened),
                one_record_was_logged(
                    caplog, "communication.relaying", logging.ERROR,
                    "relay waiting: an event was written by a newer release")
            ))


def _the_war_room(base_url: str) -> Destination:
    """The chat destination the relay's process builds, aimed at `base_url`."""
    chat = Slack(as_handed(SlackSettings)(slack_bot_token=DONT_CARE_TOKEN,
                                          slack_base_url=base_url,
                                          slack_signing_secret=DONT_CARE_SIGNING_SECRET),
                 client_of=WebClient,
                 clock=utc_now)

    return a_chat_destination(connect_from_env, channel=A_WAR_ROOM, chat=chat)


def _rewritten(conn: psycopg.Connection, event: IncidentEvent, assignment: str) -> None:
    """The event's row with one column set by hand, and committed - standing in
    for a row a newer release or a step gone wrong left behind, which the
    repository itself never writes."""
    conn.execute(f"UPDATE incident_event SET {assignment} WHERE id = %s", (event.id,))
    conn.commit()


def _slack_was_told_of(base_url: str, expected: list[str]) -> Assertion[Any]:
    """One message for each of `expected`, in that order, each saying it."""
    def assertion(_: Any) -> bool:
        told = [message["text"] for message in messages_posted_to(base_url)]

        if (len(told) != len(expected)
                or any(words.lower() not in text.lower()
                       for words, text in zip(expected, told, strict=True))):
            raise AssertionError(f"Expected messages saying {expected}, got {told}.")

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
