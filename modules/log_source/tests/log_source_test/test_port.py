"""The log source's port, as every adapter of it answers.

What the port promises, asked of each adapter over one seed: the Target
Service's adapter, answered by `framework/target_service_world.py` through its
`transport` seam, and the in-memory double (`log_source_double`). A promise one keeps
and the other does not fails here, so the double cannot drift from the port, and
the port names nothing only the service's wire could answer.

The promises and nothing beyond them. The address and route asked, an error
status and a body that is not a list of lines are the wire suite's
(`test_target_service.py`).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Protocol

import httpx2
import pytest
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    calling,
    the_answer_was,
    the_error_mentioned,
)
from evidence_contract import LogEntry
from log_source import LogSource, LogSourceUnavailable
from log_source.target_service import TargetServiceLogs, TargetServiceLogSettings
from log_source_double import InMemoryLogs, LogsState

from log_source_test.framework.target_service_world import (
    a_service_holding,
    a_service_nothing_reaches,
)

SOME_SERVICE = "kukibuki-service"
SOME_OTHER_SERVICE = "shuki-service"

SOME_START = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
SOME_END = SOME_START + timedelta(minutes=30)
# The least two stamped lines can lie apart, as a service stamps them.
A_MOMENT = timedelta(seconds=1)

SOME_WORDS = "INFO GET /account 200"
SOME_OTHER_WORDS = "ERROR GET /account 500"
SOME_WORDS_IN_ANOTHER_SCRIPT = "WARN חשבון לא נמצא"

DONT_CARE_ADDRESS = "http://target.invalid"


def _in_memory(state: LogsState, *, unreachable: bool = False) -> LogSource:
    return InMemoryLogs(state, unreachable=unreachable)


def _target_service(state: LogsState, *, unreachable: bool = False) -> LogSource:
    return TargetServiceLogs(
        as_handed(TargetServiceLogSettings)(target_service_url=DONT_CARE_ADDRESS),
        transport=httpx2.MockTransport(
            a_service_nothing_reaches() if unreachable
            else a_service_holding(_the_lines_of(state))
        ),
        written_by=state.service
    )


class _StandsUp(Protocol):
    def __call__(self, state: LogsState, *, unreachable: bool = False) -> LogSource:
        ...


EVERY_ADAPTER = pytest.mark.parametrize("stand_up", [
    pytest.param(_in_memory, id="in-memory"),
    pytest.param(_target_service, id="target-service")
])


@pytest.mark.unit
@EVERY_ADAPTER
def test_what_was_logged_in_the_window_comes_back_as_written_and_in_the_order_logged(
    stand_up: _StandsUp
) -> None:
    # A line in another script and an entry of several lines among them: an entry
    # is the service's to write, and the source hands on its words untouched, with
    # when it was logged beside them. Two of them
    # are stamped out of order, as two workers writing one log leave them, and stay
    # where they were logged.
    some_entries = (
        _an_entry(SOME_OTHER_WORDS, at=SOME_START + 2 * A_MOMENT),
        _an_entry(SOME_WORDS_IN_ANOTHER_SCRIPT, at=SOME_START + A_MOMENT),
        _an_entry(f"{SOME_OTHER_WORDS}\nTraceback:\n\n  division by zero",
                  at=SOME_START + 3 * A_MOMENT)
    )

    Scenario() \
        .given(read := stand_up(LogsState(SOME_SERVICE, some_entries))) \
        .when(lambda: read(SOME_SERVICE, SOME_START, SOME_END)) \
        .then(the_answer_was(list(some_entries)))


@pytest.mark.unit
@EVERY_ADAPTER
def test_an_entry_holding_what_no_column_keeps_is_handed_over_with_the_rest(
    stand_up: _StandsUp
) -> None:
    # A file truncated while it is written opens with nulls, and a logger that cuts an
    # emoji leaves half of one. Refused for either, the whole window is lost with it.
    some_entries = (
        _an_entry("\x00\x00INFO started", at=SOME_START),
        _an_entry("INFO thank you \ud83d", at=SOME_START + A_MOMENT),
        _an_entry(SOME_OTHER_WORDS, at=SOME_START + 2 * A_MOMENT)
    )

    Scenario() \
        .given(read := stand_up(LogsState(SOME_SERVICE, some_entries))) \
        .when(lambda: read(SOME_SERVICE, SOME_START, SOME_END)) \
        .then(the_answer_was(list(some_entries)))


@pytest.mark.unit
@EVERY_ADAPTER
def test_both_ends_of_the_window_are_inside_it(stand_up: _StandsUp) -> None:
    the_first_inside = _an_entry(SOME_WORDS, at=SOME_START)
    the_last_inside = _an_entry(SOME_OTHER_WORDS, at=SOME_END)
    some_entries = (
        _an_entry(SOME_WORDS, at=SOME_START - A_MOMENT),
        the_first_inside,
        the_last_inside,
        _an_entry(SOME_WORDS, at=SOME_END + A_MOMENT)
    )

    Scenario() \
        .given(read := stand_up(LogsState(SOME_SERVICE, some_entries))) \
        .when(lambda: read(SOME_SERVICE, SOME_START, SOME_END)) \
        .then(the_answer_was([the_first_inside, the_last_inside]))


@pytest.mark.unit
@EVERY_ADAPTER
def test_an_entry_nothing_dates_is_handed_over_whatever_the_window(stand_up: _StandsUp) -> None:
    # Nobody can say it is outside, so it is never dropped in silence: what is
    # said of it is the reader's to decide.
    an_undated_entry = LogEntry(at=None, text="    return total / count")
    some_entries = (an_undated_entry, _an_entry(SOME_WORDS, at=SOME_END + A_MOMENT))

    Scenario() \
        .given(read := stand_up(LogsState(SOME_SERVICE, some_entries))) \
        .when(lambda: read(SOME_SERVICE, SOME_START, SOME_END)) \
        .then(the_answer_was([an_undated_entry]))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_service_that_logged_nothing_in_the_window_is_an_empty_answer(
    stand_up: _StandsUp
) -> None:
    # The one empty answer there is, and the reason no failure may be one: a
    # quiet window is evidence.
    Scenario() \
        .given(read := stand_up(LogsState(SOME_SERVICE, (
            _an_entry(SOME_WORDS, at=SOME_START - A_MOMENT),
        )))) \
        .when(lambda: read(SOME_SERVICE, SOME_START, SOME_END)) \
        .then(the_answer_was([]))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_source_nothing_reaches_is_unavailable(stand_up: _StandsUp) -> None:
    Scenario() \
        .given(read := stand_up(LogsState(SOME_SERVICE, (_an_entry(SOME_WORDS, at=SOME_START),)),
                                unreachable=True)) \
        .when(attempting(lambda: read(SOME_SERVICE, SOME_START, SOME_END))) \
        .then(an_error_was_raised(LogSourceUnavailable))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_source_holding_one_services_log_refuses_to_read_it_as_anothers(
    stand_up: _StandsUp
) -> None:
    # Read, it would answer an incident on one service with what another one
    # logged, in exactly the shape a right answer has.
    Scenario() \
        .given(read := stand_up(LogsState(SOME_SERVICE,
                                          (_an_entry(SOME_WORDS, at=SOME_START),)))) \
        .when(attempting(lambda: read(SOME_OTHER_SERVICE, SOME_START, SOME_END))) \
        .then(all_of(
            an_error_was_raised(LogSourceUnavailable),
            the_error_mentioned(SOME_SERVICE),
            the_error_mentioned(SOME_OTHER_SERVICE)
        ))


@pytest.mark.unit
@EVERY_ADAPTER
def test_what_a_caller_does_to_a_read_never_reaches_the_next(stand_up: _StandsUp) -> None:
    some_entry = _an_entry(SOME_WORDS, at=SOME_START)

    Scenario() \
        .given(read := stand_up(LogsState(SOME_SERVICE, (some_entry,)))) \
        .given(some_read := read(SOME_SERVICE, SOME_START, SOME_END)) \
        .given(calling(some_read.clear)) \
        .when(lambda: read(SOME_SERVICE, SOME_START, SOME_END)) \
        .then(the_answer_was([some_entry]))


def _an_entry(words: str, at: datetime) -> LogEntry:
    """One thing the service logged, and when."""
    return LogEntry(at=at, text=words)


def _the_lines_of(state: LogsState) -> tuple[str, ...]:
    """The lines a service serves for what it logged, each entry opening with the
    time it was logged, where it has one."""
    return tuple(line for entry in state.entries for line in _as_served(entry).split("\n"))


def _as_served(entry: LogEntry) -> str:
    return entry.text if entry.at is None else f"{entry.at:%Y-%m-%dT%H:%M:%SZ} {entry.text}"
