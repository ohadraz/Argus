"""What the page's own script, `assets/page.js`, does, in the browser it is written for.

The page asks every two seconds, and the script is what keeps that from getting
in a reader's way, and what says so when Argus does not answer or refuses. The
other suites hold what the page is sent; only a browser shows what becomes of it.

Chrome, as it is installed. Nothing listens anywhere: whatever the browser asks
for is answered here, by the application itself.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Final

import pytest
from argus_testkit import Assertion, Scenario, all_of, calling
from core import utc_now
from core.models import Alert, IncidentStatus
from fastapi.testclient import TestClient
from incident_events import OnsetDetected
from incident_record.repository import events, incidents
from playwright.sync_api import Browser, Dialog, Page, Route, expect, sync_playwright
from postgres import connect_from_env

from web_app_test.framework.application import app

DONT_CARE_ALERT: Final = Alert(service="dont-care-service", alert_name="DontCareAlert")

# What the page's clock stands at. It is moved by the test alone, so a poll
# comes when a test asks for one and nothing waits two seconds for it.
SOME_MOMENT: Final = datetime(2026, 8, 30, 10, 14, 5, tzinfo=UTC)
LONG_ENOUGH_FOR_ONE_POLL: Final = timedelta(seconds=2)
# htmx finishes a redraw 20 ms after it, by the same clock.
LONG_ENOUGH_FOR_A_REDRAW_TO_SETTLE: Final = timedelta(milliseconds=50)

# Real time, which the page's stopped clock does not touch: how long a poll that
# was asked for has to be dealt with before the test fails.
THE_LONGEST_A_POLL_TAKES: Final = timedelta(seconds=5)

DONT_CARE_ONSET: Final = "2026-08-30T10:14:00+00:00"

THE_LINK_TO_ITS_WALK: Final = "the whole walk"
THE_TIMELINE: Final = "What Argus did"
THE_ROOM_OVER_A_LINKED_ROW: Final = (
    "getComputedStyle(document.querySelector('.timeline-table tbody tr')).scrollMarginTop")
THE_CONNECTION_LINE: Final = "#connection"
THE_REFUSAL_LINE: Final = "#refusal"


class _TheServer:
    """The application as the browser reaches it, until it stops answering."""

    def __init__(self, client: TestClient) -> None:
        self._client = client
        self._answers = True

    def stops_answering(self) -> None:
        self._answers = False

    def answer(self, route: Route) -> None:
        if not self._answers:
            route.abort("connectionrefused")
            return

        asked = route.request
        answered = self._client.request(asked.method, asked.url, headers=asked.headers,
                                        content=asked.post_data_buffer)
        route.fulfill(status=answered.status_code, headers=dict(answered.headers),
                      body=answered.content)


@pytest.fixture(scope="module")
def chrome() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        yield browser
        browser.close()


@pytest.fixture
def server() -> Iterator[_TheServer]:
    with TestClient(app) as client:
        yield _TheServer(client)


@pytest.fixture
def page(chrome: Browser, server: _TheServer) -> Iterator[Page]:
    """A window with nothing open in it yet, its clock stopped at `SOME_MOMENT`
    and every question a control asks answered with yes."""
    with chrome.new_context(base_url="http://testserver") as context:
        page = context.new_page()
        page.route("**/*", server.answer)
        page.on("dialog", _say_yes)
        page.clock.install(time=SOME_MOMENT - timedelta(minutes=1))
        page.clock.pause_at(SOME_MOMENT)
        yield page


@pytest.mark.component
def test_a_poll_with_nothing_new_leaves_the_reader_where_they_were(page: Page) -> None:
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto("/")),
            calling(lambda: page.get_by_text(THE_LINK_TO_ITS_WALK).focus())
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(
            _the_focus_is_on(THE_LINK_TO_ITS_WALK)
        )


@pytest.mark.component
def test_a_poll_with_a_new_step_leaves_the_focus_in_the_table_being_scrolled(page: Page) -> None:
    incident_id = _a_running_incident()
    _a_step_recorded_on(incident_id)

    Scenario() \
        .given(
            calling(lambda: page.goto("/")),
            calling(lambda: page.get_by_role("region", name=THE_TIMELINE).focus()),
            calling(lambda: _a_step_recorded_on(incident_id))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_timeline_has_lines(2),
            _the_focus_is_in_the_region(THE_TIMELINE)
        ))


@pytest.mark.component
def test_a_poll_with_a_new_step_leaves_a_linked_row_as_clear_of_the_heading(page: Page) -> None:
    incident_id = _a_running_incident()
    _a_step_recorded_on(incident_id)

    Scenario() \
        .given(
            calling(lambda: page.goto("/")),
            calling(lambda: _the_room_over_a_linked_row_is_noted(page)),
            calling(lambda: _a_step_recorded_on(incident_id))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_timeline_has_lines(2),
            _the_room_over_a_linked_row_is_as_it_was_noted
        ))


@pytest.mark.component
def test_a_server_that_stops_answering_is_said_on_the_page(page: Page,
                                                           server: _TheServer) -> None:
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto("/")),
            calling(server.stops_answering)
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(
            _it_says(THE_CONNECTION_LINE,
                     f"This page has not been able to update since {SOME_MOMENT:%H:%M:%S} UTC. "
                     "What it shows may be out of date.")
        )


@pytest.mark.component
def test_a_refused_press_is_said_on_the_page(page: Page) -> None:
    # Ended between the page opening and the press, with no poll in between to
    # take the button away.
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto("/")),
            calling(lambda: _it_ends(incident_id))
        ) \
        .when(
            lambda: _after_pressing("withdraw", page)
        ) \
        .then(
            _it_says(THE_REFUSAL_LINE, f"Not done: incident {incident_id} has already ended.")
        )


def _a_running_incident() -> str:
    with connect_from_env() as conn:
        return incidents.create(conn, DONT_CARE_ALERT, at=utc_now())


def _a_step_recorded_on(incident_id: str) -> None:
    with connect_from_env() as conn:
        events.record(conn, OnsetDetected(incident_id=incident_id, onset=DONT_CARE_ONSET))


def _it_ends(incident_id: str) -> None:
    with connect_from_env() as conn:
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATED, at=utc_now())


def _say_yes(question: Dialog) -> None:
    question.accept()


def _after_one_poll(page: Page) -> Page:
    """The page once it has asked again, dealt with what came back and settled."""
    page.evaluate("""() => {
        document.addEventListener(
            'htmx:afterRequest', () => { window.dealtWith = true; }, {once: true});
    }""")
    page.clock.run_for(LONG_ENOUGH_FOR_ONE_POLL // timedelta(milliseconds=1))
    page.wait_for_function("() => window.dealtWith",
                           timeout=THE_LONGEST_A_POLL_TAKES // timedelta(milliseconds=1))
    page.clock.run_for(LONG_ENOUGH_FOR_A_REDRAW_TO_SETTLE // timedelta(milliseconds=1))

    return page


def _the_room_over_a_linked_row_is_noted(page: Page) -> None:
    page.evaluate(f"() => {{ window.noted = {THE_ROOM_OVER_A_LINKED_ROW}; }}")


def _after_pressing(button: str, page: Page) -> Page:
    page.get_by_role("button", name=button).click()

    return page


def _the_focus_is_on(expected: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        expect(page.get_by_text(expected)).to_be_focused()

        return True

    return assertion


def _the_focus_is_in_the_region(expected: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        expect(page.get_by_role("region", name=expected)).to_be_focused()

        return True

    return assertion


def _the_timeline_has_lines(expected: int) -> Assertion[Page]:
    """So that a redraw that never came is not taken for one that kept the focus."""
    def assertion(page: Page) -> bool:
        expect(page.locator(".timeline-table .line")).to_have_count(expected)

        return True

    return assertion


def _the_room_over_a_linked_row_is_as_it_was_noted(page: Page) -> bool:
    noted, now = page.evaluate(f"() => [window.noted, {THE_ROOM_OVER_A_LINKED_ROW}]")

    if now != noted:
        raise AssertionError(
            f"Expected a linked row to stop [{noted}] under the top of its table, "
            f"as before the redraw, got [{now}]."
        )

    return True


def _it_says(line: str, expected: str) -> Assertion[Page]:
    """Waits for the words, since a press is answered a moment after it."""
    def assertion(page: Page) -> bool:
        expect(page.locator(line)).to_have_text(expected)

        return True

    return assertion
