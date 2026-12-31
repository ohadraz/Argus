"""A walk waiting on a person, asked of the record itself.

An expiry is kept on the incident's record and told among its events in one
commit, and a wait on an incident whose alert cannot be read is still
answered - claims about rows, so put to a real database. The clock is the one `test_waiting`'s
cases run on, moving only when the wait sleeps on it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    one_record_was_logged,
)
from conversation_contract import Meaning
from core import RunLost, utc_now
from core.models import Alert, IncidentStatus, Reference
from incident_events import IncidentEvent, OfferExpired, Publisher
from incident_record.publishing import events_into_connection
from incident_record.repository import conversation, events, incidents
from incident_record.waiting import HOW_LONG_A_PERSON_IS_WAITED_FOR, waiting_for_people_via
from postgres import StoreUnavailable, UnitOfWork, connect_from_env
from postgres.driver import driver_of

from incident_record_test.framework.assertions import the_walk_is_told_to_ask_again
from incident_record_test.framework.builders import (
    a_message_written,
    an_incident_whose_alert_cannot_be_read,
)
from incident_record_test.framework.clock import AClock
from incident_record_test.framework.transactions import failing_on_its_connection

SOME_MOMENT = datetime(2026, 10, 10, 9, 0, tzinfo=UTC)
SOME_MESSAGE = Reference(source="some-chat", kind="chat-message", value="C1/1.000001")


@pytest.mark.component
def test_an_expiry_is_kept_on_the_incident_and_told_among_its_events() -> None:
    # The real record and the real publisher: what the walk waited on is read
    # from the incident's record of what people wrote, the expiry is kept
    # there, and it is told among the incident's events, where the page, the
    # relay and the postmortem read it. The wait is over as it is asked: what it
    # does while it lasts is `test_waiting`'s, and here each look at the record is
    # one more question to the database.
    a_clock = AClock(SOME_MOMENT + HOW_LONG_A_PERSON_IS_WAITED_FOR)

    incident_id = _an_incident_with_an_offer_about(SOME_MESSAGE)

    Scenario() \
        .given(incident_id) \
        .when(lambda: waiting_for_people_via(connect_from_env,
                                             events_into_connection,
                                             now=a_clock.now,
                                             sleep=a_clock.sleep)(incident_id)) \
        .then(all_of(_the_record_keeps_the_offer(SOME_MESSAGE, expired=True),
                     _the_incident_tells_of_the_expiries(incident_id, [SOME_MESSAGE])))


@pytest.mark.component
def test_an_expiry_that_did_not_commit_is_not_told_and_the_next_wait_does_both() -> None:
    # The line is what takes the button off the chat message, and the next
    # wait writes it only for an offer still standing. Kept in a commit of its
    # own, an expiry whose worker died before the line would leave the button
    # for good. The run is lost as the line is written, which is as late as a
    # commit can be prevented.
    a_clock = AClock(SOME_MOMENT + HOW_LONG_A_PERSON_IS_WAITED_FOR)
    incident_id = _an_incident_with_an_offer_about(SOME_MESSAGE)

    Scenario() \
        .given(incident_id) \
        .when(attempting(lambda: waiting_for_people_via(connect_from_env,
                                                        _losing_the_run_once_it_is_told,
                                                        now=a_clock.now,
                                                        sleep=a_clock.sleep)(incident_id),
                         even=RunLost)) \
        .then(all_of(_the_record_keeps_the_offer(SOME_MESSAGE, expired=False),
                     _the_incident_tells_of_the_expiries(incident_id, []))) \
        .and_after_that() \
        .given(incident_id) \
        .when(lambda: waiting_for_people_via(connect_from_env,
                                             events_into_connection,
                                             now=a_clock.now,
                                             sleep=a_clock.sleep)(incident_id)) \
        .then(all_of(_the_record_keeps_the_offer(SOME_MESSAGE, expired=True),
                     _the_incident_tells_of_the_expiries(incident_id, [SOME_MESSAGE])))


@pytest.mark.component
def test_an_expiry_is_kept_before_it_is_told() -> None:
    # What decides on an offer - this wait, the press - reads the record, so
    # the line is written where the record already says the offer expired.
    a_clock = AClock(SOME_MOMENT + HOW_LONG_A_PERSON_IS_WAITED_FOR)
    incident_id = _an_incident_with_an_offer_about(SOME_MESSAGE)
    kept_when_told: list[bool | None] = []

    Scenario() \
        .given(incident_id) \
        .when(lambda: waiting_for_people_via(connect_from_env,
                                             _noting_what_is_kept(kept_when_told),
                                             now=a_clock.now,
                                             sleep=a_clock.sleep)(incident_id)) \
        .then(_the_offer_was_already_kept_expired(kept_when_told))


@pytest.mark.component
def test_an_expiry_whose_line_cannot_be_written_does_not_stand_either() -> None:
    # Kept without its line, it would leave the button on the chat message for good:
    # the next wait tells only of an offer still standing. The walk carries on without
    # the person either way.
    a_clock = AClock(SOME_MOMENT + HOW_LONG_A_PERSON_IS_WAITED_FOR)
    incident_id = _an_incident_with_an_offer_about(SOME_MESSAGE)

    Scenario() \
        .given(incident_id) \
        .when(lambda: waiting_for_people_via(connect_from_env,
                                             failing_on_its_connection,
                                             now=a_clock.now,
                                             sleep=a_clock.sleep)(incident_id)) \
        .then(all_of(_the_record_keeps_the_offer(SOME_MESSAGE, expired=False),
                     _the_incident_tells_of_the_expiries(incident_id, []),
                     the_walk_is_told_to_ask_again(expected=True)))


@pytest.mark.component
def test_an_expiry_whose_line_cannot_be_written_is_a_warning_naming_the_message(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Nobody has anything to put right: the next wait tries it again.
    a_clock = AClock(SOME_MOMENT + HOW_LONG_A_PERSON_IS_WAITED_FOR)
    incident_id = _an_incident_with_an_offer_about(SOME_MESSAGE)

    Scenario() \
        .given(incident_id) \
        .when(lambda: waiting_for_people_via(connect_from_env,
                                             failing_on_its_connection,
                                             now=a_clock.now,
                                             sleep=a_clock.sleep)(incident_id)) \
        .then(one_record_was_logged(caplog, "incident_record.waiting", logging.WARNING,
                                    "an offer's expiry could not be written, so the offer stands",
                                    values={"chat_message": SOME_MESSAGE.value},
                                    failure=Exception))


@pytest.mark.component
def test_a_database_that_went_away_as_an_offer_expires_is_raised() -> None:
    # The run is tried again once the database is back, and the offer expires then.
    # Logged and gone past, the walk would carry on without the database it needs.
    a_clock = AClock(SOME_MOMENT + HOW_LONG_A_PERSON_IS_WAITED_FOR)
    incident_id = _an_incident_with_an_offer_about(SOME_MESSAGE)

    Scenario() \
        .given(incident_id) \
        .when(attempting(lambda: waiting_for_people_via(connect_from_env,
                                                        _losing_the_database_as_it_is_told,
                                                        now=a_clock.now,
                                                        sleep=a_clock.sleep)(incident_id))) \
        .then(all_of(an_error_was_raised(StoreUnavailable),
                     _the_record_keeps_the_offer(SOME_MESSAGE, expired=False)))


@pytest.mark.component
def test_a_wait_on_an_incident_whose_alert_cannot_be_read_is_still_answered() -> None:
    # What the wait asks of the incident is where it stands, which is known
    # without its alert.
    a_clock = AClock(SOME_MOMENT)
    dont_care_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = an_incident_whose_alert_cannot_be_read(conn, dont_care_alert)

    Scenario() \
        .given(incident_id) \
        .when(lambda: waiting_for_people_via(connect_from_env,
                                             events_into_connection,
                                             now=a_clock.now,
                                             sleep=a_clock.sleep)(incident_id)) \
        .then(the_walk_is_told_to_ask_again(expected=False))


def _an_incident_with_an_offer_about(message: Reference) -> str:
    """An incident whose resolution a person was offered at `SOME_MOMENT`, on
    this message of theirs, and has not answered."""
    dont_care_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        conversation.write(conn, a_message_written(incident_id, message, at=SOME_MOMENT))
        conversation.understood(conn, message, Meaning.RESOLVE)
        conversation.offered(conn, message, IncidentStatus.RESOLVED)

    return incident_id


def _losing_the_run_once_it_is_told(work: UnitOfWork) -> Publisher:
    """A publisher that writes its line, and learns that a newer claim holds the
    run before anything is committed."""
    def publisher(event: IncidentEvent) -> None:
        events_into_connection(work)(event)
        raise RunLost("a newer claim holds this run")

    return publisher


def _losing_the_database_as_it_is_told(_work: UnitOfWork) -> Publisher:
    """A publisher whose line the database is no longer there to take."""
    def publisher(_event: IncidentEvent) -> None:
        raise StoreUnavailable("the database went away", sqlstate=None)

    return publisher


def _noting_what_is_kept(kept: list[bool | None]) -> Callable[[UnitOfWork], Publisher]:
    """A publisher that, as each expiry is told, notes whether the record it is
    told on already keeps that offer expired."""
    def publisher_for(work: UnitOfWork) -> Publisher:
        def publisher(event: IncidentEvent) -> None:
            if isinstance(event, OfferExpired):
                written = conversation.get(driver_of(work), event.message)
                offer = written.offer if written is not None else None
                kept.append(offer.expired if offer is not None else None)

        return publisher

    return publisher_for


def _the_offer_was_already_kept_expired(kept: list[bool | None]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if kept != [True]:
            raise AssertionError(
                f"Expected one expiry told, with its offer already kept as expired, got "
                f"{kept}"
            )

        return True

    return assertion


def _the_record_keeps_the_offer(message: Reference, *, expired: bool) -> Assertion[object]:
    def assertion(_: object) -> bool:
        with connect_from_env() as conn:
            kept = conversation.get(conn, message)

        offer = kept.offer if kept is not None else None

        if offer is None or offer.expired is not expired:
            raise AssertionError(
                f"Expected the record to keep the offer about [{message}] with its expiry "
                f"[{expired}], it keeps [{offer}]."
            )

        return True

    return assertion


def _the_incident_tells_of_the_expiries(incident_id: str,
                                        messages: list[Reference]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        with connect_from_env() as conn:
            recorded = events.get_by_incident(conn, incident_id)

        expiries = [event.message for event in recorded if isinstance(event, OfferExpired)]

        if expiries != messages:
            raise AssertionError(
                f"Expected the incident to tell of the offers about {messages} expired, "
                f"it tells of {expiries}"
            )

        return True

    return assertion
