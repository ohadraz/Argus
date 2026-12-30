"""Which incidents a page shows: every one, for the history, the one somebody
opening Argus is looking for, and the others beside it that are open or being
finished.

The rows decide both - which incidents there are, and which counts as current -
so the role answers them, on the connection the page reads on.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, an_error_was_raised, attempting, the_answer_was
from core import utc_now
from core.models import Alert, IncidentStatus
from incident_record import CurrentIncidentUnreadable, Incident, incidents_on_show_on
from incident_record.repository import incidents, runs
from postgres import connect_from_env

from incident_record_test.framework.builders import (
    an_incident_created_for,
    an_incident_whose_alert_cannot_be_read,
)

DONT_CARE_ALERT = Alert(service="kuki-service", alert_name="HighErrorRate")


@pytest.mark.integration
def test_there_is_no_current_incident_before_there_has_been_one() -> None:
    with connect_from_env() as conn:
        Scenario() \
            .when(lambda: incidents_on_show_on(conn).current()) \
            .then(the_answer_was(None))


@pytest.mark.integration
def test_the_history_shows_every_incident() -> None:
    with connect_from_env() as conn:
        some_incidents = {an_incident_created_for(conn, DONT_CARE_ALERT),
                          an_incident_created_for(conn, DONT_CARE_ALERT)}

        Scenario() \
            .when(
                lambda: incidents_on_show_on(conn).recent(len(some_incidents), None).incidents
            ) \
            .then(_the_incidents_are(some_incidents))


@pytest.mark.integration
def test_the_history_goes_on_from_the_incident_it_is_asked_to() -> None:
    with connect_from_env() as conn:
        older = an_incident_created_for(conn, DONT_CARE_ALERT)
        newer = an_incident_created_for(conn, DONT_CARE_ALERT)

        Scenario() \
            .when(lambda: incidents_on_show_on(conn).recent(1, before=newer).incidents) \
            .then(_the_incidents_are({older}))


@pytest.mark.integration
def test_the_current_incident_is_the_newest_still_running() -> None:
    # Both are still running, so the newer is the one somebody opening Argus is
    # looking for.
    with connect_from_env() as conn:
        an_incident_created_for(conn, DONT_CARE_ALERT)
        the_newest = an_incident_created_for(conn, DONT_CARE_ALERT)

        Scenario() \
            .when(lambda: incidents_on_show_on(conn).current()) \
            .then(_the_current_incident_is(the_newest))


@pytest.mark.integration
def test_the_others_still_running_are_shown_beside_the_current_one() -> None:
    with connect_from_env() as conn:
        some_others = {an_incident_created_for(conn, DONT_CARE_ALERT),
                       an_incident_created_for(conn, DONT_CARE_ALERT)}
        the_newest = an_incident_created_for(conn, DONT_CARE_ALERT)

        Scenario() \
            .when(lambda: incidents_on_show_on(conn).open_besides(the_newest)) \
            .then(_the_incidents_are(some_others))


@pytest.mark.integration
def test_one_that_is_over_and_still_being_finished_is_shown_beside_the_current_one() -> None:
    with connect_from_env() as conn:
        being_finished = an_incident_created_for(conn, DONT_CARE_ALERT)
        runs.enqueue(conn, being_finished)
        incidents.transition(conn, being_finished, IncidentStatus.MITIGATED, at=utc_now())
        still_open = an_incident_created_for(conn, DONT_CARE_ALERT)

        Scenario() \
            .when(lambda: incidents_on_show_on(conn).being_finished_besides(still_open)) \
            .then(_the_incidents_are({being_finished}))


@pytest.mark.integration
def test_an_older_incident_is_not_current_where_the_newest_cannot_be_read() -> None:
    # Answering with the older one would say that nothing newer is wrong.
    with connect_from_env() as conn:
        an_incident_created_for(conn, DONT_CARE_ALERT)
        an_incident_whose_alert_cannot_be_read(conn, DONT_CARE_ALERT)

        Scenario() \
            .when(attempting(lambda: incidents_on_show_on(conn).current())) \
            .then(an_error_was_raised(CurrentIncidentUnreadable))


def _the_incidents_are(expected: set[str]) -> Assertion[list[Incident]]:
    def assertion(shown: list[Incident]) -> bool:
        ids = {incident.id for incident in shown}

        if ids != expected:
            raise AssertionError(f"Expected the incidents shown to be {expected}, got {ids}.")

        return True

    return assertion


def _the_current_incident_is(expected: str) -> Assertion[Incident | None]:
    def assertion(current: Incident | None) -> bool:
        shown = current.id if current is not None else None

        if shown != expected:
            raise AssertionError(
                f"Expected the current incident to be {expected}, and it was {shown}."
            )

        return True

    return assertion
