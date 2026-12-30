"""A window of time evidence is read over.

One value and not two, so that its ends cannot be handed over in the wrong order:
the one thing it holds of them, and which moments are inside.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from core import to_iso
from evidence_contract import Window
from pydantic import ValidationError

SOME_START = datetime(2026, 8, 29, 22, 15, tzinfo=UTC)
SOME_END = SOME_START + timedelta(minutes=10)
A_SECOND = timedelta(seconds=1)
A_FRACTION = timedelta(milliseconds=250)


@pytest.mark.unit
def test_a_window_that_ends_before_it_starts_is_refused() -> None:
    Scenario() \
        .given(an_end_before_the_start := SOME_START - A_SECOND) \
        .when(attempting(lambda: Window(start=SOME_START, end=an_end_before_the_start))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(to_iso(SOME_START)),
            the_error_mentioned(to_iso(an_end_before_the_start))
        ))


@pytest.mark.unit
def test_a_window_of_one_moment_holds_that_moment() -> None:
    # What a window cut at the clock can come to.
    Scenario() \
        .given(a_window_of_one_moment := Window(start=SOME_START, end=SOME_START)) \
        .when(lambda: SOME_START in a_window_of_one_moment) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("moment", "is_inside"),
    [
        pytest.param(SOME_START - A_SECOND, False, id="before-it-starts"),
        pytest.param(SOME_START, True, id="as-it-starts"),
        pytest.param(SOME_END, True, id="as-it-ends"),
        pytest.param(SOME_END + A_SECOND, False, id="after-it-ends")
    ]
)
def test_both_ends_of_a_window_are_inside_it(moment: datetime, *, is_inside: bool) -> None:
    Scenario() \
        .given(some_window := Window(start=SOME_START, end=SOME_END)) \
        .when(lambda: moment in some_window) \
        .then(the_answer_was(expected=is_inside))


@pytest.mark.unit
def test_a_window_comes_back_from_json_as_it_went() -> None:
    # To the second from the start, as every moment a contract carries is.
    a_window = Window(start=SOME_START + A_FRACTION, end=SOME_END + A_FRACTION)

    Scenario() \
        .given(a_window) \
        .when(lambda: Window.model_validate_json(a_window.model_dump_json())) \
        .then(all_of(
            the_answer_was(a_window),
            the_answer_was(Window(start=SOME_START, end=SOME_END))
        ))
