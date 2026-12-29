"""A walk waiting on a person, asked of the record itself.

An expiry is kept on the incident's record and told among its events, and a
wait on an incident whose alert cannot be read is still answered - claims
about rows, so put to a real database. The clock is the one `test_waiting`'s
cases run on, moving only when the wait sleeps on it.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from argus_testkit import Assertion, Scenario, all_of
from conversation_contract import Meaning
from core import utc_now
from core.models import Alert, IncidentStatus, Reference
from incident_events import OfferExpired
from incident_record.publishing import events_into
from incident_record.repository import conversation, events, incidents
from incident_record.waiting import HOW_LONG_A_PERSON_IS_WAITED_FOR, waiting_for_people_via
from postgres import connect_from_env

from incident_record_test.framework.assertions import the_walk_is_told_to_ask_again
from incident_record_test.framework.builders import (
    a_message_written,
    an_incident_whose_alert_cannot_be_read,
)
from incident_record_test.framework.clock import AClock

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

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, Alert(service="io-shop",
                                                   alert_name="HighErrorRate"),
                                       at=utc_now())
        conn.commit()
        conversation.write(conn, a_message_written(incident_id, SOME_MESSAGE, at=SOME_MOMENT))
        conn.commit()
        conversation.understood(conn, SOME_MESSAGE, Meaning.RESOLVE)
        conversation.offered(conn, SOME_MESSAGE, IncidentStatus.RESOLVED)

    Scenario() \
        .given(incident_id) \
        .when(lambda: waiting_for_people_via(connect_from_env,
                                             events_into(connect_from_env),
                                             now=a_clock.now,
                                             sleep=a_clock.sleep)(incident_id)) \
        .then(all_of(_the_record_keeps_the_offer_expired(SOME_MESSAGE),
                     _the_incident_tells_of_the_expiry_of(incident_id, SOME_MESSAGE)))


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
                                             events_into(connect_from_env),
                                             now=a_clock.now,
                                             sleep=a_clock.sleep)(incident_id)) \
        .then(the_walk_is_told_to_ask_again(expected=False))


def _the_record_keeps_the_offer_expired(message: Reference) -> Assertion[object]:
    def assertion(_: object) -> bool:
        with connect_from_env() as conn:
            kept = conversation.get(conn, message)

        offer = kept.offer if kept is not None else None

        if offer is None or not offer.expired:
            raise AssertionError(
                f"Expected the record to keep the offer about [{message}] expired, it "
                f"keeps {offer}."
            )

        return True

    return assertion


def _the_incident_tells_of_the_expiry_of(incident_id: str,
                                         message: Reference) -> Assertion[object]:
    def assertion(_: object) -> bool:
        with connect_from_env() as conn:
            recorded = events.get_by_incident(conn, incident_id)

        expiries = [event.message for event in recorded if isinstance(event, OfferExpired)]

        if expiries != [message]:
            raise AssertionError(
                f"Expected the incident to tell of the offer about [{message}] expired, "
                f"it tells of {expiries}."
            )

        return True

    return assertion
