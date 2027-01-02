"""Waiting, a bounded while, for people to have been told about an incident.

A write-up says when people were first told, and it can only say what the
relay has recorded by the time it reads. The relay is a process of its own that
looks at the log every few seconds, so an incident over within seconds is read
before it has been told about - and written up as one nobody heard of. These
hold the wait that closes that race: asked of a reader's place, never longer
than its bound, and not at all with a bound of nothing.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator

import pytest
from argus_testkit import Assertion, Scenario, all_of, one_record_was_logged
from orchestrator.first_told import ASKED_EVERY_SECONDS, waiting_to_have_told

SOME_INCIDENT = "7d2c55e1-0000-4000-8000-0000000000aa"

# Long enough for several looks, which the cases that wait take - and between
# two of them, so the last sleep has to be cut short to stop at the bound.
SOME_BOUND_SECONDS = ASKED_EVERY_SECONDS * 10.5
NO_BOUND_AT_ALL = 0.0


@pytest.mark.unit
def test_a_reader_already_past_the_incident_is_asked_once_and_not_waited_for() -> None:
    asked: list[str] = []
    slept: list[float] = []

    Scenario() \
        .when(
            lambda: waiting_to_have_told(_a_reader_answering(asked, [True]),
                                         SOME_BOUND_SECONDS,
                                         now=_a_clock_moved_by(slept),
                                         sleep=slept.append)(SOME_INCIDENT)
        ) \
        .then(all_of(
            _it_asked_about(asked, [SOME_INCIDENT]),
            _it_slept(slept, [])
        ))


@pytest.mark.unit
def test_a_reader_still_behind_is_asked_again_until_it_has_passed() -> None:
    asked: list[str] = []
    slept: list[float] = []

    Scenario() \
        .when(
            lambda: waiting_to_have_told(_a_reader_answering(asked, [False, False, True]),
                                         SOME_BOUND_SECONDS,
                                         now=_a_clock_moved_by(slept),
                                         sleep=slept.append)(SOME_INCIDENT)
        ) \
        .then(all_of(
            _it_asked_about(asked, [SOME_INCIDENT] * 3),
            _it_slept(slept, [ASKED_EVERY_SECONDS] * 2)
        ))


@pytest.mark.unit
def test_a_reader_that_never_catches_up_is_given_up_on_at_the_bound_and_it_is_logged(
        caplog: pytest.LogCaptureFixture) -> None:
    # Given up on rather than failed: the write-up goes ahead from what the
    # record holds - no post, where none was accepted. Unsaid, a document that
    # says nobody was told would have nothing beside it to say why.
    asked: list[str] = []
    slept: list[float] = []

    Scenario() \
        .when(
            lambda: waiting_to_have_told(_a_reader_answering(asked, None),
                                         SOME_BOUND_SECONDS,
                                         now=_a_clock_moved_by(slept),
                                         sleep=slept.append)(SOME_INCIDENT)
        ) \
        .then(all_of(
            _it_waited_out_the_bound(slept, SOME_BOUND_SECONDS),
            one_record_was_logged(caplog, "orchestrator.first_told", logging.WARNING,
                                  "the channel had not been told in time, writing up without it",
                                  {"waited_seconds": SOME_BOUND_SECONDS})
        ))


@pytest.mark.unit
def test_a_bound_of_nothing_asks_nothing_and_logs_nothing(
        caplog: pytest.LogCaptureFixture) -> None:
    # Where no relay runs, a deployment sets the bound to nothing, and the
    # write-up neither asks a reader that does not exist nor waits for one.
    asked: list[str] = []
    slept: list[float] = []

    Scenario() \
        .when(
            lambda: waiting_to_have_told(_a_reader_answering(asked, [False]),
                                         NO_BOUND_AT_ALL,
                                         now=_a_clock_moved_by(slept),
                                         sleep=slept.append)(SOME_INCIDENT)
        ) \
        .then(all_of(
            _it_asked_about(asked, []),
            _it_slept(slept, []),
            _nothing_was_logged(caplog)
        ))


def _a_reader_answering(asked: list[str],
                        answers: list[bool] | None) -> Callable[[str], bool]:
    """A reader's place, noting each incident asked about in `asked` and
    answering from `answers` in turn - or never past, where there are none."""
    answered: Iterator[bool] = iter(answers) if answers is not None else iter(())

    def has_passed(incident_id: str) -> bool:
        asked.append(incident_id)

        return next(answered, False)

    return has_passed


def _a_clock_moved_by(slept: list[float]) -> Callable[[], float]:
    """A clock that reads as much time gone as has been slept, and no more."""
    return lambda: sum(slept)


def _nothing_was_logged(caplog: pytest.LogCaptureFixture) -> Assertion[None]:
    def assertion(_: None) -> bool:
        if caplog.messages:
            raise AssertionError(f"Expected nothing to be logged, and this was: "
                                 f"{caplog.messages}.")

        return True

    return assertion


def _it_asked_about(asked: list[str], expected: list[str]) -> Assertion[None]:
    def assertion(_: None) -> bool:
        if asked != expected:
            raise AssertionError(f"Expected the reader asked about {expected}, and it "
                                 f"was asked about {asked}.")

        return True

    return assertion


def _it_slept(slept: list[float], expected: list[float]) -> Assertion[None]:
    def assertion(_: None) -> bool:
        if slept != expected:
            raise AssertionError(f"Expected the wait to sleep {expected}, and it slept "
                                 f"{slept}.")

        return True

    return assertion


def _it_waited_out_the_bound(slept: list[float], bound: float) -> Assertion[None]:
    """That it waited out the bound, to within one look, and not past it."""
    def assertion(_: None) -> bool:
        if not bound - ASKED_EVERY_SECONDS < sum(slept) <= bound:
            raise AssertionError(f"Expected the wait to give up within a look of "
                                 f"[{bound}]s and no later, and it slept {slept}.")

        return True

    return assertion
