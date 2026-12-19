"""The header line that stays on screen, and the two controls that live in it.

An incident's tables scroll for pages, and the header line is the part that
does not scroll away - so a button to stop Argus is of use only inside it.
Where an element ends up is the browser's decision and not the template's, so
these ask the page as a browser builds it.
"""

from __future__ import annotations

from typing import Final

import pytest
from argus_testkit import Assertion, Scenario, all_of
from core import utc_now
from core.models import Alert
from incident_record.repository import incidents
from postgres import connect_from_env

from web_app_test.framework.reading import attribute_inside, page_at

DONT_CARE_ALERT = Alert(service="dont-care-service", alert_name="DontCareAlert")

# The line the stylesheet keeps on screen, by the class it does it to.
THE_HEADER_LINE: Final = ".//*[@class='alert']"

# What the incident page's poll replaces, by the ids the reply names them by.
THE_RESOLVE_SLOT: Final = ".//*[@id='resolve-slot']"
THE_WITHDRAW_SLOT: Final = ".//*[@id='withdraw-slot']"

# The `data-` attribute each control carries its incident's id in.
THE_RESOLVE_CONTROL: Final = "resolve"
THE_WITHDRAW_CONTROL: Final = "withdraw"


@pytest.mark.component
def test_the_front_page_keeps_both_controls_in_the_header_line() -> None:
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            _the_page_holds(THE_RESOLVE_CONTROL, incident_id, inside=THE_HEADER_LINE),
            _the_page_holds(THE_WITHDRAW_CONTROL, incident_id, inside=THE_HEADER_LINE)
        ))


@pytest.mark.component
def test_an_incidents_page_keeps_both_controls_in_the_header_line() -> None:
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(f"/incidents/{incident_id}")
        ) \
        .then(all_of(
            _the_page_holds(THE_RESOLVE_CONTROL, incident_id, inside=THE_HEADER_LINE),
            _the_page_holds(THE_WITHDRAW_CONTROL, incident_id, inside=THE_HEADER_LINE)
        ))


@pytest.mark.component
def test_an_incidents_page_holds_each_control_in_the_slot_its_poll_replaces() -> None:
    # A control outside its slot is one no poll ever takes away: the reply
    # fills the empty slot with a second, and the first is still there once the
    # incident has ended.
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(f"/incidents/{incident_id}")
        ) \
        .then(all_of(
            _the_page_holds(THE_RESOLVE_CONTROL, incident_id, inside=THE_RESOLVE_SLOT),
            _the_page_holds(THE_WITHDRAW_CONTROL, incident_id, inside=THE_WITHDRAW_SLOT)
        ))


def _a_running_incident() -> str:
    with connect_from_env() as conn:
        return incidents.create(conn, DONT_CARE_ALERT, at=utc_now())


def _the_page_holds(control: str, incident_id: str, *, inside: str) -> Assertion[str]:
    """One control for this incident inside the container, and only one."""
    def assertion(page: str) -> bool:
        held = attribute_inside(inside, control, page)

        if held != [incident_id]:
            raise AssertionError(
                f"Expected one [{control}] control inside [{inside}], for "
                f"[{incident_id}], got {held}."
            )

        return True

    return assertion
