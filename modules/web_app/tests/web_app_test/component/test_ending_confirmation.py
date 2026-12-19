"""What the withdraw and resolved buttons ask before they end an incident.

The front page moves to a newer incident by itself, with the buttons in the same
place - so a press can land on an incident nobody meant, and the question is
the last thing that can say so.
"""

from __future__ import annotations

from typing import Final

import html5lib
import pytest
from argus_testkit import Assertion, Scenario, all_of
from core import utc_now
from core.models import Alert
from incident_record.repository import incidents
from postgres import connect_from_env

from web_app_test.framework.reading import page_at

SOME_ALERT_NAME: Final = "SomeAlert"
SOME_SERVICE: Final = "some-service"

# The attribute htmx reads the question from.
THE_QUESTION: Final = "hx-confirm"

# Each page that offers the buttons, and what each page's poll swaps in.
WHERE_IT_IS_ASKED = pytest.mark.parametrize("address", [
    "/", "/now", "/incidents/{}", "/incidents/{}/walk"
], ids=["front-page", "front-page-poll", "incident-page", "incident-page-poll"])


@pytest.mark.component
@WHERE_IT_IS_ASKED
def test_withdrawing_names_the_incident_it_would_stop(address: str) -> None:
    incident_id = _a_running_incident(Alert(service=SOME_SERVICE, alert_name=SOME_ALERT_NAME))
    the_id_as_the_page_shows_it = f"#{incident_id[:8]}"

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(all_of(
            _withdrawing_asks_about(SOME_ALERT_NAME, incident_id),
            _withdrawing_asks_about(SOME_SERVICE, incident_id),
            _withdrawing_asks_about(the_id_as_the_page_shows_it, incident_id)
        ))


@pytest.mark.component
@WHERE_IT_IS_ASKED
def test_resolving_names_the_incident_it_would_report_over(address: str) -> None:
    incident_id = _a_running_incident(Alert(service=SOME_SERVICE, alert_name=SOME_ALERT_NAME))
    the_id_as_the_page_shows_it = f"#{incident_id[:8]}"

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(all_of(
            _resolving_asks_about(SOME_ALERT_NAME, incident_id),
            _resolving_asks_about(SOME_SERVICE, incident_id),
            _resolving_asks_about(the_id_as_the_page_shows_it, incident_id)
        ))


def _a_running_incident(alert: Alert) -> str:
    with connect_from_env() as conn:
        return incidents.create(conn, alert, at=utc_now())


def _withdrawing_asks_about(named: str, incident_id: str) -> Assertion[str]:
    """The one withdraw button for this incident, and what it asks first."""
    return _asks_about(named, f".//button[@data-withdraw='{incident_id}']")


def _resolving_asks_about(named: str, incident_id: str) -> Assertion[str]:
    """The one resolve form for this incident, and what it asks first."""
    return _asks_about(named, f".//form[@data-resolve='{incident_id}']")


def _asks_about(named: str, control: str) -> Assertion[str]:
    def assertion(page: str) -> bool:
        document = html5lib.parse(page, namespaceHTMLElements=False)
        asked = [found.get(THE_QUESTION) for found in document.iterfind(control)]

        if len(asked) != 1 or named not in (asked[0] or ""):
            raise AssertionError(
                f"Expected one [{control}] on the page, asking about [{named}], "
                f"got {asked}."
            )

        return True

    return assertion
