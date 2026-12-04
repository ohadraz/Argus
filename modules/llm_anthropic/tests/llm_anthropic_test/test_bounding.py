"""One attempt at the model, waited for no longer than the agent has.

The SDK's timeouts bound the silence between two reads, not the call: a stream
that keeps sending runs to its end, and one that stalls part way runs on for a
whole timeout more. So the attempt runs in a thread of its own and the agent
waits for it at most the time it has, which no socket can stretch.

When the wait ends first the agent is told it is out of time, and the attempt
is told so too, through the flag it was handed: closing a stream is the
stream's own thread's business, since the transport takes no lock for it, and
a stream that opens only after the wait ended has nobody else to close it.

The thread is a daemon's. An abandoned attempt is one nobody is waiting for,
and a stopping process must not wait for it either - up to Code-Fix's whole
bound.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    attempting,
    the_answer_was,
    the_same_error_reached_the_caller,
)
from core.llm import OutOfTime
from llm_anthropic import within_the_time

# Longer than any of these attempts takes, so a case that is not about running
# out never does - and only ever waited out where a case has gone wrong.
SECONDS_ENOUGH = 60.0
NO_TIME = 0.0

# What `within_the_time` runs: handed the flag it is told it ran over by.
type Attempt = Callable[[threading.Event], str]


@pytest.mark.unit
def test_an_attempt_that_ends_inside_the_time_is_what_it_returned() -> None:
    some_answer = "some answer"

    Scenario() \
        .given(an_attempt := _an_attempt_returning(some_answer)) \
        .when(lambda: within_the_time(an_attempt, SECONDS_ENOUGH)) \
        .then(the_answer_was(some_answer))


@pytest.mark.unit
def test_an_attempt_that_failed_inside_the_time_is_its_own_failure() -> None:
    some_failure = RuntimeError("some failure")

    Scenario() \
        .given(an_attempt := _an_attempt_raising(some_failure)) \
        .when(attempting(lambda: within_the_time(an_attempt, SECONDS_ENOUGH))) \
        .then(the_same_error_reached_the_caller(some_failure))


@pytest.mark.unit
def test_an_attempt_still_running_when_the_time_ends_is_out_of_time_and_told_so() -> None:
    told: Kept[bool] = Kept()
    finished = threading.Event()

    Scenario() \
        .given(an_attempt := _an_attempt_waiting_to_be_told(told, finished)) \
        .when(attempting(lambda: within_the_time(an_attempt, NO_TIME))) \
        .then(all_of(_out_of_time(),
                     _the_attempt_was_told(told, finished)))


@pytest.mark.unit
def test_an_attempt_runs_in_a_thread_a_stopping_process_does_not_wait_for() -> None:
    daemon: Kept[bool] = Kept()

    Scenario() \
        .given(an_attempt := _an_attempt_noting_its_thread(daemon)) \
        .when(lambda: within_the_time(an_attempt, SECONDS_ENOUGH)) \
        .then(_kept(daemon, [True]))


def _an_attempt_returning(answer: str) -> Attempt:
    def attempt(_overrun: threading.Event) -> str:
        return answer

    return attempt


def _an_attempt_raising(failure: Exception) -> Attempt:
    def attempt(_overrun: threading.Event) -> str:
        raise failure

    return attempt


def _an_attempt_waiting_to_be_told(told: Kept[bool], finished: threading.Event) -> Attempt:
    """An attempt that does nothing but wait to be told it ran over, keeps
    whether it was, and says when it has finished."""
    def attempt(overrun: threading.Event) -> str:
        told.take(overrun.wait(SECONDS_ENOUGH))
        finished.set()
        return "dont care"

    return attempt


def _an_attempt_noting_its_thread(daemon: Kept[bool]) -> Attempt:
    def attempt(_overrun: threading.Event) -> str:
        daemon.take(threading.current_thread().daemon)
        return "dont care"

    return attempt


def _out_of_time() -> Assertion[object]:
    def assertion(raised: object) -> bool:
        if not isinstance(raised, OutOfTime):
            raise AssertionError(f"Expected the wait to end [OutOfTime], got [{raised!r}].")

        return True

    return assertion


def _the_attempt_was_told(told: Kept[bool], finished: threading.Event) -> Assertion[object]:
    """Read once the attempt has finished, which it does as soon as it is told -
    the wait is the attempt's thread catching up, never a figure of time."""
    def assertion(_: object) -> bool:
        if not finished.wait(SECONDS_ENOUGH) or told.taken != [True]:
            raise AssertionError(
                f"Expected the attempt told it ran over, it kept [{told.taken}].")

        return True

    return assertion


def _kept[T](kept: Kept[T], expected: list[T]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if kept.taken != expected:
            raise AssertionError(f"Expected {expected} kept, got {kept.taken}.")

        return True

    return assertion
