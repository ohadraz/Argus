"""How long an open incident page goes on asking after the incident has ended.

The status ends before Argus does: putting a change back, Code-Fix and the
write-up all come after it. So a page left open asks on for a while, more
slowly, and only then stops. How long that while is belongs to the view, and
`views/test_incidents.py` holds it; these hold what the page does with it.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Final

import html5lib
import pytest
from argus_testkit import Assertion, Scenario
from core import utc_now
from core.models import Alert, IncidentStatus
from incident_record.repository import incidents
from postgres import connect_from_env

from web_app_test.framework.reading import page_at

DONT_CARE_ALERT = Alert(service="dont-care-service", alert_name="DontCareAlert")

# The two replies that say whether to ask again: the page as it is opened, and
# what its poll swaps in.
THE_PAGE: Final = "/incidents/{}"
WHAT_IT_POLLS: Final = "/incidents/{}/walk"

# How often each asks, as htmx reads it.
WHILE_IT_RUNS: Final = "every 2s"
ONCE_IT_HAS_ENDED: Final = "every 10s"

# The fragment that asks.
THE_WALK: Final = ".//section[@id='walk']"

A_MOMENT: Final = timedelta(seconds=5)
LONG: Final = timedelta(hours=1)


@pytest.mark.component
@pytest.mark.parametrize("address", [THE_PAGE, WHAT_IT_POLLS], ids=["page", "poll"])
def test_an_incident_still_running_asks_every_two_seconds(address: str) -> None:
    incident_id = _a_running_incident(opened_at=utc_now())

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(
            _it_asks_again(WHILE_IT_RUNS)
        )


@pytest.mark.component
@pytest.mark.parametrize("address", [THE_PAGE, WHAT_IT_POLLS], ids=["page", "poll"])
@pytest.mark.parametrize("ending", [status for status in IncidentStatus if status.is_terminal()],
                         ids=lambda status: status.value)
def test_an_incident_that_has_just_ended_goes_on_asking_more_slowly(address: str,
                                                                    ending: IncidentStatus) -> None:
    # Whichever way it ended: a mitigated one is still to have its fix proposed
    # and its write-up, and a withdrawn one its changes put back.
    incident_id = _an_incident_that_ended(ending, ago=A_MOMENT)

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(
            _it_asks_again(ONCE_IT_HAS_ENDED)
        )


@pytest.mark.component
def test_the_poll_of_an_incident_that_ended_long_ago_is_told_to_stop() -> None:
    # The reply is what stops an open page: swapped in without an instruction
    # to ask again, it leaves nothing that would.
    incident_id = _an_incident_that_ended(IncidentStatus.MITIGATED, ago=LONG)

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(WHAT_IT_POLLS.format(incident_id))
        ) \
        .then(
            _it_never_asks_again()
        )


def _a_running_incident(opened_at: datetime) -> str:
    with connect_from_env() as conn:
        return incidents.create(conn, DONT_CARE_ALERT, at=opened_at)


def _an_incident_that_ended(ending: IncidentStatus, ago: timedelta) -> str:
    ended_at = utc_now() - ago
    incident_id = _a_running_incident(opened_at=ended_at - timedelta(minutes=1))

    with connect_from_env() as conn:
        incidents.transition(conn, incident_id, ending, at=ended_at)

    return incident_id


def _it_asks_again(how_often: str) -> Assertion[str]:
    def assertion(page: str) -> bool:
        asks = _when_the_walk_asks(page)

        if asks != how_often:
            raise AssertionError(f"Expected the walk to ask again [{how_often}], got [{asks}].")

        return True

    return assertion


def _it_never_asks_again() -> Assertion[str]:
    def assertion(page: str) -> bool:
        asks = _when_the_walk_asks(page)

        if asks is not None:
            raise AssertionError(f"Expected the walk to ask no more, it asks [{asks}].")

        return True

    return assertion


def _when_the_walk_asks(page: str) -> str | None:
    """What the walk is told of asking again, insisting there is one walk: a
    page with none would otherwise read as one that has stopped."""
    walks = html5lib.parse(page, namespaceHTMLElements=False).findall(THE_WALK)

    if len(walks) != 1:
        raise AssertionError(f"Expected the page to have one walk, got {len(walks)}.")

    asks: str | None = walks[0].get("hx-trigger")
    return asks
