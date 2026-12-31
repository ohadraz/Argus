"""The looks a change is waited for with: when they are taken, and what ends them.

A change made and a change put back are waited for alike, so nothing here says which.
What each caller makes of the ending is `watching/test_watching.py`'s and `test_putting_back.py`'s.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Final

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from mitigation.arriving import Arrival, NotArrived, when_it_arrived

from mitigation_test.framework.builders import AClockSleptOn, an_arrival_answering

NOW: Final = datetime(2026, 11, 25, 11, 45, tzinfo=UTC)
# Any whole number of looks.
THE_TIME_ALLOWED: Final = timedelta(seconds=30)
BETWEEN_LOOKS: Final = 10.0


@pytest.mark.unit
@pytest.mark.parametrize(("answers", "ended", "slept"), [
    pytest.param([Arrival.ARRIVED], NOW, 0, id="at-once"),
    pytest.param([Arrival.STILL_ARRIVING, Arrival.STILL_ARRIVING, Arrival.ARRIVED],
                 NOW + timedelta(seconds=20), 2, id="on-a-later-look"),
    pytest.param([None, Arrival.ARRIVED], NOW + timedelta(seconds=10), 1,
                 id="after-a-read-that-failed"),
    pytest.param([Arrival.STILL_ARRIVING, Arrival.WILL_NOT_ARRIVE], NotArrived.STOPPED, 1,
                 id="stopped"),
    pytest.param([Arrival.STILL_ARRIVING, Arrival.TAKEN_BACK], NotArrived.TAKEN_BACK, 1,
                 id="taken-back"),
    pytest.param([Arrival.STILL_ARRIVING] * 4, NotArrived.RAN_OUT, 3, id="ran-out"),
    pytest.param([Arrival.STILL_ARRIVING] * 3 + [None], NotArrived.NOT_READ, 3,
                 id="not-read-at-the-end"),
    pytest.param([Arrival.STILL_ARRIVING] * 3 + [Arrival.ARRIVED], NOW + THE_TIME_ALLOWED, 3,
                 id="at-the-last-look")
])
def test_a_change_is_looked_for_at_once_and_then_every_ten_seconds(
        answers: list[Arrival | None], ended: datetime | NotArrived, slept: int) -> None:
    clock = AClockSleptOn(NOW)

    Scenario() \
        .given(has_arrived := an_arrival_answering(answers)) \
        .when(lambda: when_it_arrived(
            has_arrived, now=clock.now, sleep=clock.sleep, still_wanted=lambda: True,
            started_at=NOW, no_later_than=NOW + THE_TIME_ALLOWED
        )) \
        .then(all_of(the_answer_was(ended), _slept(clock, [BETWEEN_LOOKS] * slept)))


@pytest.mark.unit
def test_a_change_in_force_on_the_first_look_is_dated_from_when_the_wait_began() -> None:
    # Read again, the clock would date it later than it happened.
    Scenario() \
        .given(has_arrived := an_arrival_answering([Arrival.ARRIVED])) \
        .when(lambda: when_it_arrived(
            has_arrived, now=_a_clock_nobody_reads, sleep=AClockSleptOn(NOW).sleep,
            still_wanted=lambda: True, started_at=NOW, no_later_than=NOW + THE_TIME_ALLOWED
        )) \
        .then(the_answer_was(NOW))


@pytest.mark.unit
@pytest.mark.parametrize(("answers", "ended"), [
    pytest.param([Arrival.STILL_ARRIVING], NotArrived.NOBODY_WANTS_IT, id="still-arriving"),
    pytest.param([None], NotArrived.NOBODY_WANTS_IT, id="not-read"),
    pytest.param([Arrival.ARRIVED], NOW, id="in-force"),
    pytest.param([Arrival.WILL_NOT_ARRIVE], NotArrived.STOPPED, id="stopped"),
    pytest.param([Arrival.TAKEN_BACK], NotArrived.TAKEN_BACK, id="taken-back")
])
def test_a_change_nobody_wants_any_more_is_not_waited_for(
        answers: list[Arrival | None], ended: datetime | NotArrived) -> None:
    clock = AClockSleptOn(NOW)

    Scenario() \
        .given(has_arrived := an_arrival_answering(answers)) \
        .when(lambda: when_it_arrived(
            has_arrived, now=clock.now, sleep=clock.sleep, still_wanted=lambda: False,
            started_at=NOW, no_later_than=NOW + THE_TIME_ALLOWED
        )) \
        .then(all_of(the_answer_was(ended), _slept(clock, [])))


def _a_clock_nobody_reads() -> datetime:
    raise AssertionError("Expected the clock not to be read, and it was.")


def _slept(clock: AClockSleptOn, expected: list[float]) -> Assertion[object]:
    def check(_: object) -> bool:
        if clock.slept != expected:
            raise AssertionError(f"Expected sleeps of {expected}, got {clock.slept}.")

        return True

    return check
