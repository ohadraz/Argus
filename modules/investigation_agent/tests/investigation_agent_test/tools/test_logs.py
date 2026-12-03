"""The log channel: the window the model asked for, and the one it did not.

The expensive channel and the only one with a ceiling, so this is where a
window is most likely to be wrong - too wide, inverted, or absent. None of
those may end the investigation: an inverted window is the model's mistake to
correct on its next turn, and a clamped one is only honest if the model is
told it was clamped.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import Mock, call, create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of
from core import get_settings, parse_iso, to_iso
from core.events import IncidentEvent, LogsRetrieved, Narrator
from core.models import ToolResult
from investigation_agent.retrieval import LogFetcher
from investigation_agent.tools import LOGS_TOOL
from investigation_agent.tools.logs import read_logs
from investigation_agent.tools.results import Served

from investigation_agent_test.framework.assertions.tool_results import the_result_failed
from investigation_agent_test.framework.builders.configuration import (
    A_LOG_CEILING_IN_MINUTES,
    some_investigation_settings,
)
from investigation_agent_test.framework.builders.dispatcher import (
    AN_ALERT_TIME,
    AN_ONSET,
    a_call_to,
    a_dispatcher,
)

SOME_INCIDENT = "some-incident"
# How many lines a window read directly holds, a minute apart, and how many of
# them a ceiling set by the lines themselves keeps.
SOME_LINES_IN_THE_WINDOW = 5
SOME_LINES_THAT_FIT = 3
# Where such a window starts: early enough before the alert that every one of
# its lines, a minute apart, falls inside it.
A_WINDOW_START = to_iso(parse_iso(AN_ALERT_TIME) - timedelta(minutes=2 * SOME_LINES_IN_THE_WINDOW))
# How many times a line too long for one read repeats its payload: enough that
# it is plainly longer than the line around it.
SOME_PAYLOAD_REPEATS = 20


@pytest.mark.unit
def test_a_log_call_reads_the_window_the_model_named() -> None:
    # The point of the change. The model saw something in the metrics and
    # wants the minutes around it; a dispatcher that substituted its own
    # window would put the schedule back by another name.
    some_window_start = "2026-08-29T21:50:00Z"
    some_window_end = "2026-08-29T22:05:00Z"
    some_fetch_logs = create_autospec(LogFetcher, instance=True, return_value=[])

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_logs=some_fetch_logs)
        ) \
        .when(
            lambda: some_dispatcher.dispatch(
                a_call_to(LOGS_TOOL,
                          window_start=some_window_start,
                          window_end=some_window_end)
            )
        ) \
        .then(
            _the_logs_read_were(some_fetch_logs, some_window_start, some_window_end)
        )


@pytest.mark.unit
def test_a_log_call_naming_no_window_reads_from_before_the_onset_to_the_alert() -> None:
    # A window the model left to Argus still has to be the right one. It
    # starts before the onset because that is where a cause lands - a flag
    # flips in a minute that still looks healthy - and ends at the alert,
    # which is the one moment the service is known to have been unhealthy.
    some_fetch_logs = create_autospec(LogFetcher, instance=True, return_value=[])
    the_default_start = to_iso(
        parse_iso(AN_ONSET)
        - timedelta(minutes=get_settings().log_initial_lookback_minutes)
    )

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_logs=some_fetch_logs)
        ) \
        .when(
            lambda: some_dispatcher.dispatch(a_call_to(LOGS_TOOL))
        ) \
        .then(
            _the_logs_read_were(some_fetch_logs, the_default_start, AN_ALERT_TIME)
        )


@pytest.mark.unit
def test_a_log_call_reads_past_the_onset_when_the_alert_says_no_time() -> None:
    # An alert that never said when it started leaves the default window with
    # nothing to end on. It ends a few minutes after the onset instead of at
    # the onset itself, because a window ending the minute the incident began
    # contains the cause and none of the symptoms.
    some_fetch_logs = create_autospec(LogFetcher, instance=True, return_value=[])
    the_default_start = to_iso(
        parse_iso(AN_ONSET)
        - timedelta(minutes=get_settings().log_initial_lookback_minutes)
    )
    the_default_end = to_iso(
        parse_iso(AN_ONSET)
        + timedelta(minutes=get_settings().log_initial_lookahead_minutes)
    )

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_logs=some_fetch_logs, alert_time=None)
        ) \
        .when(
            lambda: some_dispatcher.dispatch(a_call_to(LOGS_TOOL))
        ) \
        .then(
            _the_logs_read_were(some_fetch_logs, the_default_start, the_default_end)
        )


@pytest.mark.unit
def test_a_window_that_ends_before_it_starts_comes_back_as_something_to_fix() -> None:
    # The model's mistake to correct, not the end of the investigation. A
    # raised exception here would throw away every minute already read over a
    # typo the model could fix on its next turn.
    a_window_start = "2026-08-29T22:10:00Z"
    a_window_end_before_it = "2026-08-29T21:50:00Z"
    some_fetch_logs = create_autospec(LogFetcher, instance=True, return_value=[])

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_logs=some_fetch_logs)
        ) \
        .when(
            lambda: some_dispatcher.dispatch(
                a_call_to(LOGS_TOOL,
                          window_start=a_window_start,
                          window_end=a_window_end_before_it)
            )
        ) \
        .then(
            all_of(
                the_result_failed(),
                _nothing_was_read(some_fetch_logs)
            )
        )


@pytest.mark.unit
def test_a_window_wider_than_the_maximum_is_clamped_and_said_to_be() -> None:
    # Clamped at the start rather than the end, because the tail is the half
    # certainly inside the incident. Said to be clamped because a model that
    # asked for three hours and silently got one would read the absence of
    # evidence as evidence of absence.
    some_fetch_logs = create_autospec(LogFetcher, instance=True, return_value=[])
    a_window_end = AN_ALERT_TIME
    a_window_start_beyond_the_maximum = to_iso(
        parse_iso(a_window_end)
        - timedelta(minutes=get_settings().log_max_window_minutes * 2)
    )
    the_earliest_affordable_start = to_iso(
        parse_iso(a_window_end)
        - timedelta(minutes=get_settings().log_max_window_minutes)
    )

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_logs=some_fetch_logs)
        ) \
        .when(
            lambda: some_dispatcher.dispatch(
                a_call_to(LOGS_TOOL,
                          window_start=a_window_start_beyond_the_maximum,
                          window_end=a_window_end)
            )
        ) \
        .then(
            all_of(
                _the_logs_read_were(
                    some_fetch_logs, the_earliest_affordable_start, a_window_end
                ),
                _the_result_says_it_was_clamped()
            )
        )


@pytest.mark.unit
def test_a_window_longer_than_one_read_shows_its_last_lines_and_says_how_many_were_left_out(
) -> None:
    # The tail, for the clamp's reason: the end of a window is the half
    # certainly inside the incident. Said, for the clamp's reason too: a model
    # shown the tail as the whole would read the minutes left out as minutes
    # the service said nothing. And only what was shown is published, so the
    # page and the postmortem hold the lines the model read.
    some_lines = _some_log_lines(SOME_LINES_IN_THE_WINDOW)
    the_lines_that_fit = some_lines[-SOME_LINES_THAT_FIT:]
    the_lines_before_them = some_lines[:-SOME_LINES_THAT_FIT]
    the_lines_left_out = len(the_lines_before_them)
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            a_ceiling_holding_the_last_few := _characters_in(the_lines_that_fit),
            some_fetch_logs := _a_log_reader_returning(some_lines)
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME),
                AN_ONSET, AN_ALERT_TIME, some_fetch_logs, [],
                Narrator(SOME_INCIDENT, published.append),
                some_investigation_settings(
                    log_ceiling_characters=a_ceiling_holding_the_last_few
                )
            )
        ) \
        .then(all_of(
            _the_model_was_shown(the_lines_that_fit, not_shown=the_lines_before_them),
            _the_model_was_told(f"{the_lines_left_out} earlier lines were left out"),
            _the_lines_published_were(published, the_lines_that_fit)
        ))


@pytest.mark.unit
def test_a_window_of_exactly_one_read_is_shown_whole_with_nothing_said_left_out() -> None:
    some_lines = _some_log_lines(SOME_LINES_IN_THE_WINDOW)
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            a_ceiling_holding_all_of_them := _characters_in(some_lines),
            some_fetch_logs := _a_log_reader_returning(some_lines)
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME),
                AN_ONSET, AN_ALERT_TIME, some_fetch_logs, [],
                Narrator(SOME_INCIDENT, published.append),
                some_investigation_settings(log_ceiling_characters=a_ceiling_holding_all_of_them)
            )
        ) \
        .then(all_of(
            _the_model_was_shown(some_lines, not_shown=[]),
            _the_model_was_not_told("left out"),
            _the_lines_published_were(published, some_lines)
        ))


@pytest.mark.unit
def test_a_last_line_longer_than_one_read_is_shown_cut_and_said_to_be() -> None:
    # Cut from its start, which holds the instant it was written: showing
    # nothing of the window would say less than showing that.
    a_long_line = f"{A_WINDOW_START} ERROR io-shop: {'some payload ' * SOME_PAYLOAD_REPEATS}"
    a_ceiling_one_short_of_it = len(a_long_line) - 1
    the_line_cut = a_long_line[:a_ceiling_one_short_of_it]
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            some_fetch_logs := _a_log_reader_returning([a_long_line])
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=A_WINDOW_START, window_end=AN_ALERT_TIME),
                AN_ONSET, AN_ALERT_TIME, some_fetch_logs, [],
                Narrator(SOME_INCIDENT, published.append),
                some_investigation_settings(log_ceiling_characters=a_ceiling_one_short_of_it)
            )
        ) \
        .then(all_of(
            _the_model_was_shown([the_line_cut], not_shown=[a_long_line]),
            _the_model_was_told(f"only its first {a_ceiling_one_short_of_it} characters"),
            _the_lines_published_were(published, [the_line_cut])
        ))


@pytest.mark.unit
def test_a_window_both_clamped_and_cut_says_the_clamp_first_and_the_cut_next() -> None:
    # Both before any line: the clamp says which minutes were asked of the
    # service at all, and the cut which of those the model is shown.
    some_lines = _some_log_lines(SOME_LINES_IN_THE_WINDOW)
    a_window_start_beyond_the_maximum = to_iso(
        parse_iso(AN_ALERT_TIME) - timedelta(minutes=A_LOG_CEILING_IN_MINUTES * 2)
    )

    Scenario() \
        .given(
            a_ceiling_holding_one := _characters_in(some_lines[-1:]),
            some_fetch_logs := _a_log_reader_returning(some_lines)
        ) \
        .when(
            lambda: read_logs(
                a_call_to(LOGS_TOOL, window_start=a_window_start_beyond_the_maximum,
                          window_end=AN_ALERT_TIME),
                AN_ONSET, AN_ALERT_TIME, some_fetch_logs, [],
                Narrator(SOME_INCIDENT),
                some_investigation_settings(log_ceiling_characters=a_ceiling_holding_one)
            )
        ) \
        .then(
            _the_model_was_told_first("clamp", then="left out")
        )


def _some_log_lines(count: int) -> list[str]:
    """`count` lines the service wrote, a minute apart, each saying which it is."""
    first = parse_iso(A_WINDOW_START)

    return [f"{to_iso(first + timedelta(minutes=number))} ERROR io-shop: some line {number}"
            for number in range(count)]


def _characters_in(lines: list[str]) -> int:
    return sum(len(line) for line in lines)


def _a_log_reader_returning(lines: list[str]) -> Mock:
    reader: Mock = create_autospec(LogFetcher, instance=True, return_value=lines)

    return reader


def _the_model_was_shown(lines: list[str], not_shown: list[str]) -> Assertion[Served]:
    """These lines in the result, in order and one per line, and none of the others."""
    def assertion(served: Served) -> bool:
        content = served.result.content
        said = content.splitlines()
        tail = said[-len(lines):] if lines else []

        if tail != lines:
            raise AssertionError(f"Expected the result to end with the lines {lines}, got "
                                 f"[{content}].")

        shown_anyway = [line for line in not_shown if line in said]
        if shown_anyway:
            raise AssertionError(f"Expected {shown_anyway} not to be shown, got [{content}].")

        return True

    return assertion


def _the_model_was_told(words: str) -> Assertion[Served]:
    def assertion(served: Served) -> bool:
        if words not in served.result.content:
            raise AssertionError(f"Expected the result to say [{words}], got "
                                 f"[{served.result.content}].")

        return True

    return assertion


def _the_model_was_not_told(words: str) -> Assertion[Served]:
    def assertion(served: Served) -> bool:
        if words in served.result.content:
            raise AssertionError(f"Expected the result not to say [{words}], got "
                                 f"[{served.result.content}].")

        return True

    return assertion


def _the_model_was_told_first(words: str, then: str) -> Assertion[Served]:
    """The result's first line says `words`, and its second `then`."""
    def assertion(served: Served) -> bool:
        said = served.result.content.splitlines()

        if len(said) < 2 or words not in said[0].lower() or then not in said[1]:
            raise AssertionError(f"Expected the result to open with [{words}] and then "
                                 f"[{then}], got [{served.result.content}].")

        return True

    return assertion


def _the_lines_published_were(published: list[IncidentEvent],
                              lines: list[str]) -> Assertion[Served]:
    def assertion(dont_care_served: Served) -> bool:
        retrieved = [event.lines for event in published if isinstance(event, LogsRetrieved)]

        if retrieved != [lines]:
            raise AssertionError(f"Expected the lines {lines} published once, got {retrieved}.")

        return True

    return assertion


def _the_logs_read_were(reader: Mock,
                        window_start: str,
                        window_end: str) -> Assertion[ToolResult]:
    """Which window the log channel was actually asked for.

    Compared against `call_args` rather than through `assert_called_once_with`,
    which does not survive a spec built from a `Protocol`: `self` is left on the
    signature, so every comparison fails while printing identically.
    """
    def assertion(dont_care_result: ToolResult) -> bool:
        asked_for = call(window_start=window_start, window_end=window_end)

        if reader.call_count != 1 or reader.call_args != asked_for:
            raise AssertionError(
                f"Expected the logs to be read once over "
                f"[{window_start}..{window_end}], and they were read "
                f"{reader.call_count} time(s) as {reader.call_args}"
            )

        return True

    return assertion


def _nothing_was_read(reader: Mock) -> Assertion[ToolResult]:
    """A request the dispatcher refused must not also have been served."""
    def assertion(dont_care_result: ToolResult) -> bool:
        reader.assert_not_called()

        return True

    return assertion


def _the_result_says_it_was_clamped() -> Assertion[ToolResult]:
    """A narrowed window the model was not told about is a silent lie."""
    def assertion(result: ToolResult) -> bool:
        if "clamp" not in result.content.lower():
            raise AssertionError(
                f"Expected the result to say the window was clamped, got [{result.content}]."
            )

        return True

    return assertion
