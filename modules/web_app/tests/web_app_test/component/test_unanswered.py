"""What a page is given to say so when Argus does not answer, or refuses.

htmx waits for ever by default and drops a refusal in silence, so a page whose
server has died looks like one with nothing new to say. These hold what the
script in `base.html` needs to tell the two apart: an end to the waiting, and a
line to say it in that no redraw takes away. What the script does with them
needs a browser to see.
"""

from __future__ import annotations

import json
from typing import Final
from xml.etree.ElementTree import Element

import html5lib
import pytest
from argus_testkit import Assertion, Scenario, all_of
from core import utc_now
from core.models import Alert
from incident_record.repository import incidents
from postgres import connect_from_env

from web_app_test.framework.reading import page_at

DONT_CARE_ALERT = Alert(service="dont-care-service", alert_name="DontCareAlert")

# Each element that asks by itself, and each that asks when pressed, by the
# attribute htmx reads the address from.
WHAT_POLLS: Final = ".//*[@hx-get]"
THE_RESOLVE_CONTROL: Final = ".//form[@hx-post]"
THE_WITHDRAW_CONTROL: Final = ".//button[@hx-post]"

# The two lines, by id and by the role that has a screen reader say them: a
# lost connection when it is next quiet, a refused press at once.
THE_CONNECTION_LINE: Final = "p[@id='connection'][@role='status']"
THE_REFUSAL_LINE: Final = "p[@id='refusal'][@role='alert']"


@pytest.mark.component
def test_the_front_page_can_say_that_argus_is_not_answering() -> None:
    _a_running_incident()

    Scenario() \
        .given() \
        .when(
            lambda: page_at("/")
        ) \
        .then(all_of(
            _it_stops_waiting_for(WHAT_POLLS),
            _no_redraw_takes_away(THE_CONNECTION_LINE),
            _no_redraw_takes_away(THE_REFUSAL_LINE)
        ))


@pytest.mark.component
def test_an_incidents_page_can_say_that_argus_is_not_answering() -> None:
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(f"/incidents/{incident_id}")
        ) \
        .then(all_of(
            _it_stops_waiting_for(WHAT_POLLS),
            _no_redraw_takes_away(THE_CONNECTION_LINE),
            _no_redraw_takes_away(THE_REFUSAL_LINE)
        ))


@pytest.mark.component
def test_the_history_can_say_that_argus_is_not_answering() -> None:
    Scenario() \
        .given() \
        .when(
            lambda: page_at("/history")
        ) \
        .then(all_of(
            _it_stops_waiting_for(WHAT_POLLS),
            _no_redraw_takes_away(THE_CONNECTION_LINE)
        ))


@pytest.mark.component
def test_a_control_cannot_be_pressed_again_while_it_is_being_answered() -> None:
    # Off only while it waits, so the waiting has to end: a control with no
    # timeout is one a lost connection switches off for good.
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(f"/incidents/{incident_id}")
        ) \
        .then(all_of(
            _pressing_switches_off(THE_RESOLVE_CONTROL, "find button"),
            _it_stops_waiting_for(THE_RESOLVE_CONTROL),
            _pressing_switches_off(THE_WITHDRAW_CONTROL, "this"),
            _it_stops_waiting_for(THE_WITHDRAW_CONTROL)
        ))


def _a_running_incident() -> str:
    with connect_from_env() as conn:
        return incidents.create(conn, DONT_CARE_ALERT, at=utc_now())


def _it_stops_waiting_for(asking: str) -> Assertion[str]:
    """The one element that asks gives up after some time of its own."""
    def assertion(page: str) -> bool:
        asked_with = _the_only(asking, page).get("hx-request", "{}")
        waits_for = json.loads(asked_with).get("timeout", 0)

        if waits_for <= 0:
            raise AssertionError(
                f"Expected [{asking}] to stop waiting for an answer after a while, "
                f"it is asked with [{asked_with}]."
            )

        return True

    return assertion


def _pressing_switches_off(control: str, switched_off: str) -> Assertion[str]:
    """`switched_off` is htmx's own way of naming it, from the control."""
    def assertion(page: str) -> bool:
        named = _the_only(control, page).get("hx-disabled-elt")

        if named != switched_off:
            raise AssertionError(
                f"Expected pressing [{control}] to switch off [{switched_off}], got [{named}]."
            )

        return True

    return assertion


def _no_redraw_takes_away(line: str) -> Assertion[str]:
    """One such line on the page, outside everything a poll replaces."""
    def assertion(page: str) -> bool:
        document = _as_a_browser_builds(page)
        held = len(document.findall(f".//{line}"))
        replaced = len(document.findall(f"{WHAT_POLLS}//{line}"))

        if (held, replaced) != (1, 0):
            raise AssertionError(
                f"Expected one [{line}] that no poll replaces, got {held}, "
                f"{replaced} of them inside what a poll replaces."
            )

        return True

    return assertion


def _the_only(element: str, page: str) -> Element:
    found = _as_a_browser_builds(page).findall(element)

    if len(found) != 1:
        raise AssertionError(f"Expected the page to have one [{element}], got {len(found)}.")

    return found[0]


def _as_a_browser_builds(page: str) -> Element:
    document: Element = html5lib.parse(page, namespaceHTMLElements=False)

    return document
