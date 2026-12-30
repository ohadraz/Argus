"""A loop whose process is told to stop in the middle of a pass.

The loop itself sends the signal, from the thread it was given, so no case waits
for a moment to send one in.
"""

from __future__ import annotations

import signal
import threading
from collections.abc import Callable, Generator, Iterator
from types import FrameType
from typing import NoReturn

import pytest
from argus_testkit import (
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    nothing_was_collected,
    these_were_collected,
)
from background_loop import run_until_told_to_stop

from background_loop_test.framework.signals import SOME_SIGNAL

TOLD = "told"


@pytest.fixture
def released() -> Iterator[threading.Event]:
    """What lets a loop that never stops of its own accord stop once the test is
    done, so no thread outlives the test that started it."""
    release = threading.Event()

    yield release

    release.set()


@pytest.fixture
def answered_before() -> Generator[Kept[int]]:
    """Each time the signal was answered by what answered it before the loop ran."""
    answered = Kept[int]()

    def answering(signal_number: int, _frame: FrameType | None) -> None:
        answered.take(signal_number)

    before = signal.signal(SOME_SIGNAL, answering)

    yield answered

    signal.signal(SOME_SIGNAL, before)


@pytest.mark.unit
def test_a_loop_that_never_ends_is_left_once_its_process_is_told_to_stop(
        released: threading.Event) -> None:
    # Its pass may be waiting for an answer that takes minutes, so it is left as it
    # stands: what has to be done before the process ends is done beside it.
    before_the_end = Kept[str]()

    Scenario() \
        .given(released) \
        .when(lambda: run_until_told_to_stop(
            _told_to_stop_and_then_going_on_until(released),
            told_by=(SOME_SIGNAL,),
            before_it_ends=lambda: before_the_end.take(TOLD)
        )) \
        .then(these_were_collected(before_the_end, [TOLD]))


@pytest.mark.unit
def test_a_loop_that_fails_raises_what_it_failed_with_and_nobody_was_told_to_stop() -> None:
    # The process then ends of it, as of any fault: a run it held is left alone,
    # since what failed may be what holds the run.
    before_the_end = Kept[str]()

    Scenario() \
        .given(before_the_end) \
        .when(attempting(lambda: run_until_told_to_stop(
            _failing_at_once,
            told_by=(SOME_SIGNAL,),
            before_it_ends=lambda: before_the_end.take(TOLD)
        ))) \
        .then(all_of(
            an_error_was_raised(ConnectionError),
            nothing_was_collected(before_the_end)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("ended", ["told-to-stop", "failed"])
def test_what_answered_the_signal_before_the_loop_answers_it_after(
        ended: str, released: threading.Event, answered_before: Kept[int]) -> None:
    # The process ends by raising the signal again, for whatever ends a process on
    # it: telemetry, which writes out what it still holds.
    the_loop = (_failing_at_once if ended == "failed"
                else _told_to_stop_and_then_going_on_until(released))

    Scenario() \
        .given(answered_before) \
        .when(attempting(lambda: _signalled_once_over(lambda: run_until_told_to_stop(
            the_loop, told_by=(SOME_SIGNAL,), before_it_ends=lambda: None
        )))) \
        .then(these_were_collected(answered_before, [SOME_SIGNAL]))


@pytest.mark.unit
def test_a_second_signal_changes_nothing_while_the_first_is_answered(
        released: threading.Event, answered_before: Kept[int]) -> None:
    # Whoever stops a process may ask twice, and giving a run back is not to be
    # started again, nor cut short, for that.
    before_the_end = Kept[str]()

    def told_again() -> None:
        signal.raise_signal(SOME_SIGNAL)
        before_the_end.take(TOLD)

    Scenario() \
        .given(released) \
        .when(lambda: run_until_told_to_stop(
            _told_to_stop_and_then_going_on_until(released),
            told_by=(SOME_SIGNAL,),
            before_it_ends=told_again
        )) \
        .then(all_of(
            these_were_collected(before_the_end, [TOLD]),
            nothing_was_collected(answered_before)
        ))


@pytest.mark.unit
def test_a_loop_left_going_does_not_hold_the_process_up(released: threading.Event) -> None:
    # An interpreter that is ending waits for every thread that is no daemon, so a
    # walk still waiting for its model would keep its worker from ending.
    is_a_daemon = Kept[bool]()

    Scenario() \
        .given(the_loop := _told_to_stop_and_then_going_on_until(released, is_a_daemon)) \
        .when(lambda: run_until_told_to_stop(
            the_loop, told_by=(SOME_SIGNAL,), before_it_ends=lambda: None
        )) \
        .then(these_were_collected(is_a_daemon, [True]))


def _told_to_stop_and_then_going_on_until(released: threading.Event,
                                          is_a_daemon: Kept[bool] | None = None
                                          ) -> Callable[[], NoReturn]:
    """A loop that sends its own process the signal and is still going once it was
    answered - saying in `is_a_daemon`, where given, what its thread is."""
    def loop() -> NoReturn:
        if is_a_daemon is not None:
            is_a_daemon.take(threading.current_thread().daemon)

        signal.raise_signal(SOME_SIGNAL)
        released.wait()

        raise _TheTestIsDone

    return loop


def _signalled_once_over(running: Callable[[], None]) -> None:
    """Runs `running`, and has this process sent the signal once it has returned or
    raised."""
    try:
        running()
    finally:
        signal.raise_signal(SOME_SIGNAL)


def _failing_at_once() -> NoReturn:
    raise ConnectionError("the database could not be reached")


class _TheTestIsDone(Exception):
    """What a loop raises once its test lets it go - read by nobody, since the
    test has its answer by then."""
