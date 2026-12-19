"""What somebody who cannot see a page has to find their way around it by.

A screen reader moves by regions and by headings, and says a change only where
a line was put to say it in. So each page has one main region, one heading of
its own and a link that leads to them, and the pages that follow an incident
have a line for its status. What the script writes there needs a browser to see.
"""

from __future__ import annotations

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

SOME_ALERT_NAME: Final = "SomeAlert"
SOME_SERVICE: Final = "some-service"

THE_FRONT_PAGE: Final = "/"
THE_HISTORY: Final = "/history"
AN_INCIDENTS_PAGE: Final = "/incidents/{}"
A_POSTMORTEM: Final = "/incidents/{}/postmortem"

WHAT_POLLS: Final = ".//*[@hx-get]"
THE_STATUS_LINE: Final = "p[@id='announcement'][@role='status']"


@pytest.mark.component
@pytest.mark.parametrize("address, named", [
    (THE_FRONT_PAGE, SOME_ALERT_NAME),
    (AN_INCIDENTS_PAGE, SOME_ALERT_NAME),
    (A_POSTMORTEM, SOME_ALERT_NAME),
    (THE_HISTORY, "Incidents")
], ids=["front-page", "incident-page", "postmortem", "history"])
def test_a_page_has_one_main_region_under_a_heading_of_its_own(address: str, named: str) -> None:
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(all_of(
            _its_one_heading_says(named),
            _a_link_leads_past_the_navigation
        ))


@pytest.mark.component
def test_the_front_page_has_a_heading_while_nothing_is_happening() -> None:
    _no_incidents_at_all()

    Scenario() \
        .given() \
        .when(
            lambda: page_at(THE_FRONT_PAGE)
        ) \
        .then(
            _its_one_heading_says("Nothing is happening")
        )


@pytest.mark.component
@pytest.mark.parametrize("address, marked", [
    (THE_FRONT_PAGE, [THE_FRONT_PAGE]),
    (THE_HISTORY, [THE_HISTORY]),
    (AN_INCIDENTS_PAGE, [])
], ids=["front-page", "history", "a-page-the-navigation-does-not-name"])
def test_the_navigation_marks_the_page_being_read(address: str, marked: list[str]) -> None:
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(
            _the_navigation_marks(marked)
        )


@pytest.mark.component
@pytest.mark.parametrize("address", [
    THE_FRONT_PAGE, AN_INCIDENTS_PAGE
], ids=["front-page", "incident-page"])
def test_a_page_that_follows_an_incident_can_announce_its_status(address: str) -> None:
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(
            _no_redraw_takes_away(THE_STATUS_LINE)
        )


def _a_running_incident() -> str:
    with connect_from_env() as conn:
        return incidents.create(
            conn, Alert(service=SOME_SERVICE, alert_name=SOME_ALERT_NAME), at=utc_now()
        )


def _no_incidents_at_all() -> None:
    with connect_from_env() as conn, conn.cursor() as cursor:
        cursor.execute("TRUNCATE incident CASCADE")


def _its_one_heading_says(named: str) -> Assertion[str]:
    """One first-level heading on the page, inside its one main region."""
    def assertion(page: str) -> bool:
        document = _as_a_browser_builds(page)
        regions = len(document.findall(".//main"))
        headings = [_words_of(heading) for heading in document.findall(".//h1")]
        inside = [_words_of(heading) for heading in document.findall(".//main//h1")]

        if regions != 1 or len(headings) != 1 or headings != inside or named not in headings[0]:
            raise AssertionError(
                f"Expected one main region, with the page's one first-level heading in it "
                f"saying [{named}], got {regions} regions, the headings {headings}, and "
                f"{inside} of them inside."
            )

        return True

    return assertion


def _a_link_leads_past_the_navigation(page: str) -> bool:
    """The first link on the page, because a keyboard reaches them in order."""
    document = _as_a_browser_builds(page)
    first = document.findall(".//a")[0].get("href")
    regions = [f"#{region.get('id')}" for region in document.findall(".//main")]

    if [first] != regions:
        raise AssertionError(
            f"Expected the page's first link to lead to its main region {regions}, "
            f"it leads to [{first}]."
        )

    return True


def _the_navigation_marks(expected: list[str]) -> Assertion[str]:
    def assertion(page: str) -> bool:
        marked = [link.get("href")
                  for link in _as_a_browser_builds(page).findall(".//nav/a[@aria-current='page']")]

        if marked != expected:
            raise AssertionError(
                f"Expected the navigation to mark {expected} as the page being read, got {marked}."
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


def _words_of(element: Element) -> str:
    return " ".join("".join(element.itertext()).split())


def _as_a_browser_builds(page: str) -> Element:
    document: Element = html5lib.parse(page, namespaceHTMLElements=False)

    return document
