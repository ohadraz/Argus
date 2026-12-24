"""The relay's loop: when it looks at the log again, and when it waits first.

What one look says and where it leaves the place is `test_relaying.py`'s. Here
is only what comes between two looks. The loop never returns, so it is driven
through its sleep, which ends it.
"""

from __future__ import annotations

import logging
from unittest.mock import Mock, create_autospec

import pytest
from argus_testkit import (
    Kept,
    Scenario,
    a_sleep_that_ends_the_loop,
    attempting,
    dont_care_sleep,
    one_record_was_logged,
    these_were_collected,
)
from communication.relaying import Relay
from communication.watching import watch_forever
from postgres import StoreUnavailable

# One look at the log, beside the pauses in what a loop did.
LOOKED = "looked"

# Where the relay's loop says what it met.
THE_RELAY = "communication.watching"


@pytest.mark.unit
def test_the_relay_looks_again_at_once_after_saying_something_and_pauses_after_nothing() -> None:
    # A pause after every look would add itself to each batch of a backlog, and
    # no pause at all would ask the database without end while nothing happens.
    some_pause = 1.5
    some_lines_said = 3
    nothing_said = 0
    happened = Kept[str | float]()

    Scenario() \
        .given(a_relay := _a_relay_that_says([some_lines_said, nothing_said], happened)) \
        .when(attempting(lambda: watch_forever(a_relay, some_pause,
                                               sleep=a_sleep_that_ends_the_loop(happened.take)))) \
        .then(these_were_collected(happened, [LOOKED, LOOKED, some_pause]))


@pytest.mark.unit
def test_a_look_the_database_failed_is_slept_off() -> None:
    # A database that failed a look - a deadlock with whoever was emptying the
    # tables, a restart under the relay - has usually stopped failing by the
    # next. A relay that died of it would leave every incident after it unheard
    # of until something restarted it, and in the e2e stack nothing does.
    some_pause = 1.5
    happened = Kept[str | float]()

    Scenario() \
        .given(a_relay := _a_relay_the_database_failed()) \
        .when(attempting(lambda: watch_forever(a_relay, some_pause,
                                               sleep=a_sleep_that_ends_the_loop(happened.take)))) \
        .then(these_were_collected(happened, [some_pause]))


@pytest.mark.unit
def test_a_look_the_database_failed_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A warning rather than an error: nobody has to act. The next look starts
    # from the place the last one kept.
    dont_care_pause = 1.5

    Scenario() \
        .given(a_relay := _a_relay_the_database_failed()) \
        .when(attempting(lambda: watch_forever(
            a_relay, dont_care_pause, sleep=a_sleep_that_ends_the_loop(dont_care_sleep)))) \
        .then(one_record_was_logged(caplog, THE_RELAY, logging.WARNING, "relaying failed",
                                    failure=StoreUnavailable))


def _a_relay_that_says(lines: list[int], happened: Kept[str | float]) -> Mock:
    """A relay that says the next of `lines` on each look, and fails once there
    are no more, so a loop that never pauses ends too."""
    left = iter(lines)

    def say_what_is_new() -> int:
        said = next(left)
        happened.take(LOOKED)

        return said

    relay: Mock = create_autospec(Relay, instance=True)
    relay.say_what_is_new.side_effect = say_what_is_new

    return relay


def _a_relay_the_database_failed() -> Mock:
    """A relay whose look at the log the database could not answer."""
    relay: Mock = create_autospec(Relay, instance=True)
    relay.say_what_is_new.side_effect = StoreUnavailable("the database could not be reached",
                                                         sqlstate=None)

    return relay
