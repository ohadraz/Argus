"""The log source's port, as every adapter of it answers.

What the port promises, asked of each adapter over one seed: the Target
Service's adapter, answered by `framework/target_service_world.py` through its
`get` seam, and the in-memory double (`log_source_double`). A promise one keeps
and the other does not fails here, so the double cannot drift from the port, and
the port names nothing only the service's wire could answer.

The promises and nothing beyond them. The address and route asked, an error
status and a body that is not a list of lines are the wire suite's
(`test_target_service.py`).
"""

from __future__ import annotations

from typing import Protocol

import pytest
from argus_testkit import (
    Scenario,
    an_error_was_raised,
    as_handed,
    attempting,
    calling,
    the_answer_was,
)
from log_source import LogSource, LogSourceUnavailable
from log_source.target_service import TargetServiceLogSettings, target_service_logs
from log_source_double import InMemoryLogs, LogsState

from log_source_test.framework.target_service_world import (
    a_service_holding,
    a_service_nothing_reaches,
)

SOME_LINE = "2026-11-25T09:00:00Z INFO GET /account 200"
SOME_OTHER_LINE = "2026-11-25T09:00:01Z ERROR GET /account 500"
SOME_LINE_IN_ANOTHER_SCRIPT = "2026-11-25T09:00:02Z WARN חשבון לא נמצא"
AN_EMPTY_LINE = ""

DONT_CARE_ADDRESS = "http://target.invalid"


def _in_memory(state: LogsState, *, unreachable: bool = False) -> LogSource:
    return InMemoryLogs(state, unreachable=unreachable)


def _target_service(state: LogsState, *, unreachable: bool = False) -> LogSource:
    return target_service_logs(
        as_handed(TargetServiceLogSettings)(target_service_url=DONT_CARE_ADDRESS),
        get=a_service_nothing_reaches() if unreachable else a_service_holding(state.lines)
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
def test_every_line_comes_back_as_written_and_in_order(stand_up: _StandsUp) -> None:
    # An empty line and a line in another script among them: a line is the
    # service's to write, and the source hands it on untouched.
    Scenario() \
        .given(some_lines := (SOME_OTHER_LINE, AN_EMPTY_LINE, SOME_LINE_IN_ANOTHER_SCRIPT,
                              SOME_LINE)) \
        .given(read := stand_up(LogsState(lines=some_lines))) \
        .when(lambda: read()) \
        .then(the_answer_was(list(some_lines)))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_service_that_wrote_nothing_is_an_empty_log(stand_up: _StandsUp) -> None:
    # The one empty answer there is, and the reason no failure may be one: a
    # window cut out of it is a quiet minute, and a quiet minute is evidence.
    Scenario() \
        .given(read := stand_up(LogsState())) \
        .when(lambda: read()) \
        .then(the_answer_was([]))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_source_nothing_reaches_is_unavailable(stand_up: _StandsUp) -> None:
    Scenario() \
        .given(read := stand_up(LogsState(lines=(SOME_LINE,)), unreachable=True)) \
        .when(attempting(lambda: read())) \
        .then(an_error_was_raised(LogSourceUnavailable))


@pytest.mark.unit
@EVERY_ADAPTER
def test_what_a_caller_does_to_a_read_never_reaches_the_next(stand_up: _StandsUp) -> None:
    Scenario() \
        .given(read := stand_up(LogsState(lines=(SOME_LINE,)))) \
        .given(some_read := read()) \
        .given(calling(lambda: some_read.append(SOME_OTHER_LINE))) \
        .when(lambda: read()) \
        .then(the_answer_was([SOME_LINE]))


@pytest.mark.unit
@pytest.mark.parametrize("a_line_break", [
    pytest.param("\n", id="a-newline"),
    pytest.param("\r", id="a-carriage-return")
])
def test_the_double_refuses_a_line_holding_a_line_break(a_line_break: str) -> None:
    # A service writes one record a line, so such a line is two that no source
    # could answer as one.
    Scenario() \
        .when(attempting(lambda: InMemoryLogs(
            LogsState(lines=(f"{SOME_LINE}{a_line_break}{SOME_OTHER_LINE}",))
        ))) \
        .then(an_error_was_raised(ValueError))
