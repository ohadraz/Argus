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
from communication.watching import watch_forever
from core import new_id
from incident_events import UnreadableEvent
from incident_record import Backlog, Place
from incident_record.repository import events
from postgres import StoreUnavailable

from communication_test.framework.builders import (
    a_destination_that_takes_everything,
    three_steps_of,
)

# One look at the log, beside the pauses in what a loop did.
LOOKED = "looked"

# Where the relay's loop says what it met.
THE_RELAY = "communication.watching"


@pytest.mark.unit
def test_the_relay_looks_again_at_once_after_saying_something_and_pauses_after_nothing() -> None:
    # A pause after every look would add itself to each batch of a backlog, and
    # no pause at all would ask the database without end while nothing happens.
    some_pause = 1.5
    happened = Kept[str | float]()
    a_backlog = _a_backlog_of([_three_steps_recorded(), []], happened)

    Scenario() \
        .given(a_backlog) \
        .when(attempting(lambda: watch_forever(a_backlog, _a_place(),
                                               a_destination_that_takes_everything(),
                                               some_pause,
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
        .when(attempting(lambda: watch_forever(_a_backlog_the_database_failed(), _a_place(),
                                               a_destination_that_takes_everything(),
                                               some_pause,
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
        .when(attempting(lambda: watch_forever(
            _a_backlog_the_database_failed(), _a_place(), a_destination_that_takes_everything(),
            dont_care_pause, sleep=a_sleep_that_ends_the_loop(dont_care_sleep)))) \
        .then(one_record_was_logged(caplog, THE_RELAY, logging.WARNING, "relaying failed",
                                    failure=StoreUnavailable))


def _three_steps_recorded() -> list[events.RecordedEvent | UnreadableEvent]:
    return [events.RecordedEvent(seq=seq, event=event)
            for seq, event in enumerate(three_steps_of(new_id()), start=1)]


def _a_backlog_of(batches: list[list[events.RecordedEvent | UnreadableEvent]],
                  happened: Kept[str | float]) -> Mock:
    """A log that answers each look with the next of `batches`, and fails once
    there are no more, so a loop that never pauses ends too."""
    left = iter(batches)

    def following(_since: int, _batch: int) -> list[events.RecordedEvent | UnreadableEvent]:
        found = next(left)
        happened.take(LOOKED)

        return found

    backlog: Mock = create_autospec(Backlog, instance=True, side_effect=following)

    return backlog


def _a_backlog_the_database_failed() -> Mock:
    """A log the database could not be asked."""
    backlog: Mock = create_autospec(
        Backlog, instance=True,
        side_effect=StoreUnavailable("the database could not be reached", sqlstate=None)
    )

    return backlog


def _a_place() -> Mock:
    place: Mock = create_autospec(Place, instance=True)
    place.where.return_value = 0

    return place
