from __future__ import annotations

import pytest
from anomaly.departing import JudgedSeries, minutes_above
from anomaly.unread import the_minutes_read, the_minutes_that_say
from argus_testkit import Scenario, the_answer_was

from anomaly_test.framework.anomaly import (
    CALM_ERROR_RATE,
    DEFAULT_THRESHOLDS,
    a_window_of,
    a_window_paged_on_the_cpu,
    with_no_cpu_read_in,
)

# The CPU where it is ordinary and where it is the incident, and half way between.
_CALM = 0.3
_UP = 0.9
_HALF_WAY_UP = 0.6

# A service broken two minutes in three, whose good minute is no recovery.
_A_FLAP = [_UP, _UP, _CALM]
_THE_FEWEST_MINUTES_OF_A_CALM = 20


def _minutes_the_cpu_is_up_in(series: JudgedSeries) -> list[bool]:
    """The minutes a series is up in where it is the CPU, a share of one core here, and
    none of any other: the calm of those is far over that or far under it."""
    the_whole_core = 1.0

    return [value is not None and _HALF_WAY_UP < value <= the_whole_core
            for value in series.values]


@pytest.mark.unit
@pytest.mark.parametrize(("error_rates", "rule_readings", "no_cpu_in", "say"), [
    pytest.param([0, 0, 0, 0], [0, 1, None, None], [2, 3], [0, 1], id="unread-since-it-was-up"),
    pytest.param([0, 0, 0, 0], [0, 1, None, 1], [2], [0, 1, 3],
                 id="unread-between-two-that-are-up"),
    pytest.param([0, 0, 1, 0], [0, 1, None, None], [2, 3], [0, 1, 2],
                 id="another-series-up-in-one"),
    pytest.param([0, 0, 0, 0], [1, 0, None, None], [2, 3], [0, 1, 2, 3],
                 id="unread-since-it-was-calm"),
    pytest.param([0, 0, 0, 0], [None, None, 0, 1], [0, 1], [0, 1, 2, 3],
                 id="unread-before-it-was-read"),
    pytest.param([0, 0, 0, 0], [0, 1, None, None], [], [0, 1, 2, 3], id="the-cpu-read-throughout"),
    pytest.param([0, 0, 0, 0], [0, 1, None, None], [0, 1, 2, 3], [0, 1, 2, 3],
                 id="the-cpu-read-nowhere"),
    pytest.param([0, 1, 0, 0], [None] * 4, [2, 3], [0, 1, 2, 3], id="a-window-read-for-no-rule"),
    pytest.param([0, 1, 0, 0], [0, 1, 1, 0], [2, 3], [0, 1, 2, 3], id="its-series-read-throughout")
])
def test_a_minute_nobody_read_says_nothing_while_the_rules_series_is_in_an_incident(
    error_rates: list[float], rule_readings: list[float | None], no_cpu_in: list[int],
    say: list[int]
) -> None:
    # A nought is calm here and a one is up, in the errors and in the rule's series.
    a_window = with_no_cpu_read_in(
        no_cpu_in,
        a_window_of(error_rates, rule_readings=rule_readings,
                    p50_ms_values=[0] * 4, p95_ms_values=[0] * 4,
                    p99_ms_values=[0] * 4, memory_bytes=[0] * 4)
    )
    half_way_up = 0.5

    Scenario() \
        .given(a_window) \
        .when(
            lambda: the_minutes_that_say(
                a_window, lambda series: minutes_above(series.values, half_way_up),
                DEFAULT_THRESHOLDS
            )
        ) \
        .then(the_answer_was([a_window[minute] for minute in say]))


@pytest.mark.unit
@pytest.mark.parametrize(("since_the_flap", "is_left_out"), [
    pytest.param([], True, id="after-one-good-minute-of-it"),
    pytest.param([_CALM], False, id="after-more-good-minutes-than-it-ever-took")
])
def test_a_flap_goes_on_until_it_is_clear_for_longer_than_it_ever_was(
    since_the_flap: list[float], *, is_left_out: bool
) -> None:
    read = [*_A_FLAP * 4, *since_the_flap]
    a_window = a_window_paged_on_the_cpu([*read, None])

    Scenario() \
        .given(a_window) \
        .when(
            lambda: the_minutes_that_say(
                a_window, _minutes_the_cpu_is_up_in, DEFAULT_THRESHOLDS
            )
        ) \
        .then(the_answer_was(a_window[:len(read)] if is_left_out else a_window))


@pytest.mark.unit
def test_two_gaps_alike_are_no_pause_the_incident_took_twice() -> None:
    # Up in every minute it was read in until its last, which is then its end: a recovery
    # from what never paused has one clear minute to show.
    readings = [_UP, _UP, None, _UP, _UP, None, _UP, _UP, _CALM, None]
    inside_the_incident = [2, 5]
    a_window = a_window_paged_on_the_cpu(readings)

    Scenario() \
        .given(a_window) \
        .when(
            lambda: the_minutes_that_say(
                a_window, _minutes_the_cpu_is_up_in, DEFAULT_THRESHOLDS
            )
        ) \
        .then(the_answer_was([bucket for minute, bucket in enumerate(a_window)
                              if minute not in inside_the_incident]))


@pytest.mark.unit
def test_twenty_clear_minutes_end_an_incident_however_long_its_pauses_were() -> None:
    some_long_pause = [_CALM] * 40
    a_window = a_window_paged_on_the_cpu([
        *[_UP, _UP, *some_long_pause] * 2, _UP, _UP,
        *[_CALM] * _THE_FEWEST_MINUTES_OF_A_CALM, None
    ])

    Scenario() \
        .given(a_window) \
        .when(
            lambda: the_minutes_that_say(
                a_window, _minutes_the_cpu_is_up_in, DEFAULT_THRESHOLDS
            )
        ) \
        .then(the_answer_was(a_window))


@pytest.mark.unit
def test_every_minute_with_neither_the_cpu_nor_the_rules_series_is_unread() -> None:
    readings = [_CALM, None, _UP, None]
    a_window = a_window_paged_on_the_cpu(readings)

    Scenario() \
        .given(a_window) \
        .when(lambda: the_minutes_read(a_window)) \
        .then(the_answer_was([a_window[0], a_window[2]]))


@pytest.mark.unit
@pytest.mark.parametrize(("rule_readings", "no_cpu_in"), [
    pytest.param([_UP, None], [], id="the-cpu-read-throughout"),
    pytest.param([_UP, None], [0, 1], id="the-cpu-read-nowhere"),
    pytest.param([None, None], [1], id="a-window-read-for-no-rule")
])
def test_a_minute_that_may_be_the_recovery_itself_is_not_an_unread_one(
    rule_readings: list[float | None], no_cpu_in: list[int]
) -> None:
    a_window = with_no_cpu_read_in(
        no_cpu_in,
        a_window_of([CALM_ERROR_RATE] * len(rule_readings), rule_readings=rule_readings)
    )

    Scenario() \
        .given(a_window) \
        .when(lambda: the_minutes_read(a_window)) \
        .then(the_answer_was(a_window))
