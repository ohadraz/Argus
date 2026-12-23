"""What a page is given to say how long ago an incident's last step was.

A stopped worker keeps its run for minutes, and an unreachable model is tried
again only after minutes more. All that while the incident stands as running,
so both pages that call it that carry the moment to count from. Which moment it
is belongs to the story, and `views/test_storytelling.py` holds it; the counting
is the browser's.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Final

import pytest
from argus_testkit import Assertion, Scenario
from core import utc_now
from core.models import Alert, IncidentStatus
from incident_events import OnsetDetected
from incident_record.repository import events, incidents
from postgres import connect_from_env

from web_app_test.framework.reading import attribute_inside, page_at

DONT_CARE_ALERT = Alert(service="dont-care-service", alert_name="DontCareAlert")
DONT_CARE_ONSET: Final = "2026-08-30T10:14Z"

# Each place that says an incident is running, and the part of it that does:
# the pages as they are opened, and what each one's poll swaps in.
THE_HEADER_LINE: Final = ".//*[@class='alert']"
THE_STATUS_LINE: Final = ".//*[@class='incident-status']"

WHERE_IT_IS_SAID = pytest.mark.parametrize(("address", "line"), [
    ("/", THE_HEADER_LINE),
    ("/now", THE_HEADER_LINE),
    ("/incidents/{}", THE_STATUS_LINE),
    ("/incidents/{}/walk", THE_STATUS_LINE)
], ids=["front-page", "front-page-poll", "incident-page", "incident-page-poll"])

# The `data-` attribute the moment is carried in.
THE_MOMENT: Final = "since"

SOME_TIME_AGO: Final = timedelta(minutes=4)


@pytest.mark.component
@WHERE_IT_IS_SAID
def test_a_running_incident_carries_when_its_last_step_was(address: str, line: str) -> None:
    the_last_step = utc_now() - SOME_TIME_AGO
    incident_id = _an_incident_last_stepping_at(the_last_step)

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(
            _it_counts_from([the_last_step], inside=line)
        )


@pytest.mark.component
@WHERE_IT_IS_SAID
def test_an_incident_that_has_ended_counts_from_nothing(address: str, line: str) -> None:
    # Nothing more is expected of it, so how long ago the last step was is no
    # sign of anything having stopped.
    incident_id = _an_incident_last_stepping_at(utc_now() - SOME_TIME_AGO)
    _ended(incident_id)

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(
            _it_counts_from([], inside=line)
        )


@pytest.mark.component
@WHERE_IT_IS_SAID
def test_an_incident_with_no_step_recorded_counts_from_nothing(address: str,
                                                               line: str) -> None:
    incident_id = _an_incident_opened_at(utc_now())

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(
            _it_counts_from([], inside=line)
        )


def _an_incident_opened_at(moment: datetime) -> str:
    with connect_from_env() as conn:
        return incidents.create(conn, DONT_CARE_ALERT, at=moment)


def _an_incident_last_stepping_at(moment: datetime) -> str:
    incident_id = _an_incident_opened_at(moment)

    with connect_from_env() as conn:
        events.record(conn, OnsetDetected(incident_id=incident_id, at=moment,
                                          onset=DONT_CARE_ONSET))

    return incident_id


def _ended(incident_id: str) -> None:
    with connect_from_env() as conn:
        incidents.transition(conn, incident_id, IncidentStatus.RESOLVED, at=utc_now())


def _it_counts_from(expected: list[datetime], *, inside: str) -> Assertion[str]:
    def assertion(page: str) -> bool:
        carried = [datetime.fromisoformat(moment)
                   for moment in attribute_inside(inside, THE_MOMENT, page)]

        if carried != expected:
            raise AssertionError(
                f"Expected [{inside}] to count from {[str(moment) for moment in expected]}, "
                f"got {[str(moment) for moment in carried]}."
            )

        return True

    return assertion
