"""Waiting, as a process starts, for what it cannot start without.

Asked again for as long as it fails of something that passes, so that an outage
does not end a process that is only started again so many times. Anything else
is raised at once.
"""

from __future__ import annotations

import logging
from unittest.mock import Mock

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    nothing_was_collected,
    one_record_was_logged,
    the_answer_was,
    these_were_collected,
)
from background_loop import once_it_answers

# Where the wait says what it met.
THE_WAIT = "background_loop.starting"

SOME_ANSWER = "some answer"
SOME_QUESTION = "opening the database"
DONT_CARE_QUESTION = "opening the database"
SOME_PAUSE = 2.5
DONT_CARE_PAUSE = 2.5


@pytest.mark.unit
def test_it_is_asked_again_after_a_wait_until_it_answers() -> None:
    waited = Kept[float]()
    twice_out_of_reach = [_OutOfReach(), _OutOfReach()]

    Scenario() \
        .given(ask := Mock(side_effect=[*twice_out_of_reach, SOME_ANSWER])) \
        .when(lambda: once_it_answers(ask, called=DONT_CARE_QUESTION, pause=SOME_PAUSE,
                                      transient=(_OutOfReach,), sleep=waited.take)) \
        .then(all_of(
            the_answer_was(SOME_ANSWER),
            these_were_collected(waited, [SOME_PAUSE] * len(twice_out_of_reach))
        ))


@pytest.mark.unit
def test_what_is_waited_for_is_said_as_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    # The one sign of a password that is wrong, which a database's pool cannot
    # tell from a database that is down: the process waits, and says so.
    dont_care_wait = Kept[float]()

    Scenario() \
        .given(ask := Mock(side_effect=[_OutOfReach(), SOME_ANSWER])) \
        .when(lambda: once_it_answers(ask, called=SOME_QUESTION, pause=DONT_CARE_PAUSE,
                                      transient=(_OutOfReach,), sleep=dont_care_wait.take)) \
        .then(one_record_was_logged(caplog, THE_WAIT, logging.WARNING, "not answered yet",
                                    {"called": SOME_QUESTION}, failure=_OutOfReach))


@pytest.mark.unit
def test_any_other_failure_is_raised_at_once(caplog: pytest.LogCaptureFixture) -> None:
    # A database that holds no schema holds none a minute later, and the process
    # is to end with its sentence.
    waited = Kept[float]()

    Scenario() \
        .given(ask := Mock(side_effect=[_NotToBeWaitedFor(), SOME_ANSWER])) \
        .when(attempting(lambda: once_it_answers(ask, called=DONT_CARE_QUESTION,
                                                 pause=DONT_CARE_PAUSE, transient=(_OutOfReach,),
                                                 sleep=waited.take))) \
        .then(all_of(
            an_error_was_raised(_NotToBeWaitedFor),
            nothing_was_collected(waited),
            _nothing_was_said(caplog)
        ))


class _OutOfReach(Exception):
    """A failure the caller names as one that passes by itself."""


class _NotToBeWaitedFor(Exception):
    """A failure nobody named."""


def _nothing_was_said(caplog: pytest.LogCaptureFixture) -> Assertion[object]:
    def assertion(_: object) -> bool:
        said = [record.getMessage() for record in caplog.records if record.name == THE_WAIT]

        if said:
            raise AssertionError(f"Expected nothing to be said of the wait, got {said}.")

        return True

    return assertion
