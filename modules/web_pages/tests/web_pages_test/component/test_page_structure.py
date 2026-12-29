"""What somebody who cannot see a page has to find their way around it by.

A screen reader moves by regions and by headings, and says a change only where
a line was put to say it in. So each page has one main region, one heading of
its own and a link that leads to them, and the pages that follow an incident
have a line for its status. What the script writes there needs a browser to see.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

import pytest
from argus_testkit import Assertion, Scenario, all_of
from core import utc_now
from core.models import Alert
from incident_record.repository import incidents
from postgres import connect_from_env

from web_pages_test.framework.assertions import no_redraw_takes_away
from web_pages_test.framework.incidents import (
    an_incident_waiting_for_a_worker,
    an_incident_with_every_table,
)
from web_pages_test.framework.reading import as_a_browser_builds, page_at, words_of

SOME_ALERT_NAME: Final = "SomeAlert"
SOME_SERVICE: Final = "some-service"

THE_FRONT_PAGE: Final = "/"
THE_HISTORY: Final = "/history"
AN_INCIDENTS_PAGE: Final = "/incidents/{}"
A_POSTMORTEM: Final = "/incidents/{}/postmortem"

THE_TAB: Final = ".//title"
THE_INCIDENTS_NAME: Final = ".//h1/a"
THE_STATUS_LINE: Final = "p[@id='announcement'][@role='status']"
THE_LINK_HOME: Final = ".//a[@class='home']"
THE_LOGO: Final = f"{THE_LINK_HOME}/img"
THE_NOTE: Final = ".//input[@name='note']"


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
@pytest.mark.parametrize("staged", [an_incident_waiting_for_a_worker, an_incident_with_every_table],
                         ids=["not-written-yet", "written"])
def test_a_postmortem_s_tab_says_which_incident_it_is_of(staged: Callable[[], str]) -> None:
    # Two of them open side by side, to be compared, are two tabs.
    incident_id = staged()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(A_POSTMORTEM.format(incident_id))
        ) \
        .then(
            _its_tab_names_the_incident_as_its_heading_does
        )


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
            no_redraw_takes_away(THE_STATUS_LINE)
        )


@pytest.mark.component
@pytest.mark.parametrize("address", [
    THE_FRONT_PAGE, AN_INCIDENTS_PAGE, A_POSTMORTEM, THE_HISTORY
], ids=["front-page", "incident-page", "postmortem", "history"])
def test_every_link_on_a_page_leads_somewhere(address: str) -> None:
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(
            _every_link_leads_somewhere
        )


@pytest.mark.component
def test_the_link_home_says_its_name_once() -> None:
    # The name is written beside the logo, so a logo that says it too has it
    # read out twice.
    Scenario() \
        .given() \
        .when(
            lambda: page_at(THE_HISTORY)
        ) \
        .then(
            all_of(
                _the_one(THE_LOGO, has="alt", of=""),
                _the_words_of(THE_LINK_HOME, begin_with="Argus")
            )
        )


@pytest.mark.component
def test_the_note_is_said_to_be_optional() -> None:
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(AN_INCIDENTS_PAGE.format(incident_id))
        ) \
        .then(
            _the_one(THE_NOTE, has="aria-label", of="what ended it (optional)")
        )


def _a_running_incident() -> str:
    with connect_from_env() as conn:
        return incidents.create(
            conn, Alert(service=SOME_SERVICE, alert_name=SOME_ALERT_NAME), at=utc_now()
        )


def _no_incidents_at_all() -> None:
    with connect_from_env() as conn, conn.cursor() as cursor:
        cursor.execute("TRUNCATE incident CASCADE")


def _its_tab_names_the_incident_as_its_heading_does(page: str) -> bool:
    document = as_a_browser_builds(page)
    [tab], [named] = document.findall(THE_TAB), document.findall(THE_INCIDENTS_NAME)

    if words_of(tab) != f"Argus - {words_of(named)}":
        raise AssertionError(
            f"Expected the tab to name [{words_of(named)}], as the heading does, "
            f"got [{words_of(tab)}]."
        )

    return True


def _its_one_heading_says(named: str) -> Assertion[str]:
    """One first-level heading on the page, inside its one main region."""
    def assertion(page: str) -> bool:
        document = as_a_browser_builds(page)
        regions = len(document.findall(".//main"))
        headings = [words_of(heading) for heading in document.findall(".//h1")]
        inside = [words_of(heading) for heading in document.findall(".//main//h1")]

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
    document = as_a_browser_builds(page)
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
                  for link in as_a_browser_builds(page).findall(".//nav/a[@aria-current='page']")]

        if marked != expected:
            raise AssertionError(
                f"Expected the navigation to mark {expected} as the page being read, got {marked}."
            )

        return True

    return assertion


def _every_link_leads_somewhere(page: str) -> bool:
    nowhere = [words_of(link) for link in as_a_browser_builds(page).findall(".//a")
               if not link.get("href")]

    if nowhere:
        raise AssertionError(f"Expected every link to lead somewhere, {nowhere} do not.")

    return True


def _the_one(element: str, *, has: str, of: str) -> Assertion[str]:
    """One such element on the page, with that attribute of that value."""
    def assertion(page: str) -> bool:
        found = [each.get(has) for each in as_a_browser_builds(page).findall(element)]

        if found != [of]:
            raise AssertionError(f"Expected one [{element}] with a [{has}] of [{of}], got {found}.")

        return True

    return assertion


def _the_words_of(element: str, *, begin_with: str) -> Assertion[str]:
    """One such element on the page, and how what it says begins."""
    def assertion(page: str) -> bool:
        found = [words_of(each) for each in as_a_browser_builds(page).findall(element)]

        if len(found) != 1 or not found[0].startswith(begin_with):
            raise AssertionError(
                f"Expected one [{element}], its words beginning with [{begin_with}], got {found}."
            )

        return True

    return assertion
