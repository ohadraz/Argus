"""What the pages say of an incident that has ended while Argus still works on it.

Putting a change back, the code fix and the write-up all come after the ending,
in the same run. With nothing said of it, an incident reads as over and its
proposal and postmortem as never coming, for minutes before they do.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Final

import pytest
from argus_testkit import Assertion, Scenario, all_of, calling
from core import utc_now
from core.models import IncidentStatus
from incident_record import Run
from incident_record.repository import incidents, runs
from postgres import connect_from_env

from web_pages_test.framework.assertions import (
    the_page_does_not_say,
    the_page_keeps_asking,
    the_page_says,
)
from web_pages_test.framework.incidents import (
    a_worker_takes_the_run,
    an_incident_waiting_for_a_worker,
)
from web_pages_test.framework.reading import attribute, page_at

FINISHING_UP: Final = "finishing up"
# Longer than a page asks after an incident that Argus is done with.
LONG_AGO: Final = timedelta(days=1)

# Each place that says it: the pages as they are opened, and what each one's
# poll swaps in.
WHERE_IT_IS_SAID = pytest.mark.parametrize("address", [
    "/", "/now", "/incidents/{}", "/incidents/{}/walk"
], ids=["front-page", "front-page-poll", "incident-page", "incident-page-poll"])


@pytest.mark.component
@WHERE_IT_IS_SAID
def test_an_ended_incident_is_finishing_up_while_argus_is_at_work_on_it(address: str) -> None:
    incident_id = an_incident_waiting_for_a_worker()

    Scenario() \
        .given(
            calling(a_worker_takes_the_run),
            calling(lambda: _it_ended(incident_id))
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(
            the_page_says(FINISHING_UP)
        )


@pytest.mark.component
@WHERE_IT_IS_SAID
def test_an_ended_incident_is_finishing_up_while_its_run_waits(address: str) -> None:
    # As it does where the model could not be reached, and is asked again later.
    incident_id = an_incident_waiting_for_a_worker()

    Scenario() \
        .given(
            calling(lambda: _it_ended(incident_id))
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(
            the_page_says(FINISHING_UP)
        )


@pytest.mark.component
@WHERE_IT_IS_SAID
def test_an_incident_argus_is_done_with_is_not_finishing_up(address: str) -> None:
    # At a new version: a page keeps what it shows at a reply under the old one.
    incident_id = an_incident_waiting_for_a_worker()
    the_run = a_worker_takes_the_run()
    _it_ended(incident_id)
    while_it_was_finishing_up = page_at(address.format(incident_id))

    Scenario() \
        .given(
            calling(lambda: _argus_is_done_with(the_run))
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(all_of(
            the_page_does_not_say(FINISHING_UP),
            _it_is_at_another_version_than(while_it_was_finishing_up)
        ))


@pytest.mark.component
@WHERE_IT_IS_SAID
def test_a_running_incident_is_not_finishing_up(address: str) -> None:
    incident_id = an_incident_waiting_for_a_worker()

    Scenario() \
        .given(
            calling(a_worker_takes_the_run)
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(
            the_page_does_not_say(FINISHING_UP)
        )


@pytest.mark.component
def test_an_incidents_page_keeps_asking_for_as_long_as_argus_is_at_work_on_it() -> None:
    incident_id = an_incident_waiting_for_a_worker(opened_at=utc_now() - LONG_AGO)

    Scenario() \
        .given(
            calling(a_worker_takes_the_run),
            calling(lambda: _it_ended(incident_id, ago=LONG_AGO))
        ) \
        .when(
            lambda: page_at(f"/incidents/{incident_id}/walk")
        ) \
        .then(
            the_page_keeps_asking()
        )


def _it_ended(incident_id: str, *, ago: timedelta = timedelta(0)) -> None:
    with connect_from_env() as conn:
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATED, at=utc_now() - ago)


def _argus_is_done_with(the_run: Run) -> None:
    with connect_from_env() as conn:
        runs.finish(conn, the_run)


def _it_is_at_another_version_than(earlier: str) -> Assertion[str]:
    def assertion(page: str) -> bool:
        was_at, now_at = attribute("version", earlier), attribute("version", page)

        if now_at == was_at:
            raise AssertionError(f"Expected the page at a new version, it is still at {now_at}.")

        return True

    return assertion
