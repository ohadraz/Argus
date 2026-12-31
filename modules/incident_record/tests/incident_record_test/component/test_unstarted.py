"""The line an incident's account gets where no worker has taken it up."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from argus_testkit import Assertion, Scenario, calling
from core import the_second, utc_now
from core.models import Alert
from incident_events import IncidentEvent, NobodyHasStarted, Publisher, RecordedEvent
from incident_record import (
    events_into_connection,
    events_since,
    tell_of_the_unstarted,
)
from incident_record.repository import incidents, runs
from postgres import UnitOfWork, connect_from_env

SOME_ALERT = Alert(service="kuki-service", alert_name="HighErrorRate")
LONG_ENOUGH = timedelta(minutes=2)


@pytest.mark.component
def test_an_incident_nobody_has_started_on_is_told_of_once() -> None:
    # Asked at every pass of the relay, seconds apart, and by the relay started after it.
    Scenario() \
        .given(
            waiting := _an_incident_in_line_for(LONG_ENOUGH * 2),
            calling(_told_of_the_unstarted)
        ) \
        .when(_told_of_the_unstarted) \
        .then(
            _the_account_says_once_that_nobody_started(waiting)
        )


@pytest.mark.component
def test_an_incident_that_has_only_just_arrived_is_not_told_of() -> None:
    Scenario() \
        .given(
            _an_incident_in_line_for(timedelta(0))
        ) \
        .when(_told_of_the_unstarted) \
        .then(
            _nothing_was_told()
        )


@pytest.mark.component
def test_a_line_that_could_not_be_written_is_written_the_next_time() -> None:
    Scenario() \
        .given(
            waiting := _an_incident_in_line_for(LONG_ENOUGH * 2),
            calling(lambda: tell_of_the_unstarted(connect_from_env, longer_than=LONG_ENOUGH,
                                                  publisher_for=_a_publisher_that_fails))
        ) \
        .when(_told_of_the_unstarted) \
        .then(
            _the_account_says_once_that_nobody_started(waiting)
        )


def _told_of_the_unstarted() -> list[IncidentEvent]:
    """The call, and what every account holds after it."""
    tell_of_the_unstarted(connect_from_env, longer_than=LONG_ENOUGH,
                          publisher_for=events_into_connection)

    return [each.event for each in events_since(connect_from_env)(0, 100)
            if isinstance(each, RecordedEvent)]


def _a_publisher_that_fails(_work: UnitOfWork) -> Publisher:
    def fail(_event: IncidentEvent) -> None:
        raise ConnectionError("dont-care-failure")

    return fail


def _an_incident_in_line_for(waited: timedelta) -> tuple[str, datetime]:
    """An incident whose run was queued that long ago, and when that was."""
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, SOME_ALERT, at=utc_now())
        runs.enqueue(conn, incident_id)

        with conn.cursor() as cursor:
            cursor.execute("UPDATE incident_run SET created_at = now() - %s "
                           "WHERE incident_id = %s RETURNING created_at", (waited, incident_id))
            row = cursor.fetchone()

        assert row is not None
        conn.commit()

    return incident_id, row[0]


def _the_account_says_once_that_nobody_started(
        waiting: tuple[str, datetime]) -> Assertion[list[IncidentEvent]]:
    def assertion(account: list[IncidentEvent]) -> bool:
        told = [(each.incident_id, each.since) for each in account
                if isinstance(each, NobodyHasStarted)]
        incident_id, since = waiting

        # To the second, as every moment an event carries is.
        if told != [(incident_id, the_second(since))]:
            raise AssertionError(
                f"Expected one line saying nobody has started on [{incident_id}] since "
                f"[{since}], got {told}."
            )

        return True

    return assertion


def _nothing_was_told() -> Assertion[list[IncidentEvent]]:
    def assertion(account: list[IncidentEvent]) -> bool:
        if account:
            raise AssertionError(f"Expected no line, got {account}.")

        return True

    return assertion
