"""Several loops in one process.

Each runs on a thread of its own, and the first to stop takes the process down
with it - a process doing half its work would leave the other half undone and
say nothing of it.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from typing import Final, NoReturn

import pytest
from argus_testkit import (
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    these_were_collected,
)
from background_loop import side_by_side

from background_loop_test.framework.signals import (
    answered_as_it_is_heard,
    it_is_answered_while_the_main_thread_waits,
)

# How long, in seconds, one loop waits for the other to have started, which it has
# at once. Only there so that a loop never started fails its case, not the suite.
LONG_ENOUGH_TO_START: Final = 5.0


@pytest.fixture
def released() -> Iterator[threading.Event]:
    """What lets a loop that never stops of its own accord stop once the test
    is done, so no thread outlives the test that started it."""
    release = threading.Event()

    yield release

    release.set()


@pytest.mark.unit
def test_side_by_side_raises_what_the_first_to_stop_raised_and_no_other_holds_the_process_up(
        released: threading.Event) -> None:
    # None of them returns, so one that stops has failed - and the process goes
    # down with it rather than understanding without answering, or the other
    # way about. An interpreter that is ending waits for every thread that is no
    # daemon, so the one still going has to be one or the process never ends.
    the_other_goes_on = threading.Event()
    still_going_is_a_daemon = Kept[bool]()

    def stops_once_the_other_goes_on() -> NoReturn:
        the_other_goes_on.wait(LONG_ENOUGH_TO_START)

        raise ConnectionError("the database could not be reached")

    def goes_on_until_the_test_is_done() -> NoReturn:
        still_going_is_a_daemon.take(threading.current_thread().daemon)
        the_other_goes_on.set()
        released.wait()

        raise _TheTestIsDone

    Scenario() \
        .when(attempting(lambda: side_by_side(goes_on_until_the_test_is_done,
                                              stops_once_the_other_goes_on))) \
        .then(all_of(
            an_error_was_raised(ConnectionError),
            these_were_collected(still_going_is_a_daemon, [True])
        ))


@pytest.mark.unit
def test_a_signal_is_answered_while_every_loop_goes_on() -> None:
    # A process is stopped by its signal, and what it still has to say is written
    # out in answer to it. Only the thread that waits for the loops answers one, so
    # a wait nothing ends would leave the process deaf until it was killed.
    answered_meanwhile = Kept[bool]()

    with answered_as_it_is_heard() as answered:
        def goes_on_until_it_was_answered() -> NoReturn:
            answered_meanwhile.take(it_is_answered_while_the_main_thread_waits(answered))

            raise _TheTestIsDone

        Scenario() \
            .given(answered) \
            .when(attempting(lambda: side_by_side(goes_on_until_it_was_answered))) \
            .then(these_were_collected(answered_meanwhile, [True]))


class _TheTestIsDone(Exception):
    """What a loop raises once its test lets it go - read by nobody, since the
    test has its answer by then."""
