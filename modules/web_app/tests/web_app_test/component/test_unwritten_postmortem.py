"""What the postmortem page says while there is no postmortem on it.

Argus writes one as the last of its work on an incident, so while it is still
at work none is only none yet - and once it has stopped, none is all there will
be. Either said for the other misleads a reader of a page that does not redraw
itself.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Final

import pytest
from argus_testkit import Assertion, Scenario, all_of, calling
from core import utc_now
from core.models import Alert, IncidentStatus
from incident_record import Run
from incident_record.repository import incidents, runs
from postgres import connect_from_env

from web_app_test.framework.assertions import the_page_does_not_say, the_page_says
from web_app_test.framework.reading import page_at

DONT_CARE_ALERT = Alert(service="dont-care-service", alert_name="DontCareAlert")
DONT_CARE_WORKER: Final = "dont-care-worker"
DONT_CARE_REASON: Final = "dont-care-reason"
A_GENEROUS_LEASE: Final = timedelta(minutes=5)

NOT_YET: Final = "No postmortem has been written yet."
NONE: Final = "No postmortem has been written for this incident."


@pytest.mark.component
def test_a_postmortem_is_not_written_yet_while_its_incident_waits_for_a_worker() -> None:
    incident_id = _an_incident_waiting_for_a_worker()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(f"/incidents/{incident_id}/postmortem")
        ) \
        .then(
            _it_says_not_yet()
        )


@pytest.mark.component
def test_a_postmortem_is_not_written_yet_while_argus_works_on_past_the_ending() -> None:
    # The write-up comes after the ending, in the same run.
    incident_id = _an_incident_waiting_for_a_worker()

    Scenario() \
        .given(
            calling(_a_worker_takes_the_run),
            calling(lambda: _it_ends(incident_id, IncidentStatus.MITIGATED))
        ) \
        .when(
            lambda: page_at(f"/incidents/{incident_id}/postmortem")
        ) \
        .then(
            _it_says_not_yet()
        )


@pytest.mark.component
def test_an_incident_whose_run_failed_is_not_promised_a_postmortem() -> None:
    # It ended a moment ago, and nothing takes a failed run up again.
    incident_id = _an_incident_waiting_for_a_worker()

    Scenario() \
        .given(
            calling(lambda: _its_run_fails(_a_worker_takes_the_run())),
            calling(lambda: _it_ends(incident_id, IncidentStatus.ESCALATED))
        ) \
        .when(
            lambda: page_at(f"/incidents/{incident_id}/postmortem")
        ) \
        .then(
            _it_says_there_is_none()
        )


@pytest.mark.component
def test_a_withdrawn_incident_is_not_promised_a_postmortem() -> None:
    # Argus is still at work on it, putting back what it changed, and writes
    # nothing up when it is done.
    incident_id = _an_incident_waiting_for_a_worker()

    Scenario() \
        .given(
            calling(_a_worker_takes_the_run),
            calling(lambda: _it_ends(incident_id, IncidentStatus.WITHDRAWN))
        ) \
        .when(
            lambda: page_at(f"/incidents/{incident_id}/postmortem")
        ) \
        .then(
            _it_says_there_is_none()
        )


def _an_incident_waiting_for_a_worker() -> str:
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        runs.enqueue(conn, incident_id)

        return incident_id


def _a_worker_takes_the_run() -> Run:
    with connect_from_env() as conn:
        taken = runs.claim(conn, DONT_CARE_WORKER, A_GENEROUS_LEASE)

    if taken is None:
        raise AssertionError("Expected a run waiting to be taken, there was none.")

    return taken


def _its_run_fails(taken: Run) -> None:
    with connect_from_env() as conn:
        runs.fail(conn, taken, DONT_CARE_REASON)


def _it_ends(incident_id: str, status: IncidentStatus) -> None:
    with connect_from_env() as conn:
        incidents.transition(conn, incident_id, status, at=utc_now())


def _it_says_not_yet() -> Assertion[str]:
    return all_of(the_page_says(NOT_YET), the_page_does_not_say(NONE))


def _it_says_there_is_none() -> Assertion[str]:
    return all_of(the_page_says(NONE), the_page_does_not_say(NOT_YET))
