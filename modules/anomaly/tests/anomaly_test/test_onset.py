from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from anomaly import (
    earliest_bucket_is_anomalous,
    find_onset,
    has_a_departure_in_it,
    has_recovered_since,
    its_calm_was_read,
    the_end_of_the_onset,
    where_a_line_seldom_passed_was_passed,
    where_the_level_was_left,
    where_the_rules_line_was_passed,
)
from argus_testkit import Assertion, Scenario, the_answer_was
from core import to_iso
from evidence_contract import MetricBucket, RuleLine

from anomaly_test.framework.anomaly import (
    CALM_ERROR_RATE,
    CALM_MINUTES,
    CALM_P95_MS,
    DEFAULT_THRESHOLDS,
    a_window_departing_from,
    a_window_of,
    a_window_paged_on_the_cpu,
)
from anomaly_test.framework.windows import A_FULL_WINDOW_MINUTES, a_window_failing_at

# An onset dated to its minute, and one stated to its second a little way into
# that minute.
SOME_ONSET_MINUTE = datetime(2026, 9, 4, 22, 15, tzinfo=UTC)
SOME_ONSET_SECOND = SOME_ONSET_MINUTE + timedelta(seconds=35)

# The rates the same departure is staged around: half a percent, and eight.
SOME_LOW_STEADY_RATE = 0.005
SOME_HIGH_STEADY_RATE = 0.08

# A rule that pages over a tenth of the requests failing, and a service's rate on
# either side of it.
SOME_LINE = RuleLine(at=0.1, fires_on_it=False)
A_RATE_UNDER_ITS_LINE = 0.01
A_RATE_PAST_ITS_LINE = 0.3

# How few minutes are too few to be a calm, restated from the spec (§16) - and an
# incident long enough that a window holding it, a calm and as much again is past
# its line for most of its minutes.
FEWEST_CALM_MINUTES = 20
MINUTES_OF_AN_EARLIER_INCIDENT = 30

# How seldom a line has to be passed for passing it to be an incident, restated from the
# spec (§16): in one minute of this many.
SELDOM_IS_ONE_MINUTE_IN = 50

# How many minutes side by side past the line are an incident that came and went, restated
# from the spec (§16).
A_RUN_THAT_WAS_AN_INCIDENT = 10

# A calm p95 and one half again as slow, and the length of the windows that hold more
# of a slowdown than of the calm before it.
SOME_CALM_P95_MS = 200
SOME_SLOW_P95_MS = 300
MINUTES_OF_A_WINDOW_MOSTLY_SLOW = 300

# A hundred minutes of a p95 that is never the same two minutes running, whose bar
# stands low enough for a small slowdown to pass it.
A_CALM_THAT_WOBBLES = [200, 210, 220, 230] * 25

# Memory, and a rule's own series, before and after a change that stays.
SOME_CALM_MEMORY_BYTES = 400 * 1024**2
SOME_RAISED_MEMORY_BYTES = 600 * 1024**2
A_CALM_READING = 0.1
A_RAISED_READING = 0.2
A_LINE_NEITHER_PASSES = RuleLine(at=0.5, fires_on_it=False)

# A rule on the CPU, and a gap in what the platform reports of it: longer than the
# twenty calm minutes that end an incident dated on the rule's series alone.
THE_CPUS_LINE = RuleLine(at=0.8, fires_on_it=False)
MINUTES_OF_A_GAP = 25

# The services that fail only now and then: how often a request of theirs fails with
# nothing wrong, how many a minute they answer, and what an incident fails.
FAILING_NOW_AND_THEN = [0.0005, 0.005]
FEWER_AND_MORE_REQUESTS = [30, 200]
AN_INCIDENTS_RATE = 0.3
MINUTES_OF_AN_INCIDENT = 10

# A calm half as long again as the fewest minutes that are one.
MINUTES_OF_A_CALM = 30

# How many windows each is asked of, how many of them may say the wrong thing, and
# how many where the paging rule's own series is judged beside the rest (§16).
HOW_MANY_WINDOWS = 40
A_FEW_OF_THEM = 3
A_FEW_OF_THEM_WITH_THE_RULES_SERIES = 8


def _calm_then_slow(calm_minutes: int) -> list[int]:
    """A window's p95s: calm for `calm_minutes`, and slow for the rest of it."""
    return [SOME_CALM_P95_MS] * calm_minutes \
        + [SOME_SLOW_P95_MS] * (MINUTES_OF_A_WINDOW_MOSTLY_SLOW - calm_minutes)


@pytest.mark.unit
def test_find_onset_reports_the_first_minute_that_departs_from_a_steady_rate() -> None:
    some_steady_rate = 0.01                            # -> 1% error rate - normal
    some_degradation_rate = some_steady_rate * 9       # -> 9% error rate - escalation
    dont_care_worse_rate = some_steady_rate * 18       # -> 18%, shape only - worse...
    some_calm_subwindow = [some_steady_rate] * CALM_MINUTES
    a_window = a_window_of(
        some_calm_subwindow + [some_degradation_rate, dont_care_worse_rate]
    )

    first_departing_bucket = a_window[len(some_calm_subwindow)]

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(first_departing_bucket.bucket_id)
        )


@pytest.mark.unit
def test_find_onset_reports_nothing_when_the_whole_window_is_steady() -> None:
    some_steady_rate = 0.01
    a_window = a_window_of([some_steady_rate] * (CALM_MINUTES + 2))

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _no_onset_was_found()
        )


@pytest.mark.unit
def test_find_onset_reports_nothing_for_an_empty_window() -> None:
    empty_window: list[MetricBucket] = []

    Scenario() \
        .given(
            empty_window
        ) \
        .when(
            lambda: find_onset(empty_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _no_onset_was_found()
        )


@pytest.mark.unit
@pytest.mark.parametrize(("onset", "ends"), [
    (SOME_ONSET_MINUTE, SOME_ONSET_MINUTE + timedelta(minutes=1)),
    (SOME_ONSET_SECOND, SOME_ONSET_SECOND)
], ids=["dated-to-its-minute", "dated-to-its-second"])
def test_an_onset_dated_to_its_minute_ends_with_it_and_one_dated_to_its_second_at_itself(
        onset: datetime, ends: datetime) -> None:
    # The latest instant a change can have come and begun the incident. A
    # measured onset is the minute the metrics date it to, and a flag switched
    # on a few seconds into a minute breaks that minute; an onset an alert
    # stated to its second is that instant, and a change after it came after.
    Scenario() \
        .given(onset) \
        .when(
            lambda: the_end_of_the_onset(onset)
        ) \
        .then(
            the_answer_was(ends)
        )


@pytest.mark.unit
@pytest.mark.parametrize("steady_rate", [SOME_LOW_STEADY_RATE, SOME_HIGH_STEADY_RATE],
                         ids=["idling-at-a-low-rate", "idling-at-a-high-rate"])
def test_find_onset_catches_the_same_shape_at_a_low_and_at_a_high_steady_rate(
        steady_rate: float) -> None:
    # The point of measuring in the baseline's own spread: a service that idles
    # at 0.5% errors and one that idles at 8% are both judged against
    # themselves, so one configured setting works for both.
    a_window = a_window_departing_from(steady_rate)

    first_departing_bucket = a_window[CALM_MINUTES]

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(first_departing_bucket.bucket_id)
        )


@pytest.mark.unit
def test_the_earliest_bucket_is_anomalous_when_the_window_opens_at_its_worst_minute() -> None:
    # No calm stretch is visible: the window opens mid-incident and decays, so
    # the onset is off the left edge and the next iteration must reach back.
    some_declining_rates_from_a_peak = [0.30, 0.28, 0.25, 0.21, 0.20, 0.19]
    a_window_opening_mid_incident = a_window_of(some_declining_rates_from_a_peak)

    Scenario() \
        .given(
            a_window_opening_mid_incident
        ) \
        .when(
            lambda: earliest_bucket_is_anomalous(a_window_opening_mid_incident, DEFAULT_THRESHOLDS)
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_the_earliest_bucket_is_not_anomalous_when_the_window_opens_calm() -> None:
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 9
    some_calm_subwindow = [some_steady_rate] * CALM_MINUTES
    a_window = a_window_of(some_calm_subwindow + [some_degradation_rate])

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: earliest_bucket_is_anomalous(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
def test_find_onset_ignores_a_minute_that_departs_alone() -> None:
    # An incident is a state the service is in, so it is still there the minute
    # after. A measurement that departs by itself has already recovered by then
    # - anchoring the whole investigation on it points every window at a minute
    # nothing happened in.
    some_steady_rate = 0.01
    dont_care_spike_rate = some_steady_rate * 30
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES
        + [dont_care_spike_rate]
        + [some_steady_rate] * 4
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _no_onset_was_found()
        )


@pytest.mark.unit
def test_find_onset_reports_a_departure_that_is_still_going_when_the_window_ends() -> None:
    # An incident a minute old has not failed to persist - it has not yet been
    # given the chance. The window ending is not evidence of recovery.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_window = a_window_of([some_steady_rate] * CALM_MINUTES + [some_degradation_rate])

    last_bucket = a_window[-1]

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(last_bucket.bucket_id)
        )


@pytest.mark.unit
def test_find_onset_dates_a_climb_from_where_it_began_rather_than_where_it_got_bad() -> None:
    # The case the window's lowest half by value cannot see: on a ramp, that
    # half *is* the early climb, so the baseline rises with the fault and the
    # spread derived from it is the slope. Measured against it alone, nothing
    # here departs at all: its bar stands at 2030ms and the peak is 2000ms. The
    # window's own opening is still calm, and that is what dates it.
    a_calm_stretch = [CALM_P95_MS] * 10
    a_continuous_climb = [CALM_P95_MS + 60 * (minute + 1) for minute in range(30)]
    some_p95s = a_calm_stretch + a_continuous_climb
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(some_p95s), some_p95s
    )

    # The flat opening's bar rests on departing's floor: 0.4 x 200 is 80 of
    # spread, and three of those above the 200ms baseline put the bar at 440.
    # The climb's first four minutes - 260, 320, 380 and 440 - stay at or under
    # it, so the opening dates the climb from the fifth.
    climb_minutes_the_openings_bar_holds = 4
    a_minute_at_the_start_of_the_climb = a_window[
        len(a_calm_stretch) + climb_minutes_the_openings_bar_holds
    ]

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_minute_at_the_start_of_the_climb.bucket_id)
        )


@pytest.mark.unit
def test_find_onset_takes_the_earlier_minute_where_both_calm_stretches_date_a_climb() -> None:
    # A climb longer than the calm before it, so the window's lowest half holds
    # some of it and its bar stands at 800: that half finds the minute at 820, and
    # followed back it dates the climb from the minute at 300. The opening is calm
    # throughout and its bar stands at 440: it finds the minute at 460, and followed
    # back that is the minute at 420, six minutes later.
    the_p95_the_lowest_half_dates_it_at = CALM_P95_MS + 100
    a_calm_stretch = [CALM_P95_MS] * 20
    a_slow_climb = [CALM_P95_MS + 20 * (minute + 1) for minute in range(40)]
    some_p95s = a_calm_stretch + a_slow_climb
    a_window = a_window_of([CALM_ERROR_RATE] * len(some_p95s), some_p95s)

    where_the_lowest_half_dates_it = a_window[
        some_p95s.index(the_p95_the_lowest_half_dates_it_at)
    ]

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(where_the_lowest_half_dates_it.bucket_id)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("p95s", "began_at"), [
    pytest.param([*A_CALM_THAT_WOBBLES, *[320] * 20, *[250] * 3, *[320] * 20, *[250] * 5,
                  *[320] * 8],
                 len(A_CALM_THAT_WOBBLES), id="a small slowdown with two dips in it"),
    pytest.param([*A_CALM_THAT_WOBBLES, *[320] * 30, *[250] * (FEWEST_CALM_MINUTES - 1),
                  *[320] * 8],
                 len(A_CALM_THAT_WOBBLES), id="a dip one minute short of a calm"),
    pytest.param([*A_CALM_THAT_WOBBLES, *[320] * 30, *[250] * FEWEST_CALM_MINUTES, *[320] * 8],
                 len(A_CALM_THAT_WOBBLES) + 30 + FEWEST_CALM_MINUTES,
                 id="a calm between two incidents"),
    pytest.param([200] * 200 + [300] * 10 + [200] * 5 + [300] * 5, 200,
                 id="a few minutes old with a dip in them"),
    pytest.param([200] * 50 + [1000] * 310, 50, id="five times as slow since the first hour")
])
def test_an_incident_is_dated_from_where_its_series_left_the_level_it_had_kept(
    p95s: list[int], began_at: int
) -> None:
    # Both calm stretches hold minutes of an incident as long as they are, so the bar
    # stands inside it and the latest run past the bar begins at the last dip. Only
    # twenty clear minutes end an incident, here as everywhere.
    a_window = a_window_of([CALM_ERROR_RATE] * len(p95s), p95s)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[began_at].bucket_id)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("p95s", "memory", "began_at"), [
    pytest.param([200] * 100 + [300] * 200 + [900] * 30, None, 300,
                 id="a step after a smaller one"),
    pytest.param([200] * 100 + [300] * 140 + [300 + 5 * (minute + 1) for minute in range(60)],
                 None, 268, id="a climb after a step"),
    pytest.param([200] * 150 + [200 + 2 * (minute + 1) for minute in range(60)],
                 [SOME_CALM_MEMORY_BYTES] * 30 + [SOME_RAISED_MEMORY_BYTES] * 180, 180,
                 id="a climb after another series moved")
])
def test_an_incident_is_not_dated_from_a_harmless_change_hours_before_it(
    p95s: list[int], memory: list[int] | None, began_at: int
) -> None:
    # A new version that takes half again the memory moved its series for good, and
    # what broke hours later did not begin there.
    a_window = a_window_of([CALM_ERROR_RATE] * len(p95s), p95s, memory)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[began_at].bucket_id)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("p95s", "left_at"), [
    pytest.param(_calm_then_slow(60), 60, id="slow for four hours of five"),
    pytest.param(_calm_then_slow(FEWEST_CALM_MINUTES), FEWEST_CALM_MINUTES,
                 id="as few calm minutes as a level is read from"),
    pytest.param(_calm_then_slow(FEWEST_CALM_MINUTES - 1), FEWEST_CALM_MINUTES,
                 id="one calm minute fewer"),
    pytest.param(_calm_then_slow(10), FEWEST_CALM_MINUTES, id="ten calm minutes"),
    pytest.param([200] * 100 + [300] * 200 + [200] * (FEWEST_CALM_MINUTES - 1), 100,
                 id="clear at the end but not for a calm"),
    pytest.param([200] * 60 + [300] * 60 + [200] * (FEWEST_CALM_MINUTES - 1) + [300] * 160, 60,
                 id="a pause short of a calm"),
    pytest.param([200] * 60 + [300] * 60 + [200] * FEWEST_CALM_MINUTES + [300] * 160,
                 120 + FEWEST_CALM_MINUTES, id="a calm on the way"),
    pytest.param([200] * 40 + [300] * 30 + [200] * 60 + [300] * 240, 130,
                 id="an earlier incident that ended"),
    pytest.param([200] * 40 + [500] * 60 + [200] * FEWEST_CALM_MINUTES + [300] * 180,
                 100 + FEWEST_CALM_MINUTES,
                 id="an earlier, worse incident as long as the calm around it"),
    pytest.param([200] * 60 + [300, 300, 200] * 80, 60, id="slow two minutes of three"),
    pytest.param([200] * 57 + [300] + [200] * 2 + [300] * 240, 60, id="a stray before it"),
    pytest.param([200] * 50 + [300] * 2 + [200] * 10 + [300] * 240, 62,
                 id="two strays before it")
])
def test_an_incident_as_long_as_the_calm_is_dated_from_where_the_level_was_left(
    p95s: list[int], left_at: int
) -> None:
    # Once an incident fills about half the window nothing departs, and the alarm was
    # closed as false over hours of a slowdown whose start the window still shows.
    a_window = a_window_of([CALM_ERROR_RATE] * len(p95s), p95s)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_the_level_was_left(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[left_at].bucket_id)
        )


@pytest.mark.unit
@pytest.mark.parametrize("p95s", [
    pytest.param([200] * 100 + [300] * 200 + [200] * FEWEST_CALM_MINUTES,
                 id="back at it for a calm"),
    pytest.param(_calm_then_slow(9), id="too little calm to know it"),
    pytest.param([200] * 60 + [300, 200] * 120, id="away every other minute"),
    pytest.param([200] * 60 + [300] * 20 + ([240] * 9 + [300]) * 20 + [240] * 9,
                 id="away one minute in ten"),
    pytest.param([200] * 280 + [300] * 5 + [200] * 14 + [300], id="away only at the end")
])
def test_a_level_a_series_came_back_to_or_never_kept_was_not_left(p95s: list[int]) -> None:
    a_window = a_window_of([CALM_ERROR_RATE] * len(p95s), p95s)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_the_level_was_left(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _no_onset_was_found()
        )


@pytest.mark.unit
def test_a_level_left_hours_ago_is_asked_of_every_series_where_no_rules_is_read() -> None:
    calm_minutes = 60
    a_window = a_window_of(
        [CALM_ERROR_RATE] * MINUTES_OF_A_WINDOW_MOSTLY_SLOW,
        memory_bytes=_memory_raised_after(calm_minutes)
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_the_level_was_left(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[calm_minutes].bucket_id)
        )


@pytest.mark.unit
def test_a_level_left_hours_ago_is_asked_of_the_rules_series_alone_where_it_is_read() -> None:
    # The alarm is about the rule's own series. Memory that a new version raised for
    # good four hours ago is no reason to investigate a false alarm of now.
    a_window = a_window_of(
        [CALM_ERROR_RATE] * MINUTES_OF_A_WINDOW_MOSTLY_SLOW,
        memory_bytes=_memory_raised_after(60),
        rule_readings=[A_CALM_READING] * MINUTES_OF_A_WINDOW_MOSTLY_SLOW,
        line=A_LINE_NEITHER_PASSES
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_the_level_was_left(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _no_onset_was_found()
        )


@pytest.mark.unit
def test_the_level_the_rules_own_series_left_dates_the_incident_short_of_its_line() -> None:
    calm_minutes = 60
    a_window = a_window_of(
        [CALM_ERROR_RATE] * MINUTES_OF_A_WINDOW_MOSTLY_SLOW,
        rule_readings=[A_CALM_READING] * calm_minutes
        + [A_RAISED_READING] * (MINUTES_OF_A_WINDOW_MOSTLY_SLOW - calm_minutes),
        line=A_LINE_NEITHER_PASSES
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_the_level_was_left(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[calm_minutes].bucket_id)
        )


@pytest.mark.unit
@pytest.mark.parametrize("since_it_rose", [
    pytest.param([A_RAISED_READING, None, *[A_RAISED_READING] * 8], id="in-its-second-minute"),
    pytest.param([A_RAISED_READING, None, None], id="in-every-minute-since-its-first")
])
def test_an_incident_in_the_cpu_is_dated_from_where_it_rose_though_minutes_of_it_went_unread(
    since_it_rose: list[float | None]
) -> None:
    # Read as calm, the unread minute left the first of the incident standing alone, and
    # one minute alone is no onset: the incident was dated after it, or not at all.
    readings = [A_CALM_READING] * FEWEST_CALM_MINUTES + since_it_rose
    a_window = a_window_paged_on_the_cpu(readings, A_LINE_NEITHER_PASSES)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[FEWEST_CALM_MINUTES].bucket_id)
        )


@pytest.mark.unit
def test_a_flap_is_dated_from_its_start_though_it_went_unread_after_a_good_minute() -> None:
    # One good minute in three ends nothing. Taken for the end, the gap after it was a
    # calm, and the incident began where the readings came back.
    calm_minutes = 200
    a_flap = [0.95, 0.95, 0.3]
    a_window = a_window_paged_on_the_cpu([
        *[0.3] * calm_minutes, *a_flap * 20, *[None] * MINUTES_OF_A_GAP, *a_flap * 25
    ], THE_CPUS_LINE)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[calm_minutes].bucket_id)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("calm_minutes", "since_it_rose", "line"), [
    pytest.param(
        120, [*[0.5] * 100, *[None] * 90, *[0.5] * 40, *[0.66] * 10],
        RuleLine(at=0.63, fires_on_it=False), id="short-of-its-line-until-late"
    ),
    pytest.param(
        200, [*[0.95] * 60, 0.3, *[None] * MINUTES_OF_A_GAP, *[0.95] * 60], THE_CPUS_LINE,
        id="unread-after-its-one-good-minute"
    )
])
def test_an_incident_is_followed_back_over_minutes_nobody_read(
    calm_minutes: int, since_it_rose: list[float | None], line: RuleLine
) -> None:
    # The minutes past its bar begin after the gap, and it left its level before. Read as
    # calm, the gap was where it had been back.
    a_window = a_window_paged_on_the_cpu([*[0.3] * calm_minutes, *since_it_rose], line)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[calm_minutes].bucket_id)
        )


@pytest.mark.unit
def test_an_incident_in_the_errors_is_followed_back_over_minutes_the_cpu_went_unread_in() -> None:
    # The errors were read throughout, and were back for the whole of the gap.
    calm_minutes, minutes_of_the_older_one, minutes_since = 60, 30, 40
    the_new_ones_first = calm_minutes + minutes_of_the_older_one + MINUTES_OF_A_GAP
    a_window = a_window_paged_on_the_cpu(
        [*[0.3] * (calm_minutes + minutes_of_the_older_one), *[None] * MINUTES_OF_A_GAP,
         *[0.3] * minutes_since],
        THE_CPUS_LINE,
        error_rates=[*[CALM_ERROR_RATE] * calm_minutes,
                     *[AN_INCIDENTS_RATE] * minutes_of_the_older_one,
                     *[CALM_ERROR_RATE] * MINUTES_OF_A_GAP, *[AN_INCIDENTS_RATE] * minutes_since]
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[the_new_ones_first].bucket_id)
        )


@pytest.mark.unit
def test_an_incident_in_the_cpu_is_not_dated_from_an_older_one_in_the_errors() -> None:
    # The CPU was calm through the older one, and then went unread until its own. Left
    # out for that, the minutes between the two made one incident of them.
    since_the_older_one = 160
    the_older_one = [*[CALM_ERROR_RATE] * 100, *[AN_INCIDENTS_RATE] * 20]
    the_new_ones_first = len(the_older_one) + since_the_older_one
    minutes_of_the_new_one = 20
    a_window = a_window_paged_on_the_cpu(
        [*[0.3] * len(the_older_one), *[None] * since_the_older_one,
         *[0.95] * minutes_of_the_new_one],
        THE_CPUS_LINE,
        error_rates=[*the_older_one,
                     *[CALM_ERROR_RATE] * (since_the_older_one + minutes_of_the_new_one)]
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[the_new_ones_first].bucket_id)
        )


@pytest.mark.unit
@pytest.mark.parametrize("since_it_rose", [
    pytest.param([*[0.7] * 90, *[None] * MINUTES_OF_A_GAP, *[0.7] * 120, *[0.85] * 5],
                 id="inside-it"),
    pytest.param([*[0.7] * 215, *[None] * MINUTES_OF_A_GAP], id="in-the-windows-last-minutes")
])
def test_a_level_left_hours_ago_is_dated_though_minutes_of_it_went_unread(
    since_it_rose: list[float | None]
) -> None:
    # Read as calm, the gap was a stretch the CPU was back for, and nothing dated the
    # incident: its alarm was called false.
    calm_minutes = 60
    a_window = a_window_paged_on_the_cpu([*[0.5] * calm_minutes, *since_it_rose], THE_CPUS_LINE)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_the_level_was_left(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[calm_minutes].bucket_id)
        )


@pytest.mark.unit
@pytest.mark.parametrize("before_the_gap", [
    pytest.param([0.9] * 240, id="after-a-minute-past-the-line"),
    pytest.param([*[0.9] * 239, 0.75], id="after-a-dip-under-the-line")
])
def test_a_window_past_its_line_all_through_is_dated_from_its_start_though_minutes_went_unread(
    before_the_gap: list[float]
) -> None:
    # Read as calm, the gap ended the incident, and it began where the readings came back.
    a_window = a_window_paged_on_the_cpu(
        [*before_the_gap, *[None] * MINUTES_OF_A_GAP, *[0.9] * 95], THE_CPUS_LINE
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_the_rules_line_was_passed(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[0].bucket_id)
        )


@pytest.mark.unit
def test_an_incident_that_ended_with_its_rules_series_is_not_the_one_dated() -> None:
    # A rule that counts failures has no series once new replicas serve, so the calm
    # after a rollback carries none. Left out for that, the two incidents were one.
    well_since = 140
    readings = [
        *[A_CALM_READING] * 60, *[A_RAISED_READING] * MINUTES_OF_AN_INCIDENT,
        *[None] * well_since, *[A_RAISED_READING] * MINUTES_OF_AN_INCIDENT
    ]
    the_new_ones_first = len(readings) - MINUTES_OF_AN_INCIDENT
    a_window = a_window_of([CALM_ERROR_RATE] * len(readings), rule_readings=readings,
                           line=A_LINE_NEITHER_PASSES)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[the_new_ones_first].bucket_id)
        )


@pytest.mark.unit
def test_a_minute_nobody_read_is_none_of_the_calm_a_level_is_known_by() -> None:
    # Only the rule's series has minutes with no reading. Its level is known once
    # twenty have been read, and by then the incident is ten minutes old.
    minutes_unread, calm_minutes_read = 15, 10
    a_window = a_window_of(
        [CALM_ERROR_RATE] * MINUTES_OF_A_WINDOW_MOSTLY_SLOW,
        rule_readings=[None] * minutes_unread + [A_CALM_READING] * calm_minutes_read
        + [A_RAISED_READING]
        * (MINUTES_OF_A_WINDOW_MOSTLY_SLOW - minutes_unread - calm_minutes_read),
        line=A_LINE_NEITHER_PASSES
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_the_level_was_left(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[minutes_unread + FEWEST_CALM_MINUTES].bucket_id)
        )


@pytest.mark.unit
def test_a_window_filled_entirely_by_a_climb_has_no_visible_start() -> None:
    # A leak older than the window. Every minute is slightly worse than the one
    # before, no minute is a departure from its neighbours, and the baseline
    # taken from the window's opening is itself part of the climb. The honest
    # answer is the earliest minute there is, reported as the lower bound it is
    # - which is what makes the next round widen rather than believe this one.
    a_climb_with_no_calm_before_it = [CALM_P95_MS + 60 * minute for minute in range(60)]
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(a_climb_with_no_calm_before_it), a_climb_with_no_calm_before_it
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: earliest_bucket_is_anomalous(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_find_onset_ignores_an_earlier_departure_the_service_recovered_from() -> None:
    # The window is six hours wide and a quiet minute still wobbles, so a brief
    # departure hours before the alert is ordinary rather than the incident.
    # Anchoring on the first one dates the incident from a minute the service
    # was fine by, and every window derived from that onset - the logs, the
    # changes, the money - then covers mostly healthy time.
    some_steady_rate = 0.01
    dont_care_earlier_rate = some_steady_rate * 30
    some_degradation_rate = some_steady_rate * 30
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES
        + [dont_care_earlier_rate] * 2
        + [some_steady_rate] * CALM_MINUTES
        + [some_degradation_rate] * 3
    )

    first_bucket_of_the_departure_still_going = a_window[2 * CALM_MINUTES + 2]

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(first_bucket_of_the_departure_still_going.bucket_id)
        )


@pytest.mark.unit
def test_find_onset_reads_a_pause_taken_only_once_as_the_end_of_the_run_before_it() -> None:
    # One clear minute between two runs. A service that keeps taking that pause
    # is flapping, and its runs are one incident; taken once it is a recovery,
    # so the incident is the run still going and not the one already over.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_run_already_over = [some_degradation_rate] * 2
    a_single_pause = [some_steady_rate]
    a_run_still_going = [some_degradation_rate] * 3
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES
        + a_run_already_over + a_single_pause + a_run_still_going
    )

    where_the_run_still_going_began = a_window[-len(a_run_still_going)]

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(where_the_run_still_going_began.bucket_id)
        )


@pytest.mark.unit
def test_find_onset_dates_a_flapping_service_from_where_its_flapping_began() -> None:
    # A capacity that will not settle: two minutes broken, one clear, repeating.
    # Each clear minute ends a run, and dated from the latest run the incident
    # lasted a minute - every figure measured over it covered a single minute
    # of a quarter of an hour. A clear gap the service keeps taking is not a
    # recovery, by the rule recovery is judged by, so the runs either side of it
    # are one incident.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_flapping_stretch = [
        some_degradation_rate, some_degradation_rate, some_steady_rate
    ] * 4
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES + a_flapping_stretch
    )

    where_the_flapping_began = a_window[CALM_MINUTES]

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(where_the_flapping_began.bucket_id)
        )


@pytest.mark.unit
def test_find_onset_bridges_the_pause_a_flapping_service_keeps_taking_however_long() -> None:
    # Two minutes broken and two clear, repeating. The pause that is no recovery
    # is the one this service keeps taking, measured, not a number fitted to
    # one flap: a bridge of a single minute would date this incident from its
    # last two minutes.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_flapping_stretch = [
        some_degradation_rate, some_degradation_rate, some_steady_rate, some_steady_rate
    ] * 4
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES + a_flapping_stretch
    )

    where_the_flapping_began = a_window[CALM_MINUTES]

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(where_the_flapping_began.bucket_id)
        )


@pytest.mark.unit
def test_find_onset_does_not_reach_back_to_a_run_that_only_strays_of_the_calm_make_near() -> None:
    # Two strays forty minutes apart, and forty again to a run that lasted. That is chance and
    # not a pause this service keeps taking, so the thirty clear minutes after that run end it.
    # Joined across them, the incident was dated half an hour before it began.
    some_steady_rate, failing = 0.01, 0.30
    before_the_incident = (
        [some_steady_rate] * 60 + [failing] * 2
        + ([some_steady_rate] * 40 + [failing]) * 2
        + [some_steady_rate] * 40 + [failing] * 3 + [some_steady_rate] * 30
    )
    a_window = a_window_of(before_the_incident + [failing] * 12)

    Scenario() \
        .given(a_window) \
        .when(lambda: find_onset(a_window, DEFAULT_THRESHOLDS)) \
        .then(_the_onset_is(a_window[len(before_the_incident)].bucket_id))


@pytest.mark.unit
def test_find_onset_does_not_reach_back_to_a_lone_minute_before_a_flap() -> None:
    # One minute departing alone is not an incident, and a pause before it is
    # not one the incident took: only runs that are themselves a state are
    # joined, so a stray a minute before the flapping began does not date it.
    some_steady_rate = 0.01
    dont_care_stray_rate = some_steady_rate * 30
    some_degradation_rate = some_steady_rate * 30
    a_flapping_stretch = [
        some_degradation_rate, some_degradation_rate, some_steady_rate
    ] * 3
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES
        + [dont_care_stray_rate, some_steady_rate]
        + a_flapping_stretch
    )

    where_the_incident_began = a_window[CALM_MINUTES + 2]

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(where_the_incident_began.bucket_id)
        )


@pytest.mark.unit
def test_find_onset_does_not_reach_across_a_lone_minute_to_a_run_before_a_flap() -> None:
    # A run that lasted stands before the stray this time, so the search has
    # somewhere to go on to: joined to the flap, the stray would carry the
    # incident back to that run.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_run_that_lasted = [some_degradation_rate] * DEFAULT_THRESHOLDS.persistence_minutes
    a_lone_minute = [some_degradation_rate]
    before_the_flapping = (
        [some_steady_rate] * CALM_MINUTES
        + a_run_that_lasted + [some_steady_rate]
        + a_lone_minute + [some_steady_rate]
    )
    a_flapping_stretch = [
        some_degradation_rate, some_degradation_rate, some_steady_rate
    ] * 3
    a_window = a_window_of(before_the_flapping + a_flapping_stretch)

    where_the_incident_began = a_window[len(before_the_flapping)]

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(where_the_incident_began.bucket_id)
        )


@pytest.mark.unit
def test_an_incident_that_fills_its_window_began_where_the_rule_passed_its_line() -> None:
    # Too little calm for a baseline: both calm stretches are the incident's own
    # minutes, nothing departs from them, and the alarm was called false over a
    # window broken nearly from end to end.
    some_calm_minutes = 2
    a_window = _a_window_read_for_a_rule(
        [A_RATE_UNDER_ITS_LINE] * some_calm_minutes + [A_RATE_PAST_ITS_LINE] * 40
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_the_rules_line_was_passed(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[some_calm_minutes].bucket_id)
        )


@pytest.mark.unit
def test_a_rule_that_pages_under_its_line_passed_it_where_its_series_was_below() -> None:
    some_line = RuleLine(at=0.8, fires_on_it=False)
    a_share_past_it = 0.4
    a_window = a_window_of(
        [CALM_ERROR_RATE] * CALM_MINUTES, rule_readings=[a_share_past_it] * CALM_MINUTES,
        worse_when="below", line=some_line
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_the_rules_line_was_passed(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[0].bucket_id)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("minutes_under_it", "the_incident_began_at"), [
    pytest.param(3, 0, id="a short pause"),
    pytest.param(FEWEST_CALM_MINUTES - 1, 0, id="a pause a minute short of a calm"),
    pytest.param(FEWEST_CALM_MINUTES, MINUTES_OF_AN_EARLIER_INCIDENT + FEWEST_CALM_MINUTES,
                 id="a calm")
])
def test_only_a_calm_long_enough_to_judge_from_ends_an_incident_past_its_line(
    minutes_under_it: int, the_incident_began_at: int
) -> None:
    # A service just past its line dips under it by chance. Taken for a recovery,
    # one dip that does not recur dated an incident hours old from minutes ago.
    a_window = _a_window_read_for_a_rule(
        [A_RATE_PAST_ITS_LINE] * MINUTES_OF_AN_EARLIER_INCIDENT
        + [A_RATE_UNDER_ITS_LINE] * minutes_under_it
        + [A_RATE_PAST_ITS_LINE] * 20
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_the_rules_line_was_passed(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[the_incident_began_at].bucket_id)
        )


@pytest.mark.unit
def test_a_line_inside_the_range_a_service_keeps_dates_nothing() -> None:
    # Passed in half of the minutes, and in the last ones, where the alarm fired -
    # and the service is where it always is. This is the alarm a disproof is for.
    some_line = RuleLine(at=0.05, fires_on_it=False)
    a_rate_under_it, a_rate_past_it = 0.045, 0.055
    a_window = a_window_of(
        rates := [a_rate_under_it, a_rate_under_it, a_rate_past_it, a_rate_past_it] * 10,
        rule_readings=rates, line=some_line
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_the_rules_line_was_passed(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _no_onset_was_found()
        )


@pytest.mark.unit
def test_the_rules_line_dates_an_incident_where_most_of_the_minutes_it_was_read_in_are_past_it(
) -> None:
    # A gauge exported only while something is wrong leaves the minutes before it
    # without a reading. They are no evidence of calm, so they are not counted.
    minutes_unread, minutes_read = 30, 10
    a_window = a_window_of(
        [CALM_ERROR_RATE] * (minutes_unread + minutes_read),
        rule_readings=[None] * minutes_unread + [A_RATE_PAST_ITS_LINE] * minutes_read,
        line=SOME_LINE
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_the_rules_line_was_passed(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[minutes_unread].bucket_id)
        )


@pytest.mark.unit
def test_one_minute_far_under_the_rest_hides_no_incident() -> None:
    # A restart leaves the CPU low for a minute. That minute stretched the range of the
    # whole calm, and a CPU that then doubled for an hour did not depart from it.
    some_usual_shares, a_share_after_a_restart, a_doubled_share = [0.46, 0.48], 0.30, 0.95
    calm_minutes, minutes_doubled, the_restart = 300, 60, 120
    shares = some_usual_shares * (calm_minutes // 2) + [a_doubled_share] * minutes_doubled
    shares[the_restart] = a_share_after_a_restart
    a_window = a_window_of([CALM_ERROR_RATE] * len(shares), rule_readings=shares,
                           line=RuleLine(at=0.80, fires_on_it=False))

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[calm_minutes].bucket_id)
        )


@pytest.mark.unit
def test_one_low_minute_in_a_series_that_never_moves_hides_no_incident() -> None:
    # A p95 read off a histogram is one number in every minute whose requests fall in one
    # bucket. The way down to the low minute is then the only step there is, and taken for
    # the series' own it put the bar over the slowdown.
    a_p95_after_a_restart, a_slow_p95_ms, minutes_slow = 40, 600, 12
    calm = [SOME_CALM_P95_MS] * 348
    calm[5] = a_p95_after_a_restart
    p95s = calm + [a_slow_p95_ms] * minutes_slow
    a_window = a_window_of([CALM_ERROR_RATE] * len(p95s), p95_ms_values=p95s)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[len(calm)].bucket_id)
        )


@pytest.mark.unit
def test_a_fall_too_small_for_its_calm_is_dated_from_where_the_rules_line_was_passed() -> None:
    a_window = _a_confidence_fallen_after(calm_minutes := 300)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: (find_onset(a_window, DEFAULT_THRESHOLDS),
                     where_a_line_seldom_passed_was_passed(a_window, DEFAULT_THRESHOLDS))
        ) \
        .then(
            the_answer_was((None, a_window[calm_minutes].bucket_id))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("minutes_past_it_before", "is_dated"), [
    pytest.param(2, True, id="in one minute of fifty"),
    pytest.param(3, False, id="in more")
])
def test_a_line_passed_now_and_then_before_the_alarm_dates_nothing(
    minutes_past_it_before: int, *, is_dated: bool
) -> None:
    # Each alone and far from the next, as a line inside the range a service keeps is
    # passed.
    minutes_before = 2 * SELDOM_IS_ONE_MINUTE_IN
    rates = [A_RATE_UNDER_ITS_LINE] * minutes_before + [A_RATE_PAST_ITS_LINE] * 10
    for time in range(minutes_past_it_before):
        rates[time * (FEWEST_CALM_MINUTES + 1)] = A_RATE_PAST_ITS_LINE
    a_window = _a_window_read_for_a_rule(rates)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_a_line_seldom_passed_was_passed(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            the_answer_was(a_window[minutes_before].bucket_id if is_dated else None)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("minutes_the_first_time", "is_dated"), [
    pytest.param(A_RUN_THAT_WAS_AN_INCIDENT, True, id="an incident"),
    pytest.param(A_RUN_THAT_WAS_AN_INCIDENT - 1, False, id="a minute short of one")
])
def test_a_small_incident_that_comes_back_is_dated_from_where_it_came_back(
    minutes_the_first_time: int, *, is_dated: bool
) -> None:
    # Counted as minutes the service ordinarily spends past the line, the first time made
    # the second a false alarm.
    before = ([A_RATE_UNDER_ITS_LINE] * 60 + [A_RATE_PAST_ITS_LINE] * minutes_the_first_time
              + [A_RATE_UNDER_ITS_LINE] * 60)
    a_window = _a_window_read_for_a_rule(before + [A_RATE_PAST_ITS_LINE] * 5)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_a_line_seldom_passed_was_passed(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            the_answer_was(a_window[len(before)].bucket_id if is_dated else None)
        )


@pytest.mark.unit
def test_the_minutes_of_an_earlier_incident_are_no_calm_to_judge_the_line_by() -> None:
    # Unread between the two, so nothing but the first incident's minutes make twenty.
    minutes_read_calm = FEWEST_CALM_MINUTES - 1
    readings = [*[A_RATE_PAST_ITS_LINE] * A_RUN_THAT_WAS_AN_INCIDENT, *[None] * 30,
                *[A_RATE_UNDER_ITS_LINE] * minutes_read_calm, *[A_RATE_PAST_ITS_LINE] * 5]
    a_window = a_window_of([CALM_ERROR_RATE] * len(readings), rule_readings=readings,
                           line=SOME_LINE)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_a_line_seldom_passed_was_passed(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _no_onset_was_found()
        )


@pytest.mark.unit
@pytest.mark.parametrize(("minutes_read_before", "is_dated"), [
    pytest.param(FEWEST_CALM_MINUTES, True, id="a calm"),
    pytest.param(FEWEST_CALM_MINUTES - 1, False, id="a minute short of one")
])
def test_a_line_is_seldom_passed_only_where_enough_minutes_were_read_to_say(
    minutes_read_before: int, *, is_dated: bool
) -> None:
    # A minute the rule's series was not read in says nothing of it, however many there are.
    minutes_unread = 40
    before = minutes_unread + minutes_read_before
    a_window = a_window_of(
        [CALM_ERROR_RATE] * (before + 10),
        rule_readings=[None] * minutes_unread + [A_RATE_UNDER_ITS_LINE] * minutes_read_before
        + [A_RATE_PAST_ITS_LINE] * 10,
        line=SOME_LINE
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_a_line_seldom_passed_was_passed(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            the_answer_was(a_window[before].bucket_id if is_dated else None)
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_window", [
    pytest.param(a_window_of([CALM_ERROR_RATE] * CALM_MINUTES), id="read for no rule"),
    pytest.param(a_window_of([CALM_ERROR_RATE] * CALM_MINUTES, line=SOME_LINE,
                             rule_readings=[A_RATE_UNDER_ITS_LINE] * CALM_MINUTES),
                 id="never past the line"),
    pytest.param([], id="no minutes at all")
])
def test_a_line_nothing_passed_dates_nothing(a_window: list[MetricBucket]) -> None:
    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: where_a_line_seldom_passed_was_passed(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _no_onset_was_found()
        )


@pytest.mark.unit
@pytest.mark.parametrize("requests_a_minute", FEWER_AND_MORE_REQUESTS)
@pytest.mark.parametrize("rate", FAILING_NOW_AND_THEN)
@pytest.mark.parametrize(("rules_line", "at_most"), [
    pytest.param(None, A_FEW_OF_THEM, id="no rule"),
    pytest.param(RuleLine(at=0.05, fires_on_it=False), A_FEW_OF_THEM_WITH_THE_RULES_SERIES,
                 id="the rule's own series")
])
def test_a_healthy_service_that_fails_now_and_then_is_not_in_an_incident(
        rate: float, requests_a_minute: int, rules_line: RuleLine | None, at_most: int
) -> None:
    # A calm of noughts has no spread, so the bar over it was nought, and two
    # minutes with a failed request in each were an incident.
    healthy_windows = [
        a_window_failing_at([rate] * A_FULL_WINDOW_MINUTES,
                            requests_a_minute=requests_a_minute,
                            seed=seed, rules_line=rules_line)
        for seed in range(HOW_MANY_WINDOWS)
    ]

    Scenario() \
        .given(
            healthy_windows
        ) \
        .when(
            lambda: [find_onset(window, DEFAULT_THRESHOLDS) for window in healthy_windows]
        ) \
        .then(
            _no_more_were_dated_than(at_most)
        )


@pytest.mark.unit
@pytest.mark.parametrize("requests_a_minute", FEWER_AND_MORE_REQUESTS)
@pytest.mark.parametrize("rate", [0.0, *FAILING_NOW_AND_THEN])
def test_an_incident_on_a_service_that_fails_now_and_then_is_dated_from_its_start(
        rate: float, requests_a_minute: int) -> None:
    # Within two minutes, because a minute of thirty requests can show too few of an
    # incident's failures for that minute alone to be told from the calm.
    calm_minutes = A_FULL_WINDOW_MINUTES - MINUTES_OF_AN_INCIDENT
    windows_ending_in_an_incident = [
        a_window_failing_at(
            [rate] * calm_minutes + [AN_INCIDENTS_RATE] * MINUTES_OF_AN_INCIDENT,
            requests_a_minute=requests_a_minute, seed=seed
        )
        for seed in range(HOW_MANY_WINDOWS)
    ]
    its_first_minutes = [
        bucket.bucket_id
        for bucket in windows_ending_in_an_incident[0][calm_minutes:calm_minutes + 3]
    ]

    Scenario() \
        .given(
            windows_ending_in_an_incident
        ) \
        .when(
            lambda: [find_onset(window, DEFAULT_THRESHOLDS)
                     for window in windows_ending_in_an_incident]
        ) \
        .then(
            _all_but_a_few_were_dated_in(its_first_minutes)
        )


@pytest.mark.unit
def test_an_incident_longer_than_the_calm_it_followed_is_dated_from_its_start() -> None:
    # The calm failed one request twice, and the incident is most of the window. How
    # often a service fails when it is well cannot be read off a window that is mostly
    # not well: read off this one, the bar would stand over the incident.
    a_few_requests = 10
    one_failure = 1 / a_few_requests
    the_calm = [*[0.0] * 10, one_failure, *[0.0] * 5, one_failure, *[0.0] * 5]
    a_window = a_window_of(the_calm + [2 * one_failure] * 60, requests_a_minute=a_few_requests)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(a_window[len(the_calm)].bucket_id)
        )


@pytest.mark.unit
def test_what_the_paging_rule_let_pass_is_not_dated_as_an_incident() -> None:
    # One failure stands in five of the rule's readings running, which is long enough
    # to be a state - and the rule read all five and did not page. The minutes the
    # share is taken over never failed twice.
    under_its_line = SOME_LINE.at / 2
    what_the_rule_let_pass = [0.0] * 20 + [under_its_line] * 5
    rule_readings = what_the_rule_let_pass * 3 + [0.0] * 5
    a_window = a_window_of(
        [0.0] * len(rule_readings), rule_readings=rule_readings, line=SOME_LINE
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _no_onset_was_found()
        )


@pytest.mark.unit
def test_a_window_that_never_departed_has_no_incident_in_it() -> None:
    # The state the recovery question answers wrongly rather than cannot express.
    # Asked of a flat window, `has_recovered_since` says every minute recovered -
    # which is true of the minutes and false about the world, because there is no
    # incident in this window for any of them to have recovered from.
    a_window = a_window_of([CALM_ERROR_RATE] * CALM_MINUTES)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: has_a_departure_in_it(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
def test_a_window_holding_a_sustained_departure_has_an_incident_in_it() -> None:
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES + [some_degradation_rate] * 3
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: has_a_departure_in_it(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_one_departed_minute_is_not_an_incident_to_have_recovered_from() -> None:
    # The same bar `find_onset` holds, and held here for the same reason: an
    # incident is a state the service stays in, and a single minute that departs
    # has by the next one already come back. Two rules disagreeing about what an
    # incident is would leave a caller told there is one to judge and an onset
    # finder that never found it.
    some_steady_rate = 0.01
    some_noisy_minute = some_steady_rate * 30
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES + [some_noisy_minute, some_steady_rate]
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: has_a_departure_in_it(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
def test_a_window_with_no_minutes_in_it_has_no_incident_in_it() -> None:
    no_window: list[MetricBucket] = []

    Scenario() \
        .given(
            no_window
        ) \
        .when(
            lambda: has_a_departure_in_it(no_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
def test_a_flat_window_recovers_from_an_incident_it_never_had() -> None:
    # The whole reason this question exists, and the defect it closes. A window
    # that never departed answers "yes, recovered" - correctly, about its own
    # minutes - and a caller reading that alone confirms whatever was just done
    # on the strength of a window that was never evidence of anything. Asked both
    # questions, the caller can tell a service that got better from one that was
    # never measurably ill.
    a_window = a_window_of([CALM_ERROR_RATE] * CALM_MINUTES)
    some_minute_acted_at = 4
    the_action = a_window[some_minute_acted_at].bucket_id

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: {
                "recovered": has_recovered_since(
                    a_window, the_action, DEFAULT_THRESHOLDS, onset=None
                ),
                "had an incident": has_a_departure_in_it(
                    a_window, DEFAULT_THRESHOLDS
                )
            }
        ) \
        .then(
            _a_recovery_from_nothing_is_visible_as_one()
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("minutes_read", "it_was_read"),
    [
        pytest.param(FEWEST_CALM_MINUTES, True, id="read-in-the-fewest-minutes"),
        pytest.param(FEWEST_CALM_MINUTES - 1, False, id="read-in-one-minute-fewer")
    ]
)
def test_a_calm_was_read_where_the_figure_that_left_it_was(
        minutes_read: int, *, it_was_read: bool) -> None:
    """Every minute before the incident is there. What the incident was found in was read
    in some of them."""
    a_window = a_window_paged_on_the_cpu(
        [A_CALM_READING if minute < minutes_read else None for minute in range(MINUTES_OF_A_CALM)]
        + [A_RAISED_READING] * MINUTES_OF_AN_INCIDENT,
        A_LINE_NEITHER_PASSES
    )

    (Scenario()
        .given(a_window)
        .when(lambda: its_calm_was_read(a_window, DEFAULT_THRESHOLDS, onset=None))
        .then(the_answer_was(expected=it_was_read)))


@pytest.mark.unit
def test_a_calm_is_counted_up_to_the_minute_the_incident_is_said_to_have_begun() -> None:
    a_window = a_window_of(
        [A_RATE_UNDER_ITS_LINE] * MINUTES_OF_A_CALM
        + [A_RATE_PAST_ITS_LINE] * MINUTES_OF_AN_INCIDENT
    )
    an_onset_soon_after_it_opens = a_window[FEWEST_CALM_MINUTES - 1].bucket_id

    (Scenario()
        .given(a_window)
        .when(lambda: its_calm_was_read(a_window, DEFAULT_THRESHOLDS,
                                        onset=an_onset_soon_after_it_opens))
        .then(the_answer_was(expected=False)))


@pytest.mark.unit
def test_a_window_that_dates_no_incident_says_nothing_of_its_calm() -> None:
    a_calm_window = a_window_of([A_RATE_UNDER_ITS_LINE] * MINUTES_OF_A_CALM)

    (Scenario()
        .given(a_calm_window)
        .when(lambda: its_calm_was_read(a_calm_window, DEFAULT_THRESHOLDS, onset=None))
        .then(the_answer_was(expected=False)))


def _a_recovery_from_nothing_is_visible_as_one() -> Assertion[dict[str, bool]]:
    """A flat window reports recovery, and reports having nothing to recover from.

    Asserted together rather than as two tests, because the claim is a
    difference: the first half alone is satisfied by the behaviour this exists to
    make safe, and the second half alone says nothing about why anybody asked.
    """
    def assertion(answers: dict[str, bool]) -> bool:
        if not answers["recovered"]:
            raise AssertionError(
                f"A window with no departure in it was reported as not recovered, "
                f"so the predicate's own documented answer has changed and the "
                f"caller this test protects no longer has the problem it protects "
                f"against: [{answers}]."
            )

        if answers["had an incident"]:
            raise AssertionError(
                f"A window that never left its baseline was reported as holding an "
                f"incident, so a caller asking both questions still cannot tell a "
                f"service that recovered from one that was never measurably ill - "
                f"and an action taken against a stated onset would be confirmed by "
                f"a window that is no evidence at all: [{answers}]."
            )

        return True

    return assertion


def _a_window_read_for_a_rule(rates: list[float]) -> list[MetricBucket]:
    """A window of these error rates, read for the rule that pages on them."""
    return a_window_of(rates, rule_readings=rates, line=SOME_LINE)


def _a_confidence_fallen_after(calm_minutes: int) -> list[MetricBucket]:
    """A model's confident share that falls, and stays past the line its rule pages under -
    by less than three tenths of its usual level, which is what its calm's bar allows."""
    a_usual_share, a_fallen_share = 0.92, 0.70
    shares = [a_usual_share] * calm_minutes + [a_fallen_share] * 60

    return a_window_of([CALM_ERROR_RATE] * len(shares), rule_readings=shares,
                       worse_when="below", line=RuleLine(at=0.80, fires_on_it=False))


def _memory_raised_after(calm_minutes: int) -> list[int]:
    return [SOME_CALM_MEMORY_BYTES] * calm_minutes \
        + [SOME_RAISED_MEMORY_BYTES] * (MINUTES_OF_A_WINDOW_MOSTLY_SLOW - calm_minutes)


def _the_onset_is(expected: datetime) -> Assertion[datetime | None]:
    """That the incident was measured as beginning at this minute."""
    def the_onset_is(onset: datetime | None) -> bool:
        if onset != expected:
            raise AssertionError(
                f"Expected the onset at [{_said(expected)}], and it was [{_said(onset)}]."
            )

        return True

    return the_onset_is


def _no_more_were_dated_than(at_most: int) -> Assertion[list[datetime | None]]:
    """That few enough of these healthy windows were read as an incident."""
    def no_more_were_dated(onsets: list[datetime | None]) -> bool:
        dated = [onset for onset in onsets if onset is not None]

        if len(dated) > at_most:
            raise AssertionError(
                f"Expected no more than [{at_most}] of [{len(onsets)}] healthy windows "
                f"to be read as an incident, and [{len(dated)}] were."
            )

        return True

    return no_more_were_dated


def _all_but_a_few_were_dated_in(minutes: list[datetime]) -> Assertion[list[datetime | None]]:
    """That nearly every window was dated from one of these minutes."""
    def all_but_a_few_were_dated(onsets: list[datetime | None]) -> bool:
        elsewhere = [onset for onset in onsets if onset not in minutes]

        if len(elsewhere) > A_FEW_OF_THEM:
            raise AssertionError(
                f"Expected all but [{A_FEW_OF_THEM}] of [{len(onsets)}] windows to be "
                f"dated from one of [{[_said(minute) for minute in minutes]}], and "
                f"[{len(elsewhere)}] were not: [{[_said(onset) for onset in elsewhere]}]."
            )

        return True

    return all_but_a_few_were_dated


def _no_onset_was_found() -> Assertion[datetime | None]:
    """That nothing in the window reads as the incident starting.

    Separate from `_the_onset_is`, because "no minute departed" and "it
    departed somewhere else" are different answers, and a reader of a failure
    wants to be told which.
    """
    def no_onset_was_found(onset: datetime | None) -> bool:
        if onset is not None:
            raise AssertionError(
                f"Expected no onset in this window, and [{_said(onset)}] was reported."
            )

        return True

    return no_onset_was_found


def _said(onset: datetime | None) -> str | None:
    return to_iso(onset) if onset is not None else None
