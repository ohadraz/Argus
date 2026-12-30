"""When a page that asks every two seconds redraws, and what it keeps when it does.

A polled page carries a version of what it says, and the page's script skips a
reply at the version already on screen. These hold the two halves of that: the
version stands still while nothing happens, and moves when something does. A
redraw that does come changes only what differs, and leaves alone what says it is
to be kept: the two controls, and each table of the evidence with the same rows.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Final

import pytest
from argus_testkit import Assertion, Scenario, all_of
from core import utc_now
from core.models import IncidentStatus
from evidence_contract import DatedEntry
from incident_events import LogsRetrieved, OnsetDetected
from incident_record.repository import events, incidents
from postgres import connect_from_env

from web_pages_test.framework.incidents import a_running_incident, an_incident_with_every_table
from web_pages_test.framework.reading import as_a_browser_builds, attribute_inside, page_at

DONT_CARE_ONSET = "2026-08-30T10:14Z"

DONT_CARE_WINDOW: Final = "2026-08-30T10:14Z"
AN_ENTRY_NOBODY_READ_YET: Final = DatedEntry(at=datetime(2026, 8, 30, 10, 14, tzinfo=UTC),
                                             text="ERROR some new line")

THE_HISTORY: Final = "/history"
WHAT_THE_HISTORY_POLLS: Final = "/history/list"
THE_FRONT_PAGE: Final = "/"
WHAT_THE_FRONT_PAGE_POLLS: Final = "/now"

# The `data-` attribute a polled page carries its version in.
THE_VERSION: Final = "version"

# Each table of the evidence an incident read, by its id.
THE_METRICS: Final = "metrics-table"
THE_LOGS: Final = "logs-table"
THE_FLAGS: Final = "flags-table"
THE_CHANGES: Final = "changes-table"
# What a redraw goes by: it leaves alone what carries the same as the answer does.
KEPT_AT: Final = "data-kept"
A_TABLE_THAT_IS_KEPT: Final = f".//table[@{KEPT_AT}]"

# Where on the page it is looked for.
THE_BODY: Final = ".//body"


@pytest.mark.component
def test_an_incident_nothing_happened_on_polls_back_the_version_its_page_opened_at() -> None:
    # The poll against the page rather than against another poll: it is the
    # page's version the first reply is compared with.
    incident_id = a_running_incident()

    Scenario() \
        .given(
            the_page_opened := page_at(f"/incidents/{incident_id}")
        ) \
        .when(
            lambda: page_at(f"/incidents/{incident_id}/walk")
        ) \
        .then(
            _it_is_at_the_version_of(the_page_opened)
        )


@pytest.mark.component
def test_an_incident_with_a_new_step_polls_back_a_new_version() -> None:
    incident_id = a_running_incident()
    the_page_opened = page_at(f"/incidents/{incident_id}")

    Scenario() \
        .given(
            _a_step_recorded_on(incident_id)
        ) \
        .when(
            lambda: page_at(f"/incidents/{incident_id}/walk")
        ) \
        .then(
            _it_has_moved_on_from(the_page_opened)
        )


@pytest.mark.component
def test_an_incident_whose_status_moved_polls_back_a_new_version() -> None:
    # The status alone, with no step recorded beside it: the two controls in
    # the header come and go by it.
    incident_id = a_running_incident()
    the_page_opened = page_at(f"/incidents/{incident_id}")

    Scenario() \
        .given(
            _the_status_moved_on(incident_id)
        ) \
        .when(
            lambda: page_at(f"/incidents/{incident_id}/walk")
        ) \
        .then(
            _it_has_moved_on_from(the_page_opened)
        )


@pytest.mark.component
def test_a_front_page_nothing_happened_on_polls_back_the_version_it_opened_at() -> None:
    a_running_incident()
    a_running_incident()

    Scenario() \
        .given(
            the_page_opened := page_at(THE_FRONT_PAGE)
        ) \
        .when(
            lambda: page_at(WHAT_THE_FRONT_PAGE_POLLS)
        ) \
        .then(
            _it_is_at_the_version_of(the_page_opened)
        )


@pytest.mark.component
def test_a_front_page_whose_other_open_incident_moved_on_polls_back_a_new_version() -> None:
    # Nothing happened on the incident it shows, and what it says of the other
    # one is out of date.
    another_incident = a_running_incident()
    a_running_incident()
    the_page_opened = page_at(THE_FRONT_PAGE)

    Scenario() \
        .given(
            _the_status_moved_on(another_incident)
        ) \
        .when(
            lambda: page_at(WHAT_THE_FRONT_PAGE_POLLS)
        ) \
        .then(
            _it_has_moved_on_from(the_page_opened)
        )


@pytest.mark.component
def test_a_history_nothing_was_added_to_polls_back_the_version_it_opened_at() -> None:
    a_running_incident()

    Scenario() \
        .given(
            the_page_opened := page_at(THE_HISTORY)
        ) \
        .when(
            lambda: page_at(WHAT_THE_HISTORY_POLLS)
        ) \
        .then(
            _it_is_at_the_version_of(the_page_opened)
        )


@pytest.mark.component
def test_a_history_with_a_new_incident_polls_back_a_new_version() -> None:
    a_running_incident()
    the_page_opened = page_at(THE_HISTORY)

    Scenario() \
        .given(
            a_running_incident()
        ) \
        .when(
            lambda: page_at(WHAT_THE_HISTORY_POLLS)
        ) \
        .then(
            _it_has_moved_on_from(the_page_opened)
        )


@pytest.mark.component
def test_a_history_whose_incident_changed_status_polls_back_a_new_version() -> None:
    incident_id = a_running_incident()
    the_page_opened = page_at(THE_HISTORY)

    Scenario() \
        .given(
            _the_status_moved_on(incident_id)
        ) \
        .when(
            lambda: page_at(WHAT_THE_HISTORY_POLLS)
        ) \
        .then(
            _it_has_moved_on_from(the_page_opened)
        )


@pytest.mark.component
@pytest.mark.parametrize("asked_for", ["/incidents/{}", "/incidents/{}/walk"],
                         ids=["the-page", "what-it-polls"])
def test_a_redraw_keeps_both_controls_as_they_are_for_the_same_incident(asked_for: str) -> None:
    # A real change still redraws, and a new control in place of the old one
    # would lose the note half typed, and could be pressed again while the
    # first press is being answered. Each is kept by the incident it names, so a
    # newer incident's controls are new ones. Asked of the poll too, because the
    # one shown is kept only where the arriving one carries the same.
    incident_id = a_running_incident()

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: page_at(asked_for.format(incident_id))
        ) \
        .then(all_of(
            _the_page_has(f"form[@id='resolve-{incident_id}'][@{KEPT_AT}='{incident_id}']"),
            _the_page_has(f"button[@id='withdraw-{incident_id}'][@{KEPT_AT}='{incident_id}']")
        ))


@pytest.mark.component
def test_a_redraw_keeps_each_table_whose_rows_are_the_same() -> None:
    # A step says nothing in any of them, and rebuilding all of them for it
    # took the page a third of a second, and the row a reader had followed a
    # link to its highlight.
    incident_id = an_incident_with_every_table()
    the_page_opened = page_at(f"/incidents/{incident_id}")

    Scenario() \
        .given(
            _a_step_recorded_on(incident_id)
        ) \
        .when(
            lambda: page_at(f"/incidents/{incident_id}/walk")
        ) \
        .then(
            _the_tables_with_new_rows_since(the_page_opened, are=set())
        )


@pytest.mark.component
def test_a_redraw_goes_through_the_table_that_has_a_new_row() -> None:
    incident_id = an_incident_with_every_table()
    the_page_opened = page_at(f"/incidents/{incident_id}")

    Scenario() \
        .given(
            _a_line_read_on(incident_id)
        ) \
        .when(
            lambda: page_at(f"/incidents/{incident_id}/walk")
        ) \
        .then(
            _the_tables_with_new_rows_since(the_page_opened, are={THE_LOGS})
        )


def _a_step_recorded_on(incident_id: str) -> OnsetDetected:
    step = OnsetDetected(incident_id=incident_id, onset=DONT_CARE_ONSET)

    with connect_from_env() as conn:
        events.record(conn, step)

    return step


def _a_line_read_on(incident_id: str) -> LogsRetrieved:
    read = LogsRetrieved(incident_id=incident_id, window_start=DONT_CARE_WINDOW,
                         window_end=DONT_CARE_WINDOW, entries=[AN_ENTRY_NOBODY_READ_YET])

    with connect_from_env() as conn:
        events.record(conn, read)

    return read


def _the_status_moved_on(incident_id: str) -> IncidentStatus:
    moved_to = IncidentStatus.INVESTIGATING

    with connect_from_env() as conn:
        incidents.transition(conn, incident_id, moved_to, at=utc_now())

    return moved_to


def _it_is_at_the_version_of(earlier: str) -> Assertion[str]:
    def assertion(page: str) -> bool:
        opened_at, now_at = _the_version_of(earlier), _the_version_of(page)

        if now_at != opened_at:
            raise AssertionError(
                f"Expected the reply to be at version [{opened_at}], the page's "
                f"own, got [{now_at}]."
            )

        return True

    return assertion


def _it_has_moved_on_from(earlier: str) -> Assertion[str]:
    def assertion(page: str) -> bool:
        now_at = _the_version_of(page)

        if now_at == _the_version_of(earlier):
            raise AssertionError(
                f"Expected the reply to be at a new version, it is still at [{now_at}]."
            )

        return True

    return assertion


def _the_version_of(page: str) -> str:
    """The one version a page carries, insisting it carries one: two pages
    with none would otherwise agree about nothing."""
    versions = attribute_inside(THE_BODY, THE_VERSION, page)

    if len(versions) != 1:
        raise AssertionError(f"Expected the page to carry one version, got {versions}.")

    return versions[0]


def _the_tables_with_new_rows_since(earlier: str, *, are: set[str]) -> Assertion[str]:
    def assertion(page: str) -> bool:
        opened_with, now_with = _the_tables_kept_on(earlier), _the_tables_kept_on(page)
        gone_through = {table for table, rows in now_with.items() if opened_with[table] != rows}

        if gone_through != are:
            raise AssertionError(
                f"Expected the redraw to go through {are}, it goes through {gone_through}."
            )

        return True

    return assertion


def _the_tables_kept_on(page: str) -> dict[str, str]:
    """What each table of the evidence is kept at, by its id, insisting that each
    says so: one that does not is gone through on every redraw."""
    tables = as_a_browser_builds(page).findall(A_TABLE_THAT_IS_KEPT)
    kept = {table.attrib["id"]: table.attrib[KEPT_AT] for table in tables}

    if sorted(kept) != sorted([THE_METRICS, THE_LOGS, THE_FLAGS, THE_CHANGES]):
        raise AssertionError(
            f"Expected each table of the evidence to say what it is kept at, got {list(kept)}."
        )

    return kept


def _the_page_has(element: str) -> Assertion[str]:
    """One element, named as ElementTree finds it, and only one."""
    def assertion(page: str) -> bool:
        found = as_a_browser_builds(page).findall(f".//{element}")

        if len(found) != 1:
            raise AssertionError(f"Expected the page to have one [{element}], got {len(found)}.")

        return True

    return assertion
