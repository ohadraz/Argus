"""The window one call asks about: read from the model's own text, and the one place
that text is read.

What is wrong with a window is answered in words, because the model that wrote it can
put it right on its next turn - so the words are what a case about a wrong one holds.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import Scenario, the_answer_was
from core import to_iso
from evidence_contract import Window
from investigation_agent.tools import LOGS_TOOL
from investigation_agent.tools.windows import window_of

from investigation_agent_test.framework.builders.dispatcher import a_call_to

# What a call leaving an end out is read over, and what the model names in its place.
THE_DEFAULT_WINDOW = Window(start=datetime(2026, 8, 29, 21, 45, tzinfo=UTC),
                            end=datetime(2026, 8, 29, 22, 20, tzinfo=UTC))
SOME_START = datetime(2026, 8, 29, 21, 50, tzinfo=UTC)
SOME_END = datetime(2026, 8, 29, 22, 5, tzinfo=UTC)
A_FRACTION = timedelta(milliseconds=250)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("named", "expected"),
    [
        pytest.param({"window_start": to_iso(SOME_START), "window_end": to_iso(SOME_END)},
                     Window(start=SOME_START, end=SOME_END), id="both-ends"),
        pytest.param({"window_start": to_iso(SOME_START)},
                     Window(start=SOME_START, end=THE_DEFAULT_WINDOW.end), id="only-its-start"),
        pytest.param({"window_end": to_iso(SOME_END)},
                     Window(start=THE_DEFAULT_WINDOW.start, end=SOME_END), id="only-its-end"),
        pytest.param({}, THE_DEFAULT_WINDOW, id="neither")
    ]
)
def test_each_end_a_call_leaves_out_is_the_channel_s_own(named: dict[str, str],
                                                         expected: Window) -> None:
    Scenario() \
        .given(a_call := a_call_to(LOGS_TOOL, **named)) \
        .when(lambda: window_of(a_call, THE_DEFAULT_WINDOW.start, THE_DEFAULT_WINDOW.end)) \
        .then(the_answer_was(expected))


@pytest.mark.unit
def test_a_default_end_with_a_fraction_is_read_to_the_second() -> None:
    # As it was always asked for: every end of a window is said to the second.
    Scenario() \
        .given(a_call_naming_no_window := a_call_to(LOGS_TOOL)) \
        .when(lambda: window_of(a_call_naming_no_window, SOME_START + A_FRACTION,
                                SOME_END + A_FRACTION)) \
        .then(the_answer_was(Window(start=SOME_START, end=SOME_END)))


@pytest.mark.unit
@pytest.mark.parametrize("end", [SOME_START, SOME_START - timedelta(minutes=1)],
                         ids=["empty", "the-wrong-way-round"])
def test_a_window_with_nothing_in_it_is_answered_in_words(end: datetime) -> None:
    # An empty one too, which the type allows: the model asked for no minute at all.
    Scenario() \
        .given(a_call := a_call_to(LOGS_TOOL, window_start=to_iso(SOME_START),
                                   window_end=to_iso(end))) \
        .when(lambda: window_of(a_call, THE_DEFAULT_WINDOW.start, THE_DEFAULT_WINDOW.end)) \
        .then(the_answer_was(
            f"the window {to_iso(SOME_START)} to {to_iso(end)} ends before it starts, "
            f"so nothing was read. Ask again with the earlier instant first."
        ))


@pytest.mark.unit
def test_an_end_that_is_no_instant_is_answered_in_words() -> None:
    some_text_that_is_no_instant = "ten to ten"

    Scenario() \
        .given(a_call := a_call_to(LOGS_TOOL, window_start=some_text_that_is_no_instant,
                                   window_end=to_iso(SOME_END))) \
        .when(lambda: window_of(a_call, THE_DEFAULT_WINDOW.start, THE_DEFAULT_WINDOW.end)) \
        .then(the_answer_was(
            f"{some_text_that_is_no_instant!r} and {to_iso(SOME_END)!r} are not both ISO-8601 "
            f"instants, so the window could not be read. Write them as "
            f"2026-08-29T22:15:00Z."
        ))
