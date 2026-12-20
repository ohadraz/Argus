"""What a screen reader has to say a table by, and the keyboard to scroll it by.

Read a cell at a time, a table is told apart by its name and a cell by what
heads its column and its row - so each table is named by the heading above it,
and everything that heads says which way it heads. A table that scrolls does so
in a frame of its own, which is scrolled from the keyboard once it has the focus.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Final
from xml.etree.ElementTree import Element

import html5lib
import pytest
from argus_testkit import Assertion, Scenario, all_of
from core import to_iso, utc_now
from core.events import (
    ChangesRetrieved,
    FlagChangesRetrieved,
    LogsRetrieved,
    MetricsRetrieved,
)
from core.models import (
    ActionItem,
    ActionItemStatus,
    ActionItemType,
    Alert,
    ChangeEvent,
    ChangeKind,
    CitedChange,
    CitedEvidence,
    Detection,
    FlagChange,
    HypothesisConsidered,
    MetricBucket,
    PostmortemDocument,
    ResolutionStep,
    TimelineEntry,
)
from incident_record.repository import events, incidents, postmortems
from postgres import connect_from_env

from web_app_test.framework.reading import page_at

DONT_CARE_ALERT: Final = Alert(service="dont-care-service", alert_name="DontCareAlert")
DONT_CARE_WORDS: Final = "dont care"
SOME_MINUTE: Final = datetime(2026, 10, 11, 14, 11, tzinfo=UTC)
THE_MINUTE_AFTER: Final = SOME_MINUTE + timedelta(minutes=1)
SOME_REACH: Final = timedelta(minutes=5)
SOME_PROCESS_STARTED_AT: Final = 1_756_000_000.0
A_REPLACEMENT_STARTED_AT: Final = THE_MINUTE_AFTER.timestamp()

THE_FRONT_PAGE: Final = "/"
AN_INCIDENTS_PAGE: Final = "/incidents/{}"
A_POSTMORTEM: Final = "/incidents/{}/postmortem"

# One label for each of the postmortem's tables, so each has a row to head.
THE_LABELS_IT_CITES_BY: Final = ["A1", "C1", "M1", "T1", "P1", "L1", "D1", "S1", "R1", "U1",
                                 "Q1"]
THE_NUMBER_OF_AN_ACTION_ITEM: Final = "AI-1"

HEADINGS: Final = ("h1", "h2", "h3")
A_SCROLL_FRAME: Final = ".//*[@class='scroll']"
# What Argus did and the four kinds of evidence it read, in the order they are
# shown, which is the order the keyboard reaches them in.
THE_TABLES_THAT_SCROLL: Final = ["timeline", "metrics", "logs", "flags", "changes"]


@pytest.mark.component
@pytest.mark.parametrize("address, tables", [
    # What fired, what Argus did, and the four kinds of evidence it read.
    (THE_FRONT_PAGE, 6),
    (AN_INCIDENTS_PAGE, 5),
    (A_POSTMORTEM, len([*THE_LABELS_IT_CITES_BY, THE_NUMBER_OF_AN_ACTION_ITEM]))
], ids=["front-page", "incident-page", "postmortem"])
def test_every_table_is_named_and_every_heading_says_which_way_it_heads(address: str,
                                                                        tables: int) -> None:
    incident_id = _an_incident_with_every_table()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(all_of(
            _it_has_tables(tables),
            _every_table_is_named_by_the_heading_above_it,
            _every_heading_cell_has_words_and_a_scope
        ))


@pytest.mark.component
def test_a_row_of_the_postmortem_is_headed_by_what_it_is_cited_by() -> None:
    incident_id = _an_incident_with_every_table()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(A_POSTMORTEM.format(incident_id))
        ) \
        .then(
            _its_rows_are_headed_by({*THE_LABELS_IT_CITES_BY, THE_NUMBER_OF_AN_ACTION_ITEM})
        )


@pytest.mark.component
def test_a_minute_of_the_metrics_heads_its_row_and_says_where_a_process_restarted() -> None:
    incident_id = _an_incident_with_every_table()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(AN_INCIDENTS_PAGE.format(incident_id))
        ) \
        .then(
            _its_rows_are_headed_by({f"{SOME_MINUTE:%H:%M}", f"{THE_MINUTE_AFTER:%H:%M} restarted"})
        )


@pytest.mark.component
@pytest.mark.parametrize("address", [THE_FRONT_PAGE, AN_INCIDENTS_PAGE],
                         ids=["front-page", "incident-page"])
def test_every_table_that_scrolls_is_in_a_frame_the_keyboard_reaches(address: str) -> None:
    incident_id = _an_incident_with_every_table()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(address.format(incident_id))
        ) \
        .then(all_of(
            _its_scroll_frames_are(THE_TABLES_THAT_SCROLL),
            _every_scroll_frame_takes_the_focus,
            _every_scroll_frame_is_named_as_its_table_is
        ))


def _an_incident_with_every_table() -> str:
    """An incident that read one of everything, and a postmortem with a row in
    every table it can have."""
    opens, closes = (to_iso(SOME_MINUTE - SOME_REACH), to_iso(SOME_MINUTE + SOME_REACH))

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        for read in (
            MetricsRetrieved(incident_id=incident_id, window_start=opens, window_end=closes,
                             buckets=[_a_bucket(SOME_MINUTE, SOME_PROCESS_STARTED_AT),
                                      _a_bucket(THE_MINUTE_AFTER, A_REPLACEMENT_STARTED_AT)]),
            LogsRetrieved(incident_id=incident_id, window_start=opens, window_end=closes,
                          lines=[f"{to_iso(SOME_MINUTE)} ERROR {DONT_CARE_WORDS}"]),
            ChangesRetrieved(incident_id=incident_id, window_start=opens, window_end=closes,
                             changes=[]),
            FlagChangesRetrieved(incident_id=incident_id,
                                 changes=[FlagChange(flag="dont-care-flag", enabled=True,
                                                     occurred_at=to_iso(SOME_MINUTE))])
        ):
            events.record(conn, read)
        postmortems.record(conn, incident_id, _a_postmortem_with_every_table(), at=utc_now())

    return incident_id


def _a_bucket(minute: datetime, process_started_at: float) -> MetricBucket:
    return MetricBucket(bucket_id=to_iso(minute), error_rate=0.2, p50_ms=120, p95_ms=240,
                        p99_ms=420, request_volume=200, memory_used_bytes=440 * 1024**2,
                        process_start_time_seconds=process_started_at, cpu_used_cores=0.77,
                        cpu_limit_cores=3.0)


def _a_postmortem_with_every_table() -> PostmortemDocument:
    said, candidate, step, line, changed, logged, deployed, read, ran, used, measured = (
        THE_LABELS_IT_CITES_BY)

    return PostmortemDocument(
        root_cause=None,
        executive_summary=None,
        customer_loss_estimate=None,
        estimate_currency=None,
        engineer_minutes=None,
        responders=None,
        tokens_spent=None,
        assumptions=[],
        detection=Detection(alerted_at=SOME_MINUTE, rule=None, onset_at=None, gap=None,
                            said=_evidence(said)),
        hypotheses=[HypothesisConsidered(summary=DONT_CARE_WORDS, confidence=None,
                                         result=DONT_CARE_WORDS, label=candidate)],
        resolution=[ResolutionStep(at=SOME_MINUTE, action=DONT_CARE_WORDS, by=DONT_CARE_WORDS,
                                   has_a_way_back=True, outcome=DONT_CARE_WORDS, label=step)],
        timeline=[TimelineEntry(at=SOME_MINUTE, who=DONT_CARE_WORDS, text=DONT_CARE_WORDS,
                                label=line)],
        action_items=[ActionItem(number=THE_NUMBER_OF_AN_ACTION_ITEM, text=DONT_CARE_WORDS,
                                 type=ActionItemType.PREVENT, owner=None, tracking=None,
                                 status=ActionItemStatus.OPEN)],
        changes_read=[_a_change(changed)],
        log_messages_read=[_evidence(logged)],
        deployment_changes_read=[_evidence(deployed)],
        code_read=[_evidence(read)],
        as_it_ran_read=[_evidence(ran)],
        uses_outside_read=[_evidence(used)],
        cause_measured=[_evidence(measured)]
    )


def _evidence(label: str) -> CitedEvidence:
    return CitedEvidence(label=label, text=DONT_CARE_WORDS)


def _a_change(label: str) -> CitedChange:
    return CitedChange(label=label,
                       change=ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                                          occurred_at=to_iso(SOME_MINUTE),
                                          reference=DONT_CARE_WORDS, summary=DONT_CARE_WORDS),
                       short_reference=DONT_CARE_WORDS)


def _it_has_tables(expected: int) -> Assertion[str]:
    """So that a table missing from the page is not one nothing is said of."""
    def assertion(page: str) -> bool:
        found = len(_as_a_browser_builds(page).findall(".//table"))

        if found != expected:
            raise AssertionError(f"Expected {expected} tables on the page, got {found}.")

        return True

    return assertion


def _every_table_is_named_by_the_heading_above_it(page: str) -> bool:
    """By that heading and no other: an id said twice names by the first
    element that has it, whichever was meant."""
    document = _as_a_browser_builds(page)
    ids = Counter(element.get("id") for element in document.iter() if element.get("id"))
    above: Element | None = None
    misnamed = []

    for element in document.iter():
        if element.tag in HEADINGS:
            above = element
        elif element.tag == "table" and not _names(above, element):
            misnamed.append(element.get("class"))

    if misnamed:
        raise AssertionError(
            f"Expected every table to be named by the heading above it, {misnamed} are not."
        )

    if twice := [each for each, times in ids.items() if times > 1]:
        raise AssertionError(f"Expected every id on the page once, {twice} are there more often.")

    return True


def _names(heading: Element | None, table: Element) -> bool:
    if heading is None or not _words_of(heading):
        return False

    return heading.get("id") is not None and heading.get("id") == table.get("aria-labelledby")


def _every_heading_cell_has_words_and_a_scope(page: str) -> bool:
    cells = _as_a_browser_builds(page).findall(".//th")
    without = [_words_of(cell) for cell in cells if cell.get("scope") not in ("col", "row")]
    wordless = [cell for cell in cells if not _words_of(cell)]

    if without:
        raise AssertionError(
            f"Expected every heading cell to say whether it heads a column or a row, "
            f"{without} do not."
        )

    if wordless:
        raise AssertionError(
            f"Expected every heading cell to have words, {len(wordless)} have none."
        )

    return True


def _its_scroll_frames_are(expected: list[str]) -> Assertion[str]:
    """All of them and in this order, so that a frame missing from the page is
    not one nothing is said of."""
    def assertion(page: str) -> bool:
        found = [frame.get("data-scroll")
                 for frame in _as_a_browser_builds(page).findall(A_SCROLL_FRAME)]

        if found != expected:
            raise AssertionError(f"Expected the scroll frames {expected}, got {found}.")

        return True

    return assertion


def _every_scroll_frame_takes_the_focus(page: str) -> bool:
    """And is given it back: a redraw replaces the frame, and the focus returns
    to what has the same id."""
    out_of_reach = [frame.get("data-scroll")
                    for frame in _as_a_browser_builds(page).findall(A_SCROLL_FRAME)
                    if frame.get("tabindex") != "0" or not frame.get("id")]

    if out_of_reach:
        raise AssertionError(
            f"Expected every scroll frame to have a tabindex of 0 and an id, "
            f"{out_of_reach} do not."
        )

    return True


def _every_scroll_frame_is_named_as_its_table_is(page: str) -> bool:
    misnamed = [frame.get("data-scroll")
                for frame in _as_a_browser_builds(page).findall(A_SCROLL_FRAME)
                if frame.get("role") != "region" or not _shares_its_name(frame)]

    if misnamed:
        raise AssertionError(
            f"Expected every scroll frame to be a region named as its table is, "
            f"{misnamed} are not."
        )

    return True


def _shares_its_name(frame: Element) -> bool:
    names = {table.get("aria-labelledby") for table in frame.findall(".//table")}

    return names == {frame.get("aria-labelledby")} and None not in names


def _its_rows_are_headed_by(expected: set[str]) -> Assertion[str]:
    def assertion(page: str) -> bool:
        heading = {_words_of(cell)
                   for cell in _as_a_browser_builds(page).findall(".//tbody//th[@scope='row']")}

        if heading != expected:
            raise AssertionError(f"Expected rows headed by {expected}, got {heading}.")

        return True

    return assertion


def _words_of(element: Element) -> str:
    return " ".join("".join(element.itertext()).split())


def _as_a_browser_builds(page: str) -> Element:
    document: Element = html5lib.parse(page, namespaceHTMLElements=False)

    return document
