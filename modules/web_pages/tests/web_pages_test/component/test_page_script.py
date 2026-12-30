"""What the page's own script, `assets/page.js`, does, in the browser it is written for,
and what its stylesheet leaves in sight there.

The page asks every two seconds, and the script is what keeps that from getting
in a reader's way, and what says so when Argus does not answer or refuses. The
other suites hold what the page is sent; only a browser shows what becomes of it.

Chrome, as it is installed. Nothing listens anywhere: whatever the browser asks
for is answered here, by the application itself. The cases about a page
being reloaded or gone back to have the application on a port of its own.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Final

import pytest
from argus_testkit import Assertion, Scenario, all_of, calling
from conversation_contract import Report, ReportChannel
from core import Clock, the_clock, to_iso, utc_now
from core.models import Alert, IncidentStatus, Reference
from evidence_contract import DatedEntry
from fastapi.testclient import TestClient
from incident_events import (
    IncidentEvent,
    LogsRetrieved,
    OnsetDetected,
    PersonWrote,
    QuestionAnswered,
    StatusChanged,
)
from incident_record.repository import events, incidents
from playwright.sync_api import (
    Browser,
    Dialog,
    Page,
    Route,
    ViewportSize,
    expect,
    sync_playwright,
)
from postgres import connect_from_env
from serving_testkit import served

from web_pages_test.framework.application import app
from web_pages_test.framework.incidents import (
    DONT_CARE_WORDS,
    SOME_MINUTE,
    THE_MINUTE_AFTER,
    an_incident_waiting_for_a_worker,
    an_incident_with_every_table,
    with_no_readable_alert,
)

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

# What Argus's clock stands at while the page's stands at the moment above, and
# how fast a stack may run it. Half a second past the second, so that a count of
# whole seconds does not turn on what a millisecond is rounded to.
A_MOMENT_ON_ARGUS_CLOCK: Final = datetime(2026, 11, 3, 21, 40, 0, 500_000, tzinfo=UTC)
TEN_TIMES_AS_FAST: Final = 10.0
ONE_SECOND: Final = timedelta(seconds=1)

DONT_CARE_ONSET: Final = "2026-08-30T10:14:00+00:00"

THE_FRONT_PAGE: Final = "/"
THE_HISTORY: Final = "/history"
AN_INCIDENTS_PAGE: Final = "/incidents/{}"
A_POSTMORTEM: Final = "/incidents/{}/postmortem"

# Two hours ahead of UTC in winter.
ISRAEL: Final = "Asia/Jerusalem"
THE_LOCAL_TIME_IN_THE_HEAD: Final = "[data-head=date] + dd .local"
AN_EVENING: Final = datetime(2026, 12, 24, 19, 30, 13, tzinfo=UTC)
PAST_MIDNIGHT_IN_ISRAEL: Final = datetime(2026, 12, 24, 22, 30, 13, tzinfo=UTC)

# Half of a common screen, where two windows are watched side by side.
HALF_A_SCREEN: Final = ViewportSize(width=960, height=1080)
A_NARROW_WINDOW: Final = ViewportSize(width=320, height=800)
A_PHONE: Final = ViewportSize(width=390, height=800)
# What is left of a 1280 x 800 window at those zooms.
AT_200_PERCENT: Final = ViewportSize(width=640, height=400)
AT_400_PERCENT: Final = ViewportSize(width=320, height=200)
FAR_DOWN_THE_PAGE: Final = 600
# Past the end of any page here, which is where a browser stops.
THE_END_OF_THE_PAGE: Final = 1_000_000
# Rows of the history, in a window as small as a phone's.
MORE_THAN_A_WINDOW_HOLDS: Final = 15
MORE_THAN_A_TABLE_SHOWS_AT_ONCE: Final = 60
# Less than a table goes on for past the edge of its frame in a narrow window. The
# timeline is at its narrowest in the first second of a minute, when its times
# are said without their seconds, and goes on for 29 then.
SOME_WAY_ACROSS: Final = 20
THE_LEFT_EDGE: Final = 0
# More presses of the Tab key than any page here has places for it to stop.
MORE_THAN_ENOUGH_PRESSES: Final = 60

THE_LINK_TO_ITS_WALK: Final = "the whole walk"
THE_LINK_TO_THE_HISTORY: Final = "every incident"
THE_LINK_OF_THE_ONSET: Final = ".timeline-table a.jump"
THE_LINK_TO_AN_INCIDENT: Final = "[data-incident='{}'] a[title]"
THE_LINK_TO_ANOTHER_OPEN_ONE: Final = "[data-also-open='{}']"
THE_TIMELINE: Final = "What Argus did"
THE_METRICS: Final = "Metrics it read"
THE_LOGS: Final = "Logs it read"
A_ROW_OF_THE_METRICS: Final = f"minute-{to_iso(SOME_MINUTE)}"
THE_ROW_LINKED_TO: Final = "tr:target"
THE_ROOM_OVER_A_LINKED_ROW: Final = (
    "getComputedStyle(document.querySelector('.timeline-table tbody tr')).scrollMarginTop")
# What the page asks its server, by the method it does it with.
A_POLL: Final = "GET"
A_PRESS: Final = "POST"

# What a tunnel or a proxy may answer with in place of Argus, and as a success.
A_SIGN_IN_PAGE: Final = "<!doctype html><title>Sign in</title><h1>Sign in to go on</h1>"

WITHDRAW: Final = "withdraw"
RESOLVED: Final = "resolved"
THE_INCIDENT: Final = ".alert h1"
THE_WORDS_FOR_ONE_IT_CANNOT_READ: Final = "h1[data-unreadable]"
THE_NOTE: Final = ".resolve-note"
WHAT_UNDOES_TYPING: Final = "ControlOrMeta+z"
# What the one line read says, after the columns for its time and its level.
THE_LINE_READ: Final = ".logs-table tr[id] .message"
THE_FIRST_LINE: Final = ".timeline-table .line:first-child"
THE_NEWEST_LINE: Final = ".timeline-table .line:last-child"
HALF_A_NOTE: Final = "somebody rolled"
THE_REST_OF_IT: Final = " it back"
NOTHING_TYPED: Final = ""
THE_STATUS: Final = ".status"
THE_TIMER: Final = ".elapsed"
HOW_LONG_AGO_THE_LAST_STEP_WAS: Final = ".since"
# What has the focus, whether it had it before, and whether any of a few points of
# the part of it inside the window is its own - or `None` once nothing has it.
WHERE_THE_FOCUS_IS: Final = """() => {
    const stop = document.activeElement;
    if (!stop || stop === document.body) { return null; }

    const again = stop.dataset.stopped === 'yes';
    stop.dataset.stopped = 'yes';

    const box = stop.getBoundingClientRect();
    const [left, right] = [Math.max(box.left, 0), Math.min(box.right, innerWidth)];
    const [top, bottom] = [Math.max(box.top, 0), Math.min(box.bottom, innerHeight)];
    const seen = right > left && bottom > top && [0.1, 0.5, 0.9].some(down =>
        [0.1, 0.5, 0.9].some(along => stop.contains(document.elementFromPoint(
            left + (right - left) * along, top + (bottom - top) * down))));

    return {again, seen, said: stop.outerHTML.slice(0, 60)};
}"""
NOTHING_TAKEN_AWAY: Final = ""
# Safari has none, and an element moved on the page is taken off it there.
WITHOUT_MOVE_BEFORE: Final = """
    for (const held of [Element, Document, DocumentFragment]) {
        delete held.prototype.moveBefore;
    }"""
# As a browser told to keep nothing of the pages it shows refuses it.
WITH_NOTHING_KEPT: Final = """
    Object.defineProperty(window, 'sessionStorage', {
        get() { throw new DOMException('Access is denied.', 'SecurityError'); }
    });"""
# As one with no room left does, once the first words are kept.
WITH_ROOM_FOR_ONE_LETTER: Final = """
    const setItem = Storage.prototype.setItem;
    Storage.prototype.setItem = function (name, words) {
        if (words.length > 1) { throw new DOMException('No room.', 'QuotaExceededError'); }
        setItem.call(this, name, words);
    };"""
# What the browser's tab says of an incident, from how it stands and its id, and of a
# front page with none.
THE_TAB: Final = "{}: DontCareAlert on dont-care-service #{} - Argus"
THE_TAB_WITH_NO_INCIDENT: Final = "Argus - what is happening now"
# A sentence in Hebrew with an English word in it, "I rolled back the flag by hand", and
# the two words it begins and ends with.
WHERE_IT_BEGINS: Final = "\u05d4\u05d7\u05d6\u05e8\u05ea\u05d9"
WHERE_IT_ENDS: Final = "\u05d1\u05e2\u05e6\u05de\u05d9"
A_SENTENCE_IN_HEBREW: Final = f"{WHERE_IT_BEGINS} \u05d0\u05ea \u05d4 flag {WHERE_IT_ENDS}"
# How far right of the word it ends with the word it begins with starts, in the one
# place the element says the sentence.
HOW_FAR_RIGHT_IT_BEGINS: Final = """(element, [sentence, first, last]) => {
    const words = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);

    while (words.nextNode()) {
        const at = words.currentNode.data.indexOf(sentence);
        if (at === -1) { continue; }

        const leftOf = (word, from) => {
            const said = document.createRange();
            said.setStart(words.currentNode, from);
            said.setEnd(words.currentNode, from + word.length);
            return said.getBoundingClientRect().left;
        };
        return leftOf(first, at) - leftOf(last, at + sentence.length - last.length);
    }

    return null;
}"""
DONT_CARE_MESSAGE: Final = Reference(source="dont-care", kind="dont-care", value="dont-care")
THE_STORY: Final = ".timeline-table"
WHO_RESOLVED_IT: Final = "p.resolution"
THE_DIRECTION_IT_IS_TYPED_IN: Final = "element => getComputedStyle(element).direction"
RIGHT_TO_LEFT: Final = "rtl"
LEFT_TO_RIGHT: Final = "ltr"
THE_ANNOUNCEMENT: Final = "#announcement"
THE_CONNECTION_LINE: Final = "#connection"
THE_REFUSAL_LINE: Final = "#refusal"
NOT_CONFIRMED: Final = ("Argus did not confirm this. The status on this page will say whether it "
                        "was done.")
NOT_CONFIRMED_WHERE_NOTHING_WILL_CHANGE: Final = (
    "Argus did not confirm this. Reload the page to see whether it was done.")
NOT_CONFIRMED_FOR_ANOTHER_INCIDENT: Final = (
    "Argus did not confirm this for incident #{}. The page of that incident will say whether "
    "it was done.")
# Longer than a page asks after an incident that Argus is done with.
LONG_AGO: Final = timedelta(days=1)


def _it_is_not_there_any_more(incident_id: str) -> None:
    """By hand, since nothing of Argus's deletes an incident."""
    with connect_from_env() as conn:
        conn.execute("DELETE FROM incident WHERE id = %s", (incident_id,))


def _it_cannot_be_read_any_more(incident_id: str) -> None:
    with connect_from_env() as conn:
        with_no_readable_alert(conn, incident_id)


class _TheServer:
    """The application as the browser reaches it, until something goes wrong on
    the way there or back."""

    def __init__(self, client: TestClient) -> None:
        self._client = client
        self._unanswered: Collection[str] = ()
        self._answers_lost: Collection[str] = ()
        self._in_front: str | None = None
        self._refusals: dict[str, str] = {}
        self._answers_held: Collection[str] = ()
        self._held: list[Route] = []

    def stops_answering(self, asked: Collection[str] = (A_POLL, A_PRESS)) -> None:
        self._unanswered = asked

    def loses_its_answer_to(self, asked: str) -> None:
        """What was asked is done, and the connection goes before that is said."""
        self._answers_lost = (asked,)

    def holds_its_answer_to(self, asked: str) -> None:
        """What was asked is done, and that is not said yet."""
        self._answers_held = (asked,)

    def loses_the_answers_it_held(self) -> None:
        for route in self._held:
            route.abort("connectionreset")

    def refuses_a_press_with(self, body: str) -> None:
        self._refusals = {A_PRESS: body}

    def refuses_a_poll_with(self, body: str) -> None:
        self._refusals = {A_POLL: body}

    def is_behind(self, page: str) -> None:
        """Something else answers for it, whatever is asked, with a page of its own."""
        self._in_front = page

    def is_reached_again(self) -> None:
        self._in_front = None

    def answer(self, route: Route) -> None:
        asked = route.request

        if self._in_front is not None:
            route.fulfill(content_type="text/html", body=self._in_front)
            return

        if asked.method in self._unanswered:
            route.abort("connectionrefused")
            return

        if asked.method in self._refusals:
            route.fulfill(status=HTTPStatus.UNPROCESSABLE_ENTITY,
                          content_type="application/json", body=self._refusals[asked.method])
            return

        answered = self._client.request(asked.method, asked.url, headers=asked.headers,
                                        content=asked.post_data_buffer)

        if asked.method in self._answers_lost:
            route.abort("connectionreset")
            return

        if asked.method in self._answers_held:
            self._held.append(route)
            return

        route.fulfill(status=answered.status_code, headers=dict(answered.headers),
                      body=answered.content)


class _ArgusClock:
    """The clock the application reads, standing at one moment until a test
    moves it, whatever speed it says it runs at."""

    def __init__(self, moment: datetime) -> None:
        self._moment = moment
        self._speed = 1.0

    def runs_at(self, speed: float) -> None:
        self._speed = speed

    def moves_on(self, by: timedelta) -> None:
        self._moment += by

    def read(self) -> Clock:
        moment = self._moment.timestamp()

        return Clock(epoch=moment, speed=self._speed, real_time=lambda: moment)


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
def argus_clock() -> Iterator[_ArgusClock]:
    clock = _ArgusClock(A_MOMENT_ON_ARGUS_CLOCK)
    app.dependency_overrides[the_clock] = clock.read

    try:
        yield clock
    finally:
        app.dependency_overrides.pop(the_clock, None)


@pytest.fixture
def page(chrome: Browser, server: _TheServer) -> Iterator[Page]:
    with _a_window(chrome, server) as page:
        yield page


@pytest.fixture
def page_in_israel(chrome: Browser, server: _TheServer) -> Iterator[Page]:
    with _a_window(chrome, server, timezone=ISRAEL) as page:
        yield page


@pytest.fixture
def page_from_a_port(chrome: Browser) -> Iterator[Page]:
    """A window that is sent its pages over a port, as a reader's is. Handed a page
    whole, as the other cases are, Chrome goes by itself to the row a reloaded page
    names; sent it over a port, it does not."""
    with served(app) as address, chrome.new_context(base_url=address) as context:
        yield context.new_page()


@contextmanager
def _a_window(chrome: Browser,
              server: _TheServer,
              *,
              timezone: str | None = None) -> Iterator[Page]:
    """A window with nothing open in it yet, its clock stopped at `SOME_MOMENT`
    and every question a control asks answered with yes. Fails the case where the
    page's script threw, which a browser says nowhere on the page."""
    thrown: list[str] = []

    with chrome.new_context(base_url="http://testserver", timezone_id=timezone) as context:
        page = context.new_page()
        page.route("**/*", server.answer)
        page.on("dialog", _say_yes)
        page.on("pageerror", lambda error: thrown.append(str(error)))
        page.clock.install(time=SOME_MOMENT - timedelta(minutes=1))
        page.clock.pause_at(SOME_MOMENT)
        yield page

    if thrown:
        raise AssertionError(f"Expected the page's script to throw nothing, it threw {thrown}.")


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
@pytest.mark.parametrize("table", [THE_TIMELINE, THE_METRICS], ids=["the-timeline", "the-metrics"])
def test_a_poll_with_a_new_step_leaves_a_table_as_far_across_as_it_was(table: str,
                                                                       page: Page) -> None:
    # The table a step adds a row to, and one it leaves alone.
    incident_id = an_incident_with_every_table()
    lines_as_it_opened = 4

    Scenario() \
        .given(
            calling(lambda: page.set_viewport_size(A_NARROW_WINDOW)),
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: _scrolled_across(table, SOME_WAY_ACROSS, page)),
            calling(lambda: _a_step_recorded_on(incident_id))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_timeline_has_lines(lines_as_it_opened + 1),
            _it_is_scrolled_across(table, SOME_WAY_ACROSS)
        ))


@pytest.mark.component
@pytest.mark.parametrize("prepared", [NOTHING_TAKEN_AWAY, WITHOUT_MOVE_BEFORE],
                         ids=["chrome", "a-browser-without-move-before"])
def test_a_poll_with_a_new_step_leaves_the_words_selected_in_a_log_line(prepared: str,
                                                                        page: Page) -> None:
    # Copying a line out of a running incident is what the table is for, and a
    # step arrives every few seconds.
    incident_id = an_incident_with_every_table()
    lines_as_it_opened = 4

    Scenario() \
        .given(
            calling(lambda: page.add_init_script(prepared)),
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: _having_selected(THE_LINE_READ, page)),
            calling(lambda: _a_step_recorded_on(incident_id))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_timeline_has_lines(lines_as_it_opened + 1),
            _the_words_selected_are(DONT_CARE_WORDS)
        ))


@pytest.mark.component
def test_a_poll_with_another_log_line_leaves_the_words_selected_in_the_one_before(
    page: Page
) -> None:
    incident_id = an_incident_with_every_table()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: _having_selected(THE_LINE_READ, page)),
            calling(lambda: _another_line_read_on(incident_id))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_logs_have_lines(2),
            _the_words_selected_are(DONT_CARE_WORDS)
        ))


@pytest.mark.component
def test_a_control_held_down_as_a_new_step_arrives_is_pressed_when_it_is_let_go(
    page: Page
) -> None:
    # A press is let go on what it began on, or it is no press: the button has to
    # be the same one still.
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: _a_step_recorded_on(incident_id)),
            calling(lambda: _holding_down(WITHDRAW, page)),
            calling(lambda: _after_one_poll(page))
        ) \
        .when(
            lambda: _having_let_go(page)
        ) \
        .then(all_of(
            _the_timeline_has_lines(1),
            _it_says(THE_STATUS, IncidentStatus.WITHDRAWN)
        ))


@pytest.mark.component
@pytest.mark.parametrize("link", [THE_LINK_OF_THE_ONSET, f"text={THE_LINK_TO_ITS_WALK}"],
                         ids=["a-link-of-the-timeline", "the-whole-walk"])
def test_a_poll_with_a_new_step_leaves_the_keyboard_on_a_link(link: str, page: Page) -> None:
    incident_id = an_incident_with_every_table()
    _a_step_recorded_on(incident_id, onset=to_iso(SOME_MINUTE))
    lines_as_it_opened = 5

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.locator(link).focus()),
            calling(lambda: _a_step_recorded_on(incident_id))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_timeline_has_lines(lines_as_it_opened + 1),
            _the_keyboard_is_on(link)
        ))


@pytest.mark.component
def test_a_newer_incident_leaves_the_keyboard_on_the_row_of_the_history_it_was_on(
    page: Page
) -> None:
    # By its place the row is the newer incident's now, and the next Enter would
    # open that one.
    an_older_incident = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_HISTORY)),
            calling(lambda: page.locator(
                THE_LINK_TO_AN_INCIDENT.format(an_older_incident)).focus()),
            calling(_a_running_incident)
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_history_has_rows(2),
            _the_keyboard_is_on(THE_LINK_TO_AN_INCIDENT.format(an_older_incident))
        ))


@pytest.mark.component
def test_a_newer_incident_takes_the_front_page_over_from_its_beginning(page: Page) -> None:
    # The same link leads to another incident now, and the same table is about
    # another: left there, the reader is in the middle of a story they never opened.
    an_older_incident = an_incident_with_every_table()

    Scenario() \
        .given(
            calling(lambda: page.set_viewport_size(A_NARROW_WINDOW)),
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: _scrolled_across(THE_TIMELINE, SOME_WAY_ACROSS, page)),
            calling(lambda: page.get_by_text(THE_LINK_TO_ITS_WALK).focus()),
            calling(an_incident_with_every_table)
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_incident_shown_is_no_longer(an_older_incident),
            _it_is_scrolled_across(THE_TIMELINE, THE_LEFT_EDGE),
            _the_keyboard_is_on(THE_INCIDENT)
        ))


@pytest.mark.component
def test_an_incident_arriving_on_an_idle_page_leaves_the_keyboard_on_the_link_it_was_on(
    page: Page
) -> None:
    # Another link comes before it now, and by its place it would be that one.
    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.get_by_text(THE_LINK_TO_THE_HISTORY).focus()),
            calling(_a_running_incident)
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _it_says(THE_STATUS, IncidentStatus.ACKNOWLEDGED),
            _the_focus_is_on(THE_LINK_TO_THE_HISTORY)
        ))


@pytest.mark.component
def test_another_open_incident_ending_leaves_the_keyboard_on_the_link_it_was_on(
    page: Page
) -> None:
    # The link before it is gone, and by its place it would be that one. What the
    # page says of the others' statuses is not announced as the status of its own.
    the_oldest, one_that_ends, the_newest = (_a_running_incident() for _each in range(3))

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.locator(
                THE_LINK_TO_ANOTHER_OPEN_ONE.format(the_oldest)).focus()),
            calling(lambda: _it_ends(one_that_ends))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _there_is_none_of(THE_LINK_TO_ANOTHER_OPEN_ONE.format(one_that_ends)),
            _the_keyboard_is_on(THE_LINK_TO_ANOTHER_OPEN_ONE.format(the_oldest)),
            _it_says(THE_ANNOUNCEMENT, "")
        ))


@pytest.mark.component
def test_an_incident_ending_leaves_the_keyboard_on_the_link_it_was_on(page: Page) -> None:
    # The link to its postmortem comes before it now.
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.get_by_text(THE_LINK_TO_THE_HISTORY).focus()),
            calling(lambda: _it_ends(incident_id))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _it_says(THE_STATUS, IncidentStatus.MITIGATED),
            _the_focus_is_on(THE_LINK_TO_THE_HISTORY)
        ))


@pytest.mark.component
def test_an_incident_that_cannot_be_read_any_more_leaves_the_keyboard_on_the_heading(
    page: Page
) -> None:
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.get_by_text(THE_LINK_TO_ITS_WALK).focus()),
            calling(lambda: _it_cannot_be_read_any_more(incident_id))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(
            _the_keyboard_is_on(THE_WORDS_FOR_ONE_IT_CANNOT_READ)
        )


@pytest.mark.component
@pytest.mark.parametrize("address", [THE_FRONT_PAGE, AN_INCIDENTS_PAGE],
                         ids=["the-front-page", "an-incidents-page"])
def test_the_tab_says_how_the_incident_stands_as_it_moves_on(address: str, page: Page) -> None:
    # It is all that somebody in another tab sees of the page.
    incident_id = _a_running_incident()
    page.goto(address.format(incident_id))
    as_it_opened = page.title()

    Scenario() \
        .given(
            calling(lambda: _it_ends(incident_id))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_tab_says(THE_TAB.format(IncidentStatus.MITIGATED, incident_id[:8])),
            _it_opened_with(as_it_opened,
                            THE_TAB.format(IncidentStatus.ACKNOWLEDGED, incident_id[:8]))
        ))


@pytest.mark.component
def test_an_incident_arriving_on_an_idle_page_is_named_in_its_tab(page: Page) -> None:
    page.goto(THE_FRONT_PAGE)
    as_it_opened = page.title()

    Scenario() \
        .given(
            calling(_a_running_incident)
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _it_opened_with(as_it_opened, THE_TAB_WITH_NO_INCIDENT),
            _the_tab_names_the_incident_shown
        ))


@pytest.mark.component
def test_an_incident_arriving_in_the_history_leaves_its_tab_as_it_was(page: Page) -> None:
    # It is about every incident, and names none.
    page.goto(THE_HISTORY)
    as_it_opened = page.title()

    Scenario() \
        .given(
            calling(_a_running_incident)
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_history_has_rows(1),
            _the_tab_says(as_it_opened)
        ))


@pytest.mark.component
@pytest.mark.parametrize("prepared", [NOTHING_TAKEN_AWAY, WITHOUT_MOVE_BEFORE,
                                      WITH_NOTHING_KEPT, WITH_ROOM_FOR_ONE_LETTER],
                         ids=["chrome", "a-browser-without-move-before",
                              "a-browser-that-keeps-nothing", "a-browser-with-no-room"])
def test_a_poll_with_a_new_step_leaves_a_note_as_far_as_it_was_typed(prepared: str,
                                                                     page: Page) -> None:
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.add_init_script(prepared)),
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.locator(THE_NOTE).press_sequentially(HALF_A_NOTE)),
            calling(lambda: _a_step_recorded_on(incident_id))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_timeline_has_lines(1),
            _the_note_says(HALF_A_NOTE),
            _the_keyboard_is_on(THE_NOTE)
        ))


@pytest.mark.component
def test_what_was_typed_in_a_note_can_be_undone_after_a_new_step(page: Page) -> None:
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.locator(THE_NOTE).press_sequentially(HALF_A_NOTE)),
            calling(lambda: _a_step_recorded_on(incident_id)),
            calling(lambda: _after_one_poll(page))
        ) \
        .when(
            lambda: _with_the_key(WHAT_UNDOES_TYPING, page)
        ) \
        .then(all_of(
            _the_timeline_has_lines(1),
            _the_note_says("")
        ))


@pytest.mark.component
def test_a_newer_incident_does_not_take_over_the_note_about_the_older_one(page: Page) -> None:
    an_older_incident = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.locator(THE_NOTE).press_sequentially(HALF_A_NOTE)),
            calling(_a_running_incident)
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_incident_shown_is_no_longer(an_older_incident),
            _the_note_says(""),
            _the_keyboard_is_on(THE_INCIDENT)
        ))


@pytest.mark.component
def test_a_note_a_newer_incident_interrupted_is_on_the_page_of_its_own_incident(
    page: Page
) -> None:
    an_older_incident = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.locator(THE_NOTE).press_sequentially(HALF_A_NOTE)),
            calling(_a_running_incident),
            calling(lambda: _after_one_poll(page))
        ) \
        .when(
            lambda: _having_followed(
                THE_LINK_TO_ANOTHER_OPEN_ONE.format(an_older_incident), page)
        ) \
        .then(
            _the_note_says(HALF_A_NOTE)
        )


@pytest.mark.component
def test_a_note_a_newer_incident_interrupted_is_back_once_that_one_has_ended(
    page: Page
) -> None:
    an_older_incident = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.locator(THE_NOTE).press_sequentially(HALF_A_NOTE)),
            calling(_a_running_incident),
            calling(lambda: _after_one_poll(page)),
            calling(lambda: _it_ends(_the_incident_shown_on(page)))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_incident_shown_is(an_older_incident),
            _the_note_says(HALF_A_NOTE)
        ))


@pytest.mark.component
def test_what_a_note_says_about_one_incident_is_not_said_about_another(page: Page) -> None:
    # Both are kept, each under its own incident.
    an_older_incident = _a_running_incident()
    a_newer_incident = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(AN_INCIDENTS_PAGE.format(an_older_incident))),
            calling(lambda: page.locator(THE_NOTE).press_sequentially(HALF_A_NOTE)),
            calling(lambda: page.goto(AN_INCIDENTS_PAGE.format(a_newer_incident))),
            calling(lambda: page.locator(THE_NOTE).press_sequentially(THE_REST_OF_IT))
        ) \
        .when(
            lambda: _opened(AN_INCIDENTS_PAGE.format(an_older_incident), page)
        ) \
        .then(
            _the_note_says(HALF_A_NOTE)
        )


@pytest.mark.component
def test_a_reloaded_page_has_the_note_as_it_was_left(page_from_a_port: Page) -> None:
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page_from_a_port.goto(THE_FRONT_PAGE)),
            calling(lambda: page_from_a_port.locator(THE_NOTE).press_sequentially(HALF_A_NOTE))
        ) \
        .when(
            lambda: _reloaded(page_from_a_port)
        ) \
        .then(
            _the_note_says(HALF_A_NOTE)
        )


@pytest.mark.component
@pytest.mark.parametrize("typed_since", [HALF_A_NOTE + THE_REST_OF_IT, NOTHING_TYPED],
                         ids=["typed-on", "emptied"])
def test_going_back_shows_the_note_as_it_was_left_on_its_own_page(
    typed_since: str,
    page_from_a_port: Page
) -> None:
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page_from_a_port.goto(THE_FRONT_PAGE)),
            calling(lambda: page_from_a_port.locator(THE_NOTE).press_sequentially(HALF_A_NOTE)),
            calling(lambda: page_from_a_port.goto(AN_INCIDENTS_PAGE.format(incident_id))),
            calling(lambda: page_from_a_port.locator(THE_NOTE).fill(typed_since))
        ) \
        .when(
            lambda: _having_gone_back(page_from_a_port)
        ) \
        .then(
            _the_note_says(typed_since)
        )


@pytest.mark.component
def test_going_back_to_a_page_that_shows_a_newer_incident_now_leaves_its_note_empty(
    page: Page
) -> None:
    # A browser fills a note in by where it stands on the page, whichever
    # incident's it is.
    an_older_incident = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.locator(THE_NOTE).press_sequentially(HALF_A_NOTE)),
            calling(lambda: page.goto(THE_HISTORY)),
            calling(_a_running_incident)
        ) \
        .when(
            lambda: _having_gone_back(page)
        ) \
        .then(all_of(
            _the_incident_shown_is_no_longer(an_older_incident),
            _the_note_says(NOTHING_TYPED)
        ))


@pytest.mark.component
@pytest.mark.parametrize("typed_since", [HALF_A_NOTE + THE_REST_OF_IT, NOTHING_TYPED],
                         ids=["typed-on", "emptied"])
def test_a_page_shown_again_as_it_was_left_has_the_note_typed_since(typed_since: str,
                                                                    page: Page) -> None:
    # A browser may keep the page it leaves whole. Whether it does is up to the
    # browser, so a page as it was left earlier is made here.
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.locator(THE_NOTE).press_sequentially(HALF_A_NOTE)),
            calling(lambda: page.locator(THE_NOTE).fill(typed_since)),
            calling(lambda: page.locator(THE_NOTE).evaluate(
                "(note, words) => { note.value = words; }", HALF_A_NOTE))
        ) \
        .when(
            lambda: _shown_again(page)
        ) \
        .then(
            _the_note_says(typed_since)
        )


@pytest.mark.component
def test_a_note_emptied_again_stays_empty_after_a_new_step(page: Page) -> None:
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.locator(THE_NOTE).press_sequentially(HALF_A_NOTE)),
            calling(lambda: page.locator(THE_NOTE).fill(NOTHING_TYPED)),
            calling(lambda: _a_step_recorded_on(incident_id))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_timeline_has_lines(1),
            _the_note_says(NOTHING_TYPED)
        ))


@pytest.mark.component
def test_a_new_step_leaves_the_cursor_where_it_was_in_a_note(page: Page) -> None:
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.locator(THE_NOTE).press_sequentially(THE_REST_OF_IT)),
            calling(lambda: _with_the_key("Home", page)),
            calling(lambda: _a_step_recorded_on(incident_id)),
            calling(lambda: _after_one_poll(page))
        ) \
        .when(
            lambda: _having_typed(HALF_A_NOTE, page)
        ) \
        .then(all_of(
            _the_timeline_has_lines(1),
            _the_note_says(HALF_A_NOTE + THE_REST_OF_IT)
        ))


@pytest.mark.component
def test_withdrawing_with_the_keyboard_leaves_it_on_the_heading(page: Page) -> None:
    # The button goes with the incident it stopped. From nowhere, the next Tab
    # starts the page over.
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.get_by_role("button", name=WITHDRAW).focus())
        ) \
        .when(
            lambda: _after_the_key("Enter", page)
        ) \
        .then(all_of(
            _it_says(THE_STATUS, IncidentStatus.WITHDRAWN),
            _the_keyboard_is_on(THE_INCIDENT)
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
def test_a_page_counts_at_the_speed_of_argus_clock(page: Page,
                                                   argus_clock: _ArgusClock) -> None:
    # A demo runs its stack ten times faster than the reader's clock, and is
    # soon hours ahead of it. Counted on the reader's, the timer stood at 0:00
    # and a run that had stopped was never said to have.
    a_minute_ago = A_MOMENT_ON_ARGUS_CLOCK - timedelta(minutes=1)
    twenty_five_seconds_ago = A_MOMENT_ON_ARGUS_CLOCK - timedelta(seconds=25)
    incident_id = _a_running_incident(opened_at=a_minute_ago)
    _a_step_recorded_on(incident_id, at=twenty_five_seconds_ago)

    Scenario() \
        .given(
            calling(lambda: argus_clock.runs_at(TEN_TIMES_AS_FAST)),
            calling(lambda: page.goto(THE_FRONT_PAGE))
        ) \
        .when(
            lambda: _after(ONE_SECOND, page)
        ) \
        .then(all_of(
            _it_says(THE_TIMER, "1:10"),
            _it_says(HOW_LONG_AGO_THE_LAST_STEP_WAS, "last step 35 s ago")
        ))


@pytest.mark.component
@pytest.mark.usefixtures("argus_clock")
def test_a_page_counts_an_incident_open_for_hours_in_hours(page: Page) -> None:
    two_hours_ago = A_MOMENT_ON_ARGUS_CLOCK - timedelta(hours=2, minutes=5, seconds=6)
    _a_running_incident(opened_at=two_hours_ago)

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE))
        ) \
        .when(
            lambda: _after(ONE_SECOND, page)
        ) \
        .then(
            _it_says(THE_TIMER, "2:05:07")
        )


@pytest.mark.component
def test_the_timer_of_an_incident_that_is_over_stays_selected(page: Page) -> None:
    # It says the same for good. Written again all the same, every second or
    # after a redraw, it could be selected for no longer than that.
    it_ended = utc_now()
    incident_id = _a_running_incident(opened_at=it_ended - timedelta(minutes=1, seconds=5))
    _it_ends(incident_id, at=it_ended)

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: _having_selected(THE_TIMER, page)),
            calling(lambda: _a_step_recorded_on(incident_id))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_timeline_has_lines(1),
            _the_words_selected_are("1:05")
        ))


@pytest.mark.component
def test_a_poll_with_nothing_new_still_tells_the_page_the_time(page: Page,
                                                               argus_clock: _ArgusClock) -> None:
    # A page whose own clock stopped for a while - a laptop closed and opened
    # again - is right from the next answer on, and most answers change nothing.
    _a_running_incident(opened_at=A_MOMENT_ON_ARGUS_CLOCK - timedelta(minutes=1))

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: argus_clock.moves_on(timedelta(minutes=5))),
            calling(lambda: _after_one_poll(page))
        ) \
        .when(
            lambda: _after(ONE_SECOND, page)
        ) \
        .then(
            _it_says(THE_TIMER, "6:01")
        )


@pytest.mark.component
@pytest.mark.usefixtures("argus_clock")
@pytest.mark.parametrize("address", [THE_FRONT_PAGE, AN_INCIDENTS_PAGE, THE_HISTORY],
                         ids=["front-page", "incident-page", "history"])
def test_a_server_that_stops_answering_is_said_on_the_page(address: str,
                                                           page: Page,
                                                           server: _TheServer) -> None:
    # Since when, on Argus's clock: every other time on the page is.
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(address.format(incident_id))),
            calling(server.stops_answering)
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(
            _it_says(THE_CONNECTION_LINE,
                     "This page has not been able to update since "
                     f"{A_MOMENT_ON_ARGUS_CLOCK:%H:%M:%S} UTC. What it shows may be out of date.")
        )


@pytest.mark.component
@pytest.mark.usefixtures("argus_clock")
@pytest.mark.parametrize(("lost", "reason"), [
    (_it_is_not_there_any_more, "no incident {}"),
    (_it_cannot_be_read_any_more, "the record of incident {} cannot be read")
], ids=["not-there-any-more", "not-readable-any-more"])
def test_an_open_page_says_why_argus_can_no_longer_show_it(lost: Callable[[str], None],
                                                           reason: str,
                                                           page: Page) -> None:
    # A tab left open from the last demo, say. Said as no answer, it sends
    # somebody looking for a connection that works.
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(AN_INCIDENTS_PAGE.format(incident_id))),
            calling(lambda: lost(incident_id))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(
            _it_says(THE_CONNECTION_LINE,
                     f"Argus can no longer show this: {reason.format(incident_id)}. "
                     f"What is shown is from {A_MOMENT_ON_ARGUS_CLOCK:%H:%M:%S} UTC.")
        )


@pytest.mark.component
@pytest.mark.parametrize("answer", ["{}", "Internal Server Error"],
                         ids=["none-given", "a-failure-nobody-foresaw"])
def test_a_poll_refused_with_no_reason_is_said_as_one_not_answered(answer: str,
                                                                   page: Page,
                                                                   server: _TheServer) -> None:
    # It may be over in a moment, so it is not said to be something Argus can no
    # longer show.
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: server.refuses_a_poll_with(answer))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(
            _it_is_said_to_be_out_of_date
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
            lambda: _after_pressing(WITHDRAW, page)
        ) \
        .then(
            _it_says(THE_REFUSAL_LINE, f"Not done: incident {incident_id} has already ended.")
        )


@pytest.mark.component
@pytest.mark.parametrize("window", [HALF_A_SCREEN, A_NARROW_WINDOW],
                         ids=["half-a-screen", "a-narrow-window"])
@pytest.mark.parametrize("address", [THE_FRONT_PAGE, AN_INCIDENTS_PAGE],
                         ids=["front-page", "incident-page"])
def test_a_page_is_no_wider_than_its_window(address: str,
                                            window: ViewportSize,
                                            page: Page) -> None:
    # Its tables are wider than that, and scroll in frames of their own.
    incident_id = an_incident_with_every_table()

    Scenario() \
        .given(
            calling(lambda: page.set_viewport_size(window))
        ) \
        .when(
            lambda: _opened(address.format(incident_id), page)
        ) \
        .then(
            _nothing_is_past_the_right_edge
        )


@pytest.mark.component
@pytest.mark.parametrize("window", [AT_200_PERCENT, AT_400_PERCENT],
                         ids=["at-200-percent", "at-400-percent"])
@pytest.mark.parametrize("address", [THE_FRONT_PAGE, AN_INCIDENTS_PAGE],
                         ids=["front-page", "incident-page"])
def test_nothing_is_pinned_in_a_low_window(address: str,
                                           window: ViewportSize,
                                           page: Page) -> None:
    # The masthead and the header line stay on screen in any other. In one this
    # low they covered most of it, or all, and what the keyboard reached too.
    incident_id = an_incident_with_every_table()

    Scenario() \
        .given(
            calling(lambda: page.set_viewport_size(window)),
            calling(lambda: page.goto(address.format(incident_id)))
        ) \
        .when(
            lambda: _scrolled_to(FAR_DOWN_THE_PAGE, page)
        ) \
        .then(all_of(
            _it_has_scrolled_away("header"),
            _it_has_scrolled_away(".alert"),
            _every_stop_of_the_tab_key_is_in_sight
        ))


@pytest.mark.component
@pytest.mark.parametrize("address", [THE_FRONT_PAGE, AN_INCIDENTS_PAGE],
                         ids=["front-page", "incident-page"])
def test_the_last_link_can_be_scrolled_clear_of_what_is_said_to_have_gone_wrong(
    address: str, page: Page, server: _TheServer
) -> None:
    # Both lines, since a server that has died fails the next press as well as
    # every poll.
    incident_id = an_incident_with_every_table()

    Scenario() \
        .given(
            calling(lambda: page.goto(address.format(incident_id))),
            calling(server.stops_answering),
            calling(lambda: _after_one_poll(page)),
            calling(lambda: _after_pressing(WITHDRAW, page))
        ) \
        .when(
            lambda: _scrolled_to(THE_END_OF_THE_PAGE, page)
        ) \
        .then(all_of(
            _it_is_said_to_be_out_of_date,
            _it_says(THE_REFUSAL_LINE, NOT_CONFIRMED),
            _the_last_link_is_clear_of_the_notices
        ))


@pytest.mark.component
def test_what_the_keyboard_reaches_is_in_sight_while_something_is_said_to_have_gone_wrong(
    page: Page, server: _TheServer
) -> None:
    for _incident in range(MORE_THAN_A_WINDOW_HOLDS):
        _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.set_viewport_size(A_PHONE)),
            calling(lambda: page.goto(THE_HISTORY)),
            calling(server.stops_answering)
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _it_is_said_to_be_out_of_date,
            _every_stop_of_the_tab_key_is_in_sight
        ))


@pytest.mark.component
def test_a_press_that_worked_is_shown_without_waiting_for_a_poll(page: Page) -> None:
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE))
        ) \
        .when(
            lambda: _after_pressing(WITHDRAW, page)
        ) \
        .then(all_of(
            _it_says(THE_STATUS, IncidentStatus.WITHDRAWN),
            _there_is_no_button(WITHDRAW)
        ))


@pytest.mark.component
def test_a_press_that_worked_cannot_be_repeated(page: Page, server: _TheServer) -> None:
    # Pressed again it is refused, as an incident that has already ended, which
    # reads as though the first press had failed.
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: server.stops_answering([A_POLL])),
            calling(lambda: _after_pressing(WITHDRAW, page))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(
            _the_button_is_off(WITHDRAW)
        )


@pytest.mark.component
def test_a_press_nobody_confirmed_is_said_to_be_one_until_the_page_knows(
    page: Page, server: _TheServer
) -> None:
    # It never arrived, so the incident goes on and nothing answers it.
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: server.stops_answering([A_PRESS])),
            calling(lambda: _after_pressing(WITHDRAW, page))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(
            _it_says(THE_REFUSAL_LINE, NOT_CONFIRMED)
        )


@pytest.mark.component
def test_a_press_nobody_confirmed_is_answered_by_the_incident_having_ended(
    page: Page, server: _TheServer
) -> None:
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: server.loses_its_answer_to(A_PRESS)),
            calling(lambda: _after_pressing(WITHDRAW, page))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _it_says(THE_STATUS, IncidentStatus.WITHDRAWN),
            _it_says(THE_REFUSAL_LINE, "")
        ))


@pytest.mark.component
def test_a_press_the_page_has_already_shown_is_not_said_to_be_unconfirmed(
    page: Page, server: _TheServer
) -> None:
    # The answer to a press may be longer coming than a poll is, and be lost
    # then. No later redraw would take the words away: nothing changes any more.
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: server.holds_its_answer_to(A_PRESS)),
            calling(lambda: _having_pressed(WITHDRAW, page)),
            calling(lambda: _after_one_poll(page)),
            calling(server.loses_the_answers_it_held)
        ) \
        .when(
            lambda: _once_dealt_with(A_PRESS, page)
        ) \
        .then(all_of(
            _it_says(THE_STATUS, IncidentStatus.WITHDRAWN),
            _it_says(THE_REFUSAL_LINE, "")
        ))


@pytest.mark.component
def test_a_press_nobody_confirmed_on_a_page_that_no_longer_asks_says_to_reload_it(
    page: Page, server: _TheServer
) -> None:
    # Nothing on it changes by itself any more, so its status would never say.
    incident_id = _an_incident_escalated(ago=LONG_AGO)

    Scenario() \
        .given(
            calling(lambda: page.goto(AN_INCIDENTS_PAGE.format(incident_id))),
            calling(lambda: server.loses_its_answer_to(A_PRESS))
        ) \
        .when(
            lambda: _after_pressing(RESOLVED, page)
        ) \
        .then(
            _it_says(THE_REFUSAL_LINE, NOT_CONFIRMED_WHERE_NOTHING_WILL_CHANGE)
        )


@pytest.mark.component
def test_a_press_nobody_confirmed_names_its_incident_once_the_page_shows_another(
    page: Page, server: _TheServer
) -> None:
    # The status on the page is the other incident's now, and says nothing of it.
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: server.holds_its_answer_to(A_PRESS)),
            calling(lambda: _having_pressed(WITHDRAW, page)),
            calling(_a_running_incident),
            calling(lambda: _after_one_poll(page)),
            calling(server.loses_the_answers_it_held)
        ) \
        .when(
            lambda: _once_dealt_with(A_PRESS, page)
        ) \
        .then(all_of(
            _the_incident_shown_is_no_longer(incident_id),
            _it_says(THE_REFUSAL_LINE,
                     NOT_CONFIRMED_FOR_ANOTHER_INCIDENT.format(incident_id[:8]))
        ))


@pytest.mark.component
def test_an_answer_that_is_not_argus_s_leaves_the_incident_on_the_page(
    page: Page, server: _TheServer
) -> None:
    # Taken for the incident, it would stand in its place for good: the asking
    # goes with what an answer replaces.
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: server.is_behind(A_SIGN_IN_PAGE))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _it_says(THE_INCIDENT, f"{DONT_CARE_ALERT.alert_name} on {DONT_CARE_ALERT.service}"),
            _it_is_said_to_be_out_of_date
        ))


@pytest.mark.component
def test_a_page_goes_on_once_argus_answers_it_again(page: Page, server: _TheServer) -> None:
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: server.is_behind(A_SIGN_IN_PAGE)),
            calling(lambda: _after_one_poll(page)),
            calling(server.is_reached_again)
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(
            _it_says(THE_CONNECTION_LINE, "")
        )


@pytest.mark.component
def test_a_press_answered_by_something_else_is_said_to_be_unconfirmed(page: Page,
                                                                      server: _TheServer) -> None:
    # A success like any other to go by its status, and nothing was done: the
    # button has to be there to press again.
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: server.is_behind(A_SIGN_IN_PAGE))
        ) \
        .when(
            lambda: _after_pressing(WITHDRAW, page)
        ) \
        .then(all_of(
            _it_says(THE_REFUSAL_LINE, NOT_CONFIRMED),
            _the_button_is_on(WITHDRAW)
        ))


@pytest.mark.component
def test_a_poll_with_a_new_step_leaves_a_linked_row_marked(page: Page) -> None:
    # Marked by the browser, as what the address leads to: a row put there in
    # its place, the same to the letter, is not.
    incident_id = an_incident_with_every_table()
    lines_as_it_opened = 4

    Scenario() \
        .given(
            calling(lambda: page.goto(f"/incidents/{incident_id}#{A_ROW_OF_THE_METRICS}")),
            calling(lambda: _a_step_recorded_on(incident_id))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_timeline_has_lines(lines_as_it_opened + 1),
            _the_row_marked_is(A_ROW_OF_THE_METRICS)
        ))


@pytest.mark.component
@pytest.mark.parametrize("refusal", [
    '{}',
    'null',
    '{"detail": [{"type": "missing", "loc": ["body", "note"], "msg": "Field required"}]}'
], ids=["none-given", "nothing-at-all", "the-framework-s-own"])
def test_a_refusal_whose_reason_is_not_in_words_is_said_to_give_none(refusal: str,
                                                                     page: Page,
                                                                     server: _TheServer) -> None:
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: server.refuses_a_press_with(refusal))
        ) \
        .when(
            lambda: _after_pressing(WITHDRAW, page)
        ) \
        .then(
            _it_says(THE_REFUSAL_LINE, "Not done: it was refused, with no reason given.")
        )


@pytest.mark.component
@pytest.mark.parametrize(("alerted_at", "said"), [
    (AN_EVENING, "(21:30:13 local)"),
    (PAST_MIDNIGHT_IN_ISRAEL, "(Dec 25, 00:30:13 local)")
], ids=["the-same-day", "the-next-day"])
def test_a_local_time_says_its_day_where_it_is_not_the_utc_one(alerted_at: datetime,
                                                               said: str,
                                                               page_in_israel: Page) -> None:
    incident_id = an_incident_with_every_table(alerted_at=alerted_at)

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: _opened(A_POSTMORTEM.format(incident_id), page_in_israel)
        ) \
        .then(
            _it_says(THE_LOCAL_TIME_IN_THE_HEAD, said)
        )


@pytest.mark.component
def test_a_local_span_says_the_day_it_ended_on_where_it_began_on_another(
    page_in_israel: Page
) -> None:
    incident_id = an_incident_with_every_table(broken=(AN_EVENING, PAST_MIDNIGHT_IN_ISRAEL))

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: _opened(A_POSTMORTEM.format(incident_id), page_in_israel)
        ) \
        .then(
            _it_says(THE_LOCAL_TIME_IN_THE_HEAD, "(21:30:13 to Dec 25, 00:30:13 local)")
        )


@pytest.mark.component
def test_the_story_of_an_incident_that_is_over_opens_at_its_first_line(page: Page) -> None:
    # Nothing in it is happening now, and its reader has seen none of it yet.
    incident_id = _a_running_incident()
    _many_steps_recorded_on(incident_id)
    _it_ends(incident_id)

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: _opened(AN_INCIDENTS_PAGE.format(incident_id), page)
        ) \
        .then(
            _it_is_in_view(THE_FIRST_LINE)
        )


@pytest.mark.component
def test_the_story_of_an_incident_argus_is_finishing_up_opens_at_its_newest_line(
    page: Page
) -> None:
    incident_id = an_incident_waiting_for_a_worker()
    _many_steps_recorded_on(incident_id)
    _it_ends(incident_id)

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: _opened(AN_INCIDENTS_PAGE.format(incident_id), page)
        ) \
        .then(
            _it_is_in_view(THE_NEWEST_LINE)
        )


@pytest.mark.component
def test_a_page_left_open_as_its_incident_ends_stays_at_the_newest_line(page: Page) -> None:
    incident_id = _a_running_incident()
    _many_steps_recorded_on(incident_id)

    Scenario() \
        .given(
            calling(lambda: page.goto(AN_INCIDENTS_PAGE.format(incident_id))),
            calling(lambda: _it_ends(incident_id))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _it_says(THE_STATUS, IncidentStatus.MITIGATED),
            _it_is_in_view(THE_NEWEST_LINE)
        ))


@pytest.mark.component
def test_a_page_reloaded_at_the_address_of_a_row_has_that_row_in_view(
    page_from_a_port: Page
) -> None:
    # The browser puts a reloaded page back where it was, rather than at the row.
    incident_id = _a_running_incident()
    the_minutes_read = _many_minutes_of_logs_read_on(incident_id)
    the_row = f"log-at-{the_minutes_read[len(the_minutes_read) // 2]:%Y-%m-%dT%H:%M}"

    Scenario() \
        .given(
            calling(lambda: page_from_a_port.goto(
                f"{AN_INCIDENTS_PAGE.format(incident_id)}#{the_row}"))
        ) \
        .when(
            lambda: _reloaded(page_from_a_port)
        ) \
        .then(
            _it_is_in_view(f"[id='{the_row}']")
        )


@pytest.mark.component
def test_a_newer_incident_opens_at_its_newest_rows_on_a_page_opened_at_a_row(page: Page) -> None:
    # It read the same minutes, so it has the row the address names. That row was
    # asked for in the older one.
    an_older_incident = _a_running_incident()
    the_minutes_read = _many_minutes_of_logs_read_on(an_older_incident)

    Scenario() \
        .given(
            calling(lambda: page.goto(f"/#log-at-{the_minutes_read[0]:%Y-%m-%dT%H:%M}")),
            calling(lambda: _many_minutes_of_logs_read_on(_a_running_incident()))
        ) \
        .when(
            lambda: _after_one_poll(page)
        ) \
        .then(all_of(
            _the_incident_shown_is_no_longer(an_older_incident),
            _it_is_at_its_newest_row(THE_LOGS)
        ))


@pytest.mark.component
@pytest.mark.parametrize("said", [
    lambda incident_id: PersonWrote(incident_id=incident_id,
                                    message=DONT_CARE_MESSAGE,
                                    person_id="dont-care-id", text=A_SENTENCE_IN_HEBREW),
    lambda incident_id: QuestionAnswered(incident_id=incident_id,
                                         message=DONT_CARE_MESSAGE,
                                         answer=A_SENTENCE_IN_HEBREW),
    lambda incident_id: _a_report_of(incident_id, note=A_SENTENCE_IN_HEBREW)
], ids=["a-message", "an-answer", "the-note-on-an-ending"])
def test_a_sentence_in_hebrew_reads_from_the_right_in_the_story(
    said: Callable[[str], IncidentEvent], page: Page
) -> None:
    # Laid out left to right, as the page is, the English word in it swaps its halves.
    incident_id = _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: _recorded(said(incident_id)))
        ) \
        .when(
            lambda: _opened(AN_INCIDENTS_PAGE.format(incident_id), page)
        ) \
        .then(
            _it_reads_from_the_right(A_SENTENCE_IN_HEBREW, inside=THE_STORY)
        )


@pytest.mark.component
def test_a_sentence_in_hebrew_reads_from_the_right_in_the_postmortem(page: Page) -> None:
    incident_id = an_incident_with_every_table()

    Scenario() \
        .given(
            calling(lambda: _recorded(_a_report_of(incident_id, note=A_SENTENCE_IN_HEBREW)))
        ) \
        .when(
            lambda: _opened(A_POSTMORTEM.format(incident_id), page)
        ) \
        .then(
            _it_reads_from_the_right(A_SENTENCE_IN_HEBREW, inside=WHO_RESOLVED_IT)
        )


@pytest.mark.component
@pytest.mark.parametrize(("typed", "expected"), [
    (A_SENTENCE_IN_HEBREW, RIGHT_TO_LEFT),
    (HALF_A_NOTE, LEFT_TO_RIGHT)
], ids=["hebrew", "english"])
def test_a_note_is_typed_in_its_own_direction(typed: str, expected: str, page: Page) -> None:
    _a_running_incident()

    Scenario() \
        .given(
            calling(lambda: page.goto(THE_FRONT_PAGE)),
            calling(lambda: page.locator(THE_NOTE).focus())
        ) \
        .when(
            lambda: _having_typed(typed, page)
        ) \
        .then(
            _the_note_is_typed(expected)
        )


def _a_report_of(incident_id: str, *, note: str) -> StatusChanged:
    return StatusChanged(incident_id=incident_id, to_status=IncidentStatus.RESOLVED,
                         reported=Report(by=DONT_CARE_WORDS, channel=ReportChannel.ARGUS_UI,
                                         note=note))


def _recorded(event: IncidentEvent) -> None:
    with connect_from_env() as conn:
        events.record(conn, event)


def _a_running_incident(*, opened_at: datetime | None = None) -> str:
    with connect_from_env() as conn:
        return incidents.create(conn, DONT_CARE_ALERT, at=opened_at or utc_now())


def _a_step_recorded_on(incident_id: str,
                        *,
                        at: datetime | None = None,
                        onset: str = DONT_CARE_ONSET) -> None:
    with connect_from_env() as conn:
        events.record(conn, OnsetDetected(incident_id=incident_id, at=at or utc_now(),
                                          onset=onset))


def _many_steps_recorded_on(incident_id: str) -> None:
    for _step in range(MORE_THAN_A_TABLE_SHOWS_AT_ONCE):
        _a_step_recorded_on(incident_id)


def _many_minutes_of_logs_read_on(incident_id: str) -> list[datetime]:
    """The minutes there is a line for, one each."""
    minutes = [SOME_MINUTE + timedelta(minutes=each)
               for each in range(MORE_THAN_A_TABLE_SHOWS_AT_ONCE)]

    with connect_from_env() as conn:
        events.record(conn, LogsRetrieved(
            incident_id=incident_id, window_start=to_iso(minutes[0]),
            window_end=to_iso(minutes[-1]),
            entries=[DatedEntry(at=minute, text=f"ERROR {DONT_CARE_WORDS}")
                     for minute in minutes]))

    return minutes


def _another_line_read_on(incident_id: str) -> None:
    window = to_iso(THE_MINUTE_AFTER)

    with connect_from_env() as conn:
        events.record(conn, LogsRetrieved(incident_id=incident_id, window_start=window,
                                          window_end=window,
                                          entries=[DatedEntry(at=THE_MINUTE_AFTER,
                                                              text="ERROR some other line")]))


def _an_incident_escalated(*, ago: timedelta) -> str:
    then = utc_now() - ago
    incident_id = _a_running_incident(opened_at=then)

    with connect_from_env() as conn:
        incidents.transition(conn, incident_id, IncidentStatus.ESCALATED, at=then)

    return incident_id


def _it_ends(incident_id: str, *, at: datetime | None = None) -> None:
    with connect_from_env() as conn:
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATED,
                             at=at or utc_now())


def _say_yes(question: Dialog) -> None:
    question.accept()


def _opened(address: str, page: Page) -> Page:
    page.goto(address)

    return page


def _reloaded(page: Page) -> Page:
    page.reload()

    return page


def _having_gone_back(page: Page) -> Page:
    page.go_back()

    return page


def _shown_again(page: Page) -> Page:
    page.evaluate(
        "() => { dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true})); }")

    return page


def _having_followed(link: str, page: Page) -> Page:
    page.locator(link).click()
    page.wait_for_url(AN_INCIDENTS_PAGE.format("*"))

    return page


def _having_typed(words: str, page: Page) -> Page:
    page.keyboard.type(words)

    return page


def _the_incident_shown_on(page: Page) -> str:
    return page.locator("[data-live-incident]").get_attribute("data-live-incident") or ""


def _scrolled_to(down: int, page: Page) -> Page:
    page.evaluate("down => window.scrollTo(0, down)", down)

    return page


def _scrolled_across(table: str, across: int, page: Page) -> None:
    page.get_by_role("region", name=table).evaluate(
        "(frame, across) => { frame.scrollLeft = across; }", across)


def _having_selected(element: str, page: Page) -> None:
    page.locator(element).evaluate(
        "element => { getSelection().selectAllChildren(element); }")


def _holding_down(button: str, page: Page) -> None:
    page.get_by_role("button", name=button).hover()
    page.mouse.down()


def _having_let_go(page: Page) -> Page:
    page.mouse.up()

    return page


def _with_the_key(key: str, page: Page) -> Page:
    page.keyboard.press(key)

    return page


def _after(how_long: timedelta, page: Page) -> Page:
    """The page once its own clock has moved on by so much."""
    page.clock.run_for(how_long // timedelta(milliseconds=1))

    return page


def _after_one_poll(page: Page) -> Page:
    """The page once it has asked again, dealt with what came back and settled."""
    _noting_what_is_dealt_with(A_POLL, page)
    _after(LONG_ENOUGH_FOR_ONE_POLL, page)
    _once_dealt_with(A_POLL, page)

    return _after(LONG_ENOUGH_FOR_A_REDRAW_TO_SETTLE, page)


def _noting_what_is_dealt_with(asked: str, page: Page) -> None:
    """Has the page note when it has dealt with what comes of its next poll, or
    of its next press."""
    page.evaluate("""asked => {
        window.dealtWith = {...window.dealtWith, [asked]: false};
        document.addEventListener('htmx:beforeRequest', event => {
            if (event.detail.requestConfig.verb !== asked) { return; }

            event.detail.xhr.addEventListener(
                'loadend', () => { window.dealtWith[asked] = true; });
        });
    }""", asked.lower())


def _once_dealt_with(asked: str, page: Page) -> Page:
    page.wait_for_function("asked => window.dealtWith[asked]", arg=asked.lower(),
                           timeout=THE_LONGEST_A_POLL_TAKES // timedelta(milliseconds=1))

    return page


def _the_room_over_a_linked_row_is_noted(page: Page) -> None:
    page.evaluate(f"() => {{ window.noted = {THE_ROOM_OVER_A_LINKED_ROW}; }}")


def _after_pressing(button: str, page: Page) -> Page:
    _having_pressed(button, page)

    return _once_dealt_with(A_PRESS, page)


def _after_the_key(key: str, page: Page) -> Page:
    """The page once the key has pressed what has the focus, and that is answered."""
    _noting_what_is_dealt_with(A_PRESS, page)
    page.keyboard.press(key)

    return _once_dealt_with(A_PRESS, page)


def _having_pressed(button: str, page: Page) -> None:
    _noting_what_is_dealt_with(A_PRESS, page)
    page.get_by_role("button", name=button).click()


def _it_is_said_to_be_out_of_date(page: Page) -> bool:
    expect(page.locator(THE_CONNECTION_LINE)).to_contain_text(
        "This page has not been able to update since")

    return True


def _the_button_is_on(name: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        expect(page.get_by_role("button", name=name)).to_be_enabled()

        return True

    return assertion


def _there_is_no_button(name: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        expect(page.get_by_role("button", name=name)).to_have_count(0)

        return True

    return assertion


def _there_is_none_of(element: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        expect(page.locator(element)).to_have_count(0)

        return True

    return assertion


def _the_button_is_off(name: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        expect(page.get_by_role("button", name=name)).to_be_disabled()

        return True

    return assertion


def _the_focus_is_on(expected: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        expect(page.get_by_text(expected)).to_be_focused()

        return True

    return assertion


def _the_keyboard_is_on(expected: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        expect(page.locator(expected)).to_be_focused()

        return True

    return assertion


def _the_note_says(expected: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        expect(page.locator(THE_NOTE)).to_have_value(expected)

        return True

    return assertion


def _it_is_scrolled_across(table: str, expected: int) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        across = page.get_by_role("region", name=table).evaluate("frame => frame.scrollLeft")

        if across != expected:
            raise AssertionError(
                f"Expected [{table}] to be scrolled [{expected}] pixels across, got [{across}]."
            )

        return True

    return assertion


def _the_incident_shown_is(expected: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        expect(page.locator(".alert")).to_have_attribute("data-live-incident", expected)

        return True

    return assertion


def _the_incident_shown_is_no_longer(incident_id: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        expect(page.locator(".alert")).not_to_have_attribute("data-live-incident", incident_id)

        return True

    return assertion


def _the_tab_says(expected: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        expect(page).to_have_title(expected)

        return True

    return assertion


def _the_tab_names_the_incident_shown(page: Page) -> bool:
    expect(page).to_have_title(
        THE_TAB.format(IncidentStatus.ACKNOWLEDGED, _the_incident_shown_on(page)[:8]))

    return True


def _it_opened_with(title: str, expected: str) -> Assertion[Page]:
    def assertion(_page: Page) -> bool:
        if title != expected:
            raise AssertionError(f"Expected the tab to open as [{expected}], got [{title}].")

        return True

    return assertion


def _it_reads_from_the_right(sentence: str, inside: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        further_right = page.locator(inside).first.evaluate(
            HOW_FAR_RIGHT_IT_BEGINS, [sentence, WHERE_IT_BEGINS, WHERE_IT_ENDS])

        if further_right is None:
            raise AssertionError(f"Expected [{inside}] to say the sentence, it did not.")

        if further_right <= 0:
            raise AssertionError(f"Expected the sentence to begin to the right of where it "
                                 f"ends, it begins {-further_right} pixels to the left.")

        return True

    return assertion


def _the_note_is_typed(expected: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        direction = page.locator(THE_NOTE).evaluate(THE_DIRECTION_IT_IS_TYPED_IN)

        if direction != expected:
            raise AssertionError(f"Expected the note typed [{expected}], it is [{direction}].")

        return True

    return assertion


def _the_history_has_rows(expected: int) -> Assertion[Page]:
    """So that a redraw that never came is not taken for one that kept the focus."""
    def assertion(page: Page) -> bool:
        expect(page.locator(".incidents .incident")).to_have_count(expected)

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


def _it_is_in_view(element: str) -> Assertion[Page]:
    """In the window, and in the frame of the table it is a row of."""
    def assertion(page: Page) -> bool:
        expect(page.locator(element)).to_be_in_viewport()

        return True

    return assertion


def _it_is_at_its_newest_row(table: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        still_below = page.get_by_role("region", name=table).evaluate(
            "frame => Math.floor(frame.scrollHeight - frame.clientHeight - frame.scrollTop)")

        if still_below > 0:
            raise AssertionError(
                f"Expected [{table}] to be at its newest row, "
                f"[{still_below}] pixels of it are still below."
            )

        return True

    return assertion


def _the_logs_have_lines(expected: int) -> Assertion[Page]:
    """So that a redraw that never came is not taken for one that kept the words."""
    def assertion(page: Page) -> bool:
        expect(page.locator(".logs-table .log")).to_have_count(expected)

        return True

    return assertion


def _the_words_selected_are(expected: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        selected = page.evaluate("() => getSelection().toString()")

        if selected != expected:
            raise AssertionError(f"Expected [{expected}] to be selected, got [{selected}].")

        return True

    return assertion


def _the_row_marked_is(expected: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        expect(page.locator(THE_ROW_LINKED_TO)).to_have_id(expected)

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


def _nothing_is_past_the_right_edge(page: Page) -> bool:
    past = page.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth")

    if past > 0:
        raise AssertionError(
            f"Expected nothing past the right edge of the window, the page goes on for "
            f"[{past}] pixels."
        )

    return True


def _it_has_scrolled_away(element: str) -> Assertion[Page]:
    def assertion(page: Page) -> bool:
        ends_at = page.evaluate(
            "element => document.querySelector(element).getBoundingClientRect().bottom", element)

        if ends_at > 0:
            raise AssertionError(
                f"Expected [{element}] to have scrolled away with the page, it still "
                f"takes the window's first [{ends_at}] pixels."
            )

        return True

    return assertion


def _the_last_link_is_clear_of_the_notices(page: Page) -> bool:
    ends_at, covered_from = page.evaluate("""() => [
        [...document.querySelectorAll('main a')].pop().getBoundingClientRect().bottom,
        document.querySelector('.notices').getBoundingClientRect().top
    ]""")

    if ends_at > covered_from:
        raise AssertionError(
            f"Expected the last link to end above what is said at the foot of the window, "
            f"at [{covered_from}], it ends at [{ends_at}]."
        )

    return True


def _every_stop_of_the_tab_key_is_in_sight(page: Page) -> bool:
    """That each has some part in the window that nothing else is drawn over,
    from the first stop to the one after which the keyboard leaves the page."""
    page.evaluate("() => { window.scrollTo(0, 0); document.activeElement.blur(); }")
    stops, hidden = 0, []

    for _press in range(MORE_THAN_ENOUGH_PRESSES):
        page.keyboard.press("Tab")
        stop = page.evaluate(WHERE_THE_FOCUS_IS)

        if stop is None or stop["again"]:
            break

        stops += 1
        if not stop["seen"]:
            hidden.append(stop["said"])

    if not stops or hidden:
        raise AssertionError(
            f"Expected each of the [{stops}] stops of the Tab key in sight, "
            f"{hidden} are not."
        )

    return True


def _it_says(line: str, expected: str) -> Assertion[Page]:
    """Waits for the words, since a press is answered a moment after it."""
    def assertion(page: Page) -> bool:
        expect(page.locator(line)).to_have_text(expected)

        return True

    return assertion
