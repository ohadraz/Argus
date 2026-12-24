"""One pass after another: when the next is made, and what a failed one does.

A pass that did something is followed at once by another, and one that found
nothing by a wait. A failure the caller named as passing is waited out for as
long as it lasts. Any other is a try, and the last of several in a row is
raised, which ends the process.

The loop never returns, so each case hands it passes that come out one way after
another, and the pass after the last of them ends the case. What ends it is no
`Exception`, so that no rule under test here can take it for a failed pass.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    these_were_collected,
)
from background_loop import TRIES, pass_forever

# A pass being made, beside the waits in what a loop did.
A_PASS = "a pass"

# Where the loop says what it met.
THE_LOOP = "background_loop.passing"

SOME_LOOP = "some loop"
SOME_PAUSE = 2.5
DONT_CARE_LOOP = "some loop"
DONT_CARE_PAUSE = 2.5


@pytest.mark.unit
def test_the_next_pass_is_made_at_once_after_one_that_did_something_and_waits_after_nothing(
) -> None:
    # A wait after every pass would add itself to each step of a backlog, and
    # none at all would ask the database without end while nothing happens.
    did_something, found_nothing = True, False
    happened = Kept[str | float]()

    Scenario() \
        .given(the_passes := _passes_that_come_out([did_something, found_nothing], happened)) \
        .when(attempting(lambda: pass_forever(the_passes, called=DONT_CARE_LOOP, pause=SOME_PAUSE,
                                              transient=(_ItPasses,), sleep=happened.take),
                         even=_TheCaseIsOver)) \
        .then(these_were_collected(happened, [A_PASS, A_PASS, SOME_PAUSE, A_PASS]))


@pytest.mark.unit
def test_a_failure_that_passes_is_waited_out_however_long_it_lasts(
        caplog: pytest.LogCaptureFixture) -> None:
    # More in a row than would end the process if they counted: a database that
    # is down for an hour is nobody's fault here. A warning, because nobody has
    # to act.
    more_than_the_tries = TRIES + 1
    happened = Kept[str | float]()

    Scenario() \
        .given(the_passes := _passes_that_come_out([_ItPasses()] * more_than_the_tries,
                                                   happened)) \
        .when(attempting(lambda: pass_forever(the_passes, called=SOME_LOOP, pause=SOME_PAUSE,
                                              transient=(_ItPasses,), sleep=happened.take),
                         even=_TheCaseIsOver)) \
        .then(all_of(
            an_error_was_raised(_TheCaseIsOver),
            these_were_collected(happened,
                                 [A_PASS, SOME_PAUSE] * more_than_the_tries + [A_PASS]),
            _it_said(caplog, [_slept_off(SOME_LOOP, _ItPasses)] * more_than_the_tries)
        ))


@pytest.mark.unit
def test_any_other_failure_is_an_error_saying_which_try_it_was_and_is_tried_again(
        caplog: pytest.LogCaptureFixture) -> None:
    happened = Kept[str | float]()

    Scenario() \
        .given(the_passes := _passes_that_come_out([_AFault()], happened)) \
        .when(attempting(lambda: pass_forever(the_passes, called=SOME_LOOP, pause=SOME_PAUSE,
                                              transient=(_ItPasses,), sleep=happened.take),
                         even=_TheCaseIsOver)) \
        .then(all_of(
            these_were_collected(happened, [A_PASS, SOME_PAUSE, A_PASS]),
            _it_said(caplog, [_a_try_failed(SOME_LOOP, _AFault, tried=1)])
        ))


@pytest.mark.unit
def test_the_last_try_in_a_row_to_fail_is_raised_as_it_came(
        caplog: pytest.LogCaptureFixture) -> None:
    # Itself, so that the process's last line carries the fault it died of, and
    # without a wait that nothing comes after. Each try is on the log by then.
    every_try = [_AFault() for _ in range(TRIES)]
    happened = Kept[str | float]()

    Scenario() \
        .given(the_passes := _passes_that_come_out(every_try, happened)) \
        .when(attempting(lambda: pass_forever(the_passes, called=SOME_LOOP, pause=SOME_PAUSE,
                                              transient=(_ItPasses,), sleep=happened.take),
                         even=_TheCaseIsOver)) \
        .then(all_of(
            _it_raised(every_try[-1]),
            these_were_collected(happened, [A_PASS, SOME_PAUSE] * (TRIES - 1) + [A_PASS]),
            _it_said(caplog, [_a_try_failed(SOME_LOOP, _AFault, tried=tried)
                              for tried in range(1, TRIES + 1)])
        ))


@pytest.mark.unit
@pytest.mark.parametrize("a_completed_pass", [[True], [False]],
                         ids=["did-something", "found-nothing"])
def test_a_pass_that_completes_gives_the_next_failures_every_try_again(
        a_completed_pass: list[bool]) -> None:
    # Faults hours apart are not one that keeps happening, and a process that
    # added them up would end one day of nothing in particular.
    one_short_of_the_tries = [_AFault()] * (TRIES - 1)
    dont_care_what_happened = Kept[str | float]()

    Scenario() \
        .given(the_passes := _passes_that_come_out(
            [*one_short_of_the_tries, *a_completed_pass, *one_short_of_the_tries],
            dont_care_what_happened)) \
        .when(attempting(lambda: pass_forever(the_passes, called=DONT_CARE_LOOP,
                                              pause=DONT_CARE_PAUSE, transient=(_ItPasses,),
                                              sleep=dont_care_what_happened.take),
                         even=_TheCaseIsOver)) \
        .then(an_error_was_raised(_TheCaseIsOver))


@pytest.mark.unit
def test_a_failure_that_passes_is_no_try_and_gives_none_back() -> None:
    # Counted, it would be the one that ends the process, of an outage. Taken
    # for a pass that completed, a fault that alternated with outages would be
    # tried without end.
    one_short_of_the_tries = [_AFault()] * (TRIES - 1)
    the_last_try = _AFault()
    dont_care_what_happened = Kept[str | float]()

    Scenario() \
        .given(the_passes := _passes_that_come_out(
            [*one_short_of_the_tries, _ItPasses(), the_last_try], dont_care_what_happened)) \
        .when(attempting(lambda: pass_forever(the_passes, called=DONT_CARE_LOOP,
                                              pause=DONT_CARE_PAUSE, transient=(_ItPasses,),
                                              sleep=dont_care_what_happened.take),
                         even=_TheCaseIsOver)) \
        .then(_it_raised(the_last_try))


class _NoFailure(BaseException):
    """What is raised to stop a process and is no failure of the pass it came
    out of, as a run taken back is."""


@pytest.mark.unit
@pytest.mark.parametrize("stopping", [KeyboardInterrupt(), SystemExit(), _NoFailure()],
                         ids=["an-interrupt", "an-exit", "no-failure"])
def test_what_is_no_failure_goes_by_with_nothing_said_and_nothing_waited(
        stopping: BaseException, caplog: pytest.LogCaptureFixture) -> None:
    happened = Kept[str | float]()

    Scenario() \
        .given(the_passes := _passes_that_come_out([stopping], happened)) \
        .when(attempting(lambda: pass_forever(the_passes, called=DONT_CARE_LOOP,
                                              pause=DONT_CARE_PAUSE, transient=(_ItPasses,),
                                              sleep=happened.take),
                         even=type(stopping))) \
        .then(all_of(
            _it_raised(stopping),
            these_were_collected(happened, [A_PASS]),
            _it_said(caplog, [])
        ))


class _ItPasses(Exception):
    """A failure the loop's caller names as one that passes by itself."""


class _AFault(Exception):
    """A failure nobody named."""


class _TheCaseIsOver(BaseException):
    """What the pass after the last one a case is about raises."""


@dataclass(frozen=True)
class _Line:
    """One line the loop logged, and the failure it carried."""

    level: int
    message: str
    values: dict[str, object]
    failure: type[BaseException] | None


def _slept_off(called: str, failure: type[BaseException]) -> _Line:
    return _Line(logging.WARNING, "pass failed for now",
                 {"called": called, "tried": None, "of": None}, failure)


def _a_try_failed(called: str, failure: type[BaseException], *, tried: int) -> _Line:
    return _Line(logging.ERROR, "pass failed",
                 {"called": called, "tried": tried, "of": TRIES}, failure)


def _passes_that_come_out(ways: Sequence[bool | BaseException],
                          happened: Kept[str | float]) -> Callable[[], bool]:
    """Passes that come out each of `ways` in turn - answering it, or raising
    it - and then one that ends the case."""
    left = iter(ways)

    def pass_once() -> bool:
        happened.take(A_PASS)
        way = next(left, _TheCaseIsOver())

        if isinstance(way, BaseException):
            raise way

        return way

    return pass_once


def _it_raised(expected: BaseException) -> Assertion[BaseException | None]:
    """That what came out is `expected` itself, and nothing round it."""
    def assertion(raised: BaseException | None) -> bool:
        if raised is not expected:
            raise AssertionError(f"Expected {expected!r} itself to be raised, got {raised!r}.")

        return True

    return assertion


def _it_said(caplog: pytest.LogCaptureFixture, expected: list[_Line]) -> Assertion[Any]:
    """That the loop logged `expected`, in order, and nothing else."""
    def assertion(_: object) -> bool:
        said = [
            _Line(level=record.levelno,
                  message=record.getMessage(),
                  values={name: getattr(record, name, None) for name in ("called", "tried", "of")},
                  failure=record.exc_info[0] if record.exc_info else None)
            for record in caplog.records if record.name == THE_LOOP
        ]

        if said != expected:
            raise AssertionError(f"Expected the loop to say {expected}, and it said {said}.")

        return True

    return assertion
