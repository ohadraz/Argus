"""The walk's writes through the role, as the walk makes them: on the connection
it holds, with no commit of the role's own.

A transition moves the incident and says it did, and a write the walk rolls
back leaves nothing behind.
"""

from __future__ import annotations

import psycopg
import pytest
from argus_testkit import Assertion, Scenario, all_of, calling, the_answer_was
from core import utc_now
from core.models import Alert, IncidentStatus
from incident_record import incident_reads_on, the_walks_writes_on
from postgres import connect_from_env

from incident_record_test.framework.builders import an_incident_created_for

DONT_CARE_ALERT = Alert(service="kuki-service", alert_name="HighErrorRate")


@pytest.mark.component
def test_a_transition_moves_the_incident_and_says_it_did() -> None:
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)

        Scenario() \
            .when(lambda: the_walks_writes_on(conn).transition(
                incident_id, IncidentStatus.INVESTIGATING, at=utc_now())) \
            .then(all_of(
                the_answer_was(expected=True),
                _the_incident_is(conn, incident_id, IncidentStatus.INVESTIGATING)
            ))


@pytest.mark.component
def test_a_write_the_walk_rolls_back_leaves_nothing_behind() -> None:
    # The role never commits: the walk's unit of work does, with the line
    # published beside the write - so the walk rolling back takes both.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        conn.commit()

        Scenario() \
            .given(
                # Read before the write, so a role that committed the move
                # would leave the incident somewhere this does not say.
                opened_with := _the_status_opened_with(incident_id),
                calling(lambda: the_walks_writes_on(conn).transition(
                    incident_id, IncidentStatus.INVESTIGATING, at=utc_now())),
                calling(conn.rollback)
            ) \
            .when(lambda: incident_reads_on(conn).incident(incident_id)) \
            .then(_the_status_read_is(opened_with))


def _the_status_opened_with(incident_id: str) -> IncidentStatus:
    """The status an incident is opened in, read on a connection of its own."""
    with connect_from_env() as conn:
        incident = incident_reads_on(conn).incident(incident_id)
        assert incident is not None, f"Expected incident {incident_id} to exist."

        return incident.status


def _the_incident_is(conn: psycopg.Connection, incident_id: str,
                     expected: IncidentStatus) -> Assertion[object]:
    def assertion(_answer: object) -> bool:
        incident = incident_reads_on(conn).incident(incident_id)
        status = incident.status if incident is not None else None

        if status != expected:
            raise AssertionError(f"Expected the incident to be {expected}, and it is {status}.")

        return True

    return assertion


def _the_status_read_is(expected: IncidentStatus) -> Assertion[object]:
    def assertion(incident: object) -> bool:
        status = getattr(incident, "status", None)

        if status != expected:
            raise AssertionError(
                f"Expected the incident still to be {expected} once the walk rolled "
                f"back, and it is {status}."
            )

        return True

    return assertion
