"""The header line that stays on screen, and the two controls that live in it.

An incident's tables scroll for pages, and the header line is the part that
does not scroll away - so a button to stop Argus is of use only inside it.
Where an element ends up is the browser's decision and not the template's, so
these ask the page as a browser builds it.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Final

import pytest
from argus_testkit import Assertion, Scenario, all_of
from core import utc_now
from core.models import IncidentStatus

from web_pages_test.framework.incidents import a_running_incident, an_incident_waiting_for_a_worker
from web_pages_test.framework.reading import (
    as_a_browser_builds,
    attribute_inside,
    page_at,
    words_of,
)

# The line the stylesheet keeps on screen, by the class it does it to.
THE_HEADER_LINE: Final = ".//*[@class='alert']"

THE_STATUS: Final = f".//*[@class='status {IncidentStatus.ACKNOWLEDGED}']"
THE_TIMER: Final = ".//*[@class='elapsed']"

# What each page's poll replaces.
THE_FRONT_PAGES_POLL: Final = ".//*[@id='now']"
AN_INCIDENTS_POLL: Final = ".//*[@id='walk']"

# The `data-` attribute each control carries its incident's id in.
THE_RESOLVE_CONTROL: Final = "resolve"
THE_WITHDRAW_CONTROL: Final = "withdraw"


@pytest.mark.component
def test_the_front_page_keeps_both_controls_in_the_header_line() -> None:
    incident_id = a_running_incident()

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
    incident_id = a_running_incident()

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
@pytest.mark.parametrize(("address", "polled"), [
    ("/", THE_FRONT_PAGES_POLL),
    ("/now", THE_FRONT_PAGES_POLL),
    ("/incidents/{}", AN_INCIDENTS_POLL),
    ("/incidents/{}/walk", AN_INCIDENTS_POLL)
], ids=["front-page", "front-page-poll", "incident-page", "incident-page-poll"])
def test_the_header_line_is_in_the_part_of_the_page_its_poll_replaces(address: str,
                                                                      polled: str) -> None:
    # What is said outside that part is said once, as the page opens: a status
    # there would go on calling an incident running that has ended, beside a
    # button to stop it.
    incident_id = a_running_incident()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(all_of(
            _the_page_has_one(THE_HEADER_LINE),
            _the_page_has_one(THE_HEADER_LINE, inside=polled),
            _the_page_has_one(THE_STATUS, inside=THE_HEADER_LINE),
            _the_page_has_one(THE_TIMER, inside=THE_HEADER_LINE),
            _the_page_holds(THE_RESOLVE_CONTROL, incident_id, inside=THE_HEADER_LINE),
            _the_page_holds(THE_WITHDRAW_CONTROL, incident_id, inside=THE_HEADER_LINE)
        ))


@pytest.mark.component
@pytest.mark.parametrize(("open_for", "said"), [
    (timedelta(minutes=5, seconds=30), r"open for 5:\d\d"),
    (timedelta(hours=2, minutes=5, seconds=30), r"open for 2:05:\d\d")
], ids=["minutes", "hours"])
def test_the_header_line_says_how_long_the_incident_has_been_open(open_for: timedelta,
                                                                  said: str) -> None:
    # Named, because a screen reader comes to it as one more number in the line.
    # The seconds are whatever they have come to by the time the page is made.
    an_incident_waiting_for_a_worker(opened_at=utc_now() - open_for)

    Scenario() \
        .given(
            open_for
        ) \
        .when(
            lambda: page_at("/")
        ) \
        .then(
            _the_header_line_says(said)
        )


def _the_header_line_says(expected: str) -> Assertion[str]:
    """Those words, a pattern of them, and no digit straight after."""
    def assertion(page: str) -> bool:
        [line] = as_a_browser_builds(page).findall(THE_HEADER_LINE)

        if not re.search(rf"{expected}(?![\d:])", words_of(line)):
            raise AssertionError(
                f"Expected the header line to say [{expected}], it says [{words_of(line)}]."
            )

        return True

    return assertion


def _the_page_has_one(element: str, *, inside: str | None = None) -> Assertion[str]:
    """One such element in the whole page, or in the container, and only one."""
    def assertion(page: str) -> bool:
        document = as_a_browser_builds(page)
        around = [document] if inside is None else document.findall(inside)
        found = sum(len(container.findall(element)) for container in around)

        if found != 1:
            raise AssertionError(
                f"Expected one [{element}] inside [{inside or 'the page'}], got [{found}]."
            )

        return True

    return assertion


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
