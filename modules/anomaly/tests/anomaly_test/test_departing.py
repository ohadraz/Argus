from __future__ import annotations

from collections.abc import Sequence

import pytest
from anomaly.departing import (
    THE_JUDGED_SIGNALS,
    THE_QUIETEST_MINUTES,
    THE_WINDOWS_OPENING,
    CalmStretch,
    could_hide_an_incident,
    is_within_its_own_noise,
    minutes_departed,
    signals_judged_in,
)
from argus_testkit import Assertion, Scenario, the_answer_was
from evidence_contract import MetricBucket, RuleLine

from anomaly_test.framework.anomaly import (
    CALM_ERROR_RATE,
    CALM_MEMORY_BYTES,
    CALM_MINUTES,
    CALM_P50_MS,
    CALM_P95_MS,
    CALM_P99_MS,
    DEFAULT_THRESHOLDS,
    a_window_departing_from,
    a_window_of,
)
from anomaly_test.framework.windows import (
    A_FULL_WINDOW_MINUTES,
    a_quiet_window_of,
    a_window_failing_at,
    with_the_cpu_saturated,
    with_the_error_rate_raised,
)

# The stated windows below: a calm stretch, then the minutes a series moves in.
SOME_CALM_MINUTES = 10
SOME_INCIDENT_MINUTES = 4

# The sampled windows below: how long they are, which of them they are, and the
# minute their load arrives where they carry any.
SOME_WINDOW_MINUTES = 90
SOME_SEED = 1
SOME_MINUTE_THE_LOAD_ARRIVES = 40

# A service that fails a request now and then with nothing wrong with it, and how
# many a minute it is asked for: so few that one failure is a tenth of a minute, and
# enough that it is lost among them.
_FAILING_NOW_AND_THEN = 0.005
_A_FEW_REQUESTS = 10
_MANY_REQUESTS = 200

# A window in which no minute should depart is asked against both calm
# stretches, because `find_onset` asks both and dates the incident from the
# earlier onset they find - so a lasting run of minutes departing against either
# stretch alone would still be dated as an incident.
_AGAINST_EITHER_CALM_STRETCH = pytest.mark.parametrize(
    "calm", [THE_QUIETEST_MINUTES, THE_WINDOWS_OPENING],
    ids=["against-the-quietest-minutes", "against-the-windows-opening"]
)


@pytest.mark.unit
def test_a_rise_of_no_more_than_two_of_a_series_own_steps_is_within_its_noise() -> None:
    # Read to the millisecond and swinging a millisecond either way on its own,
    # the series resolves a millisecond; two of those is a move it cannot claim
    # to have seen.
    some_reading_ms = 45.0
    its_step_ms = 1.0
    quiet = [some_reading_ms - its_step_ms, some_reading_ms, some_reading_ms + its_step_ms]
    two_of_its_steps = 2 * its_step_ms

    Scenario() \
        .given(
            quiet
        ) \
        .when(
            lambda: is_within_its_own_noise(two_of_its_steps, quiet)
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_a_rise_past_two_of_a_series_own_steps_is_not_within_its_noise() -> None:
    some_reading_ms = 45.0
    its_step_ms = 1.0
    quiet = [some_reading_ms - its_step_ms, some_reading_ms, some_reading_ms + its_step_ms]
    past_two_of_its_steps = 2 * its_step_ms + its_step_ms / 2

    Scenario() \
        .given(
            quiet
        ) \
        .when(
            lambda: is_within_its_own_noise(past_two_of_its_steps, quiet)
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
def test_a_share_of_requests_resolves_no_less_than_one_of_them() -> None:
    # One failure in 198 requests and one in 203 are two readings a hair apart, and
    # the hair is a difference of traffic. Taken for the series' step, it puts the bar
    # just over them, and two minutes that failed three requests each are an incident.
    some_usual_minute = 200
    a_calm_half_of_it_failing_once = [1 / 198, 1 / 203] * 20 + [1 / some_usual_minute] * 20
    three_failures = 3 / some_usual_minute
    a_window = a_window_of(a_calm_half_of_it_failing_once + [three_failures] * 2,
                           requests_a_minute=some_usual_minute)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: minutes_departed(a_window, DEFAULT_THRESHOLDS, THE_QUIETEST_MINUTES)
        ) \
        .then(
            _no_minute_departed()
        )


@pytest.mark.unit
def test_a_share_sampled_over_fewer_requests_than_its_volume_resolves_its_own_step() -> None:
    # The volume says a thousand requests, and the rate moves in half-percent steps: it
    # was read over two hundred. Four of its steps up is inside what a calm that moves in
    # them may do, and past what one that moved in thousandths would.
    a_calm_that_seldom_moves = [0.010, 0.010, 0.015] * 20
    four_steps_up = [0.030] * 2
    a_window = a_window_of(a_calm_that_seldom_moves + four_steps_up,
                           requests_a_minute=1_000)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: minutes_departed(a_window, DEFAULT_THRESHOLDS, THE_WINDOWS_OPENING)
        ) \
        .then(
            _no_minute_departed()
        )


@pytest.mark.unit
@_AGAINST_EITHER_CALM_STRETCH
def test_a_failed_request_in_the_windows_first_minutes_does_not_make_the_later_ones_an_incident(
        calm: CalmStretch) -> None:
    # The failures it has now and then come each with its three retries, over a little
    # more traffic or a little less, and two of them fall in the first minutes. They come
    # often enough that two will share a minute, and that minute stand beside another
    # - which neither stretch may read as the service leaving its calm.
    a_hundred_requests = 100
    one_failure, one_over_less_traffic = 4 / a_hundred_requests, 4 / 99
    now_and_then = [0.0, one_failure, *[0.0] * 9, one_over_less_traffic, *[0.0] * 8]
    a_window = a_window_of(
        now_and_then * 10 + [2 * one_failure] * 2 + [0.0] * 5,
        requests_a_minute=a_hundred_requests
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: minutes_departed(a_window, DEFAULT_THRESHOLDS, calm)
        ) \
        .then(
            _no_minute_departed()
        )


@pytest.mark.unit
def test_a_service_of_few_requests_that_fails_now_and_then_cannot_show_an_incident() -> None:
    # A failed request is a tenth of a minute here, so the bar over the minutes that
    # fail by chance stands above what most rules page at.
    a_thin_window = a_window_failing_at(
        [_FAILING_NOW_AND_THEN] * A_FULL_WINDOW_MINUTES,
        requests_a_minute=_A_FEW_REQUESTS,
        seed=SOME_SEED
    )

    Scenario() \
        .given(
            a_thin_window
        ) \
        .when(
            lambda: could_hide_an_incident(a_thin_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_window", [
    pytest.param(
        a_window_failing_at([_FAILING_NOW_AND_THEN] * A_FULL_WINDOW_MINUTES,
                            requests_a_minute=_MANY_REQUESTS, seed=SOME_SEED),
        id="many requests"
    ),
    pytest.param(
        a_window_failing_at([0.0] * A_FULL_WINDOW_MINUTES,
                            requests_a_minute=_A_FEW_REQUESTS, seed=SOME_SEED),
        id="few requests and none of them failed"
    ),
    pytest.param(
        a_window_failing_at([_FAILING_NOW_AND_THEN] * A_FULL_WINDOW_MINUTES,
                            requests_a_minute=_A_FEW_REQUESTS, seed=SOME_SEED,
                            rules_line=RuleLine(at=0.05, fires_on_it=False)),
        id="few requests and the paging rule's own series"
    ),
    pytest.param([], id="no minutes")
])
def test_a_window_an_incident_would_show_in_is_not_too_thin(
        a_window: list[MetricBucket]) -> None:
    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: could_hide_an_incident(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
def test_a_p95_that_leaves_its_baseline_departs_at_a_steady_error_rate() -> None:
    # The two fixture scenarios move different metrics, so a bucket whose p95
    # leaves its baseline departs even when the error rate never moves.
    dont_care_steady_rate = 0.01
    some_degradation_latency_ms = CALM_P95_MS * 5
    some_worse_latency_ms = CALM_P95_MS * 8
    some_calm_subwindow = [CALM_P95_MS] * CALM_MINUTES
    some_p95s = some_calm_subwindow + [some_degradation_latency_ms, some_worse_latency_ms]
    a_window = a_window_of(
        [dont_care_steady_rate] * len(some_p95s),
        p95_ms_values=some_p95s
    )

    the_degraded_minutes = range(len(some_calm_subwindow), len(a_window))

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: minutes_departed(a_window, DEFAULT_THRESHOLDS, THE_QUIETEST_MINUTES)
        ) \
        .then(
            _only_these_minutes_departed(the_degraded_minutes)
        )


@pytest.mark.unit
def test_a_window_whose_quiet_minutes_read_alike_departs_only_at_the_incident() -> None:
    # A sampled error rate is quantised - a few hundred requests a minute
    # resolve it to half-percent steps - so most quiet minutes report the
    # identical figure and the average deviation between them is zero. A
    # threshold built on that average collapses onto the baseline, and every
    # ordinary minute reads as departing. What this pins is that the incident's
    # minutes depart and none of the quantised quiet ones do, against a rate
    # written down; the test below asks the same of one that is sampled.
    some_quantised_low_rate = 0.005
    some_quantised_high_rate = 0.01
    some_incident_rate = 0.30
    some_minutes_at_the_low_rate = 7
    some_minutes_at_the_high_rate = 10
    some_quiet_minutes = (
        [some_quantised_low_rate] * some_minutes_at_the_low_rate
        + [some_quantised_high_rate] * some_minutes_at_the_high_rate
    )
    a_window = a_window_of(some_quiet_minutes + [some_incident_rate] * SOME_INCIDENT_MINUTES)

    the_incident = range(len(some_quiet_minutes), len(a_window))

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: minutes_departed(a_window, DEFAULT_THRESHOLDS, THE_QUIETEST_MINUTES)
        ) \
        .then(
            _only_these_minutes_departed(the_incident)
        )


@pytest.mark.unit
@_AGAINST_EITHER_CALM_STRETCH
def test_a_quiet_window_with_no_incident_behind_it_has_no_minute_departed(
        calm: CalmStretch) -> None:
    # The test above, against a rate that is sampled rather than written down:
    # no two minutes of this window report the same figure, which is what a
    # service with nothing wrong with it looks like. With no incident behind
    # them, the quiet minutes are the only ones there are to depart, and none
    # does.
    a_quiet_window = a_quiet_window_of(SOME_WINDOW_MINUTES, seed=SOME_SEED)

    Scenario() \
        .given(
            a_quiet_window
        ) \
        .when(
            lambda: minutes_departed(a_quiet_window, DEFAULT_THRESHOLDS, calm)
        ) \
        .then(
            _no_minute_departed()
        )


@pytest.mark.unit
def test_memory_departs_at_a_steady_error_rate_and_latency() -> None:
    # A leak's earliest and clearest signal is memory, and it runs ahead of the
    # latency and the errors it eventually causes. A detector reading only those
    # would date every leak at the minute it became a user-visible failure.
    a_calm_working_set = [CALM_MEMORY_BYTES] * SOME_CALM_MINUTES
    a_working_set_three_times_the_baseline = [CALM_MEMORY_BYTES * 3] * SOME_INCIDENT_MINUTES
    some_memory = a_calm_working_set + a_working_set_three_times_the_baseline
    a_window = a_window_of([CALM_ERROR_RATE] * len(some_memory), memory_bytes=some_memory)

    the_minutes_using_too_much = range(len(a_calm_working_set), len(a_window))

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: minutes_departed(a_window, DEFAULT_THRESHOLDS, THE_QUIETEST_MINUTES)
        ) \
        .then(
            _only_these_minutes_departed(the_minutes_using_too_much)
        )


@pytest.mark.unit
def test_the_median_departs_at_a_steady_tail() -> None:
    # A fault that removes a fast path - a cache gone, a warm pool lost -
    # leaves the tail describing what it already described, the slow requests,
    # while multiplying what a typical request costs. An incident of that shape
    # is invisible in the tail and plain in the median, so a detector reading
    # only the tail would not find it at all.
    a_calm_median = [CALM_P50_MS] * SOME_CALM_MINUTES
    a_median_four_times_the_baseline = [CALM_P50_MS * 4] * SOME_INCIDENT_MINUTES
    some_medians = a_calm_median + a_median_four_times_the_baseline
    a_window = a_window_of([CALM_ERROR_RATE] * len(some_medians), p50_ms_values=some_medians)

    the_slow_minutes = range(len(a_calm_median), len(a_window))

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: minutes_departed(a_window, DEFAULT_THRESHOLDS, THE_QUIETEST_MINUTES)
        ) \
        .then(
            _only_these_minutes_departed(the_slow_minutes)
        )


@pytest.mark.unit
@_AGAINST_EITHER_CALM_STRETCH
def test_a_quiet_window_is_not_a_flat_one_and_no_minute_of_it_departs(
        calm: CalmStretch) -> None:
    # Most stated calm fixtures here are a *constant*, which is the one case the
    # spread's floor was built for. A real service is quiet, not flat: this is
    # twelve minutes of an error rate sampled over two hundred requests at a 1%
    # baseline, so it moves in half-percent steps and nothing has happened.
    #
    # The bar it has to clear is derived from the window's lowest half by value,
    # whose own upper quantile is still below the middle of the series - so on a
    # quantised rate the measured spread was exactly zero, the bar sat a few
    # thousandths above the baseline, and ordinary minutes cleared it five times
    # over. These figures dated an onset at the second minute.
    some_quiet_minutes = [
        0.01, 0.015, 0.025, 0.01, 0.015, 0.005,
        0.01, 0.02, 0.01, 0.01, 0.01, 0.01
    ]
    a_window_in_which_nothing_happened = a_window_of(some_quiet_minutes)

    Scenario() \
        .given(a_window_in_which_nothing_happened) \
        .when(lambda: minutes_departed(a_window_in_which_nothing_happened, DEFAULT_THRESHOLDS,
                                       calm)) \
        .then(_no_minute_departed())


@pytest.mark.unit
def test_the_tail_departs_at_a_steady_median_and_p95() -> None:
    # A fault reaching a few requests in a hundred is below the 95th percentile
    # by arithmetic, fails nothing and allocates nothing - so every other signal
    # is flat across its onset by construction. A detector reading only those
    # four would find no departure at all, rather than a late one.
    a_calm_tail = [CALM_P99_MS] * SOME_CALM_MINUTES
    a_tail_five_times_the_baseline = [CALM_P99_MS * 5] * SOME_INCIDENT_MINUTES
    some_tails = a_calm_tail + a_tail_five_times_the_baseline
    a_window = a_window_of([CALM_ERROR_RATE] * len(some_tails), p99_ms_values=some_tails)

    the_slow_minutes = range(len(a_calm_tail), len(a_window))

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: minutes_departed(a_window, DEFAULT_THRESHOLDS, THE_QUIETEST_MINUTES)
        ) \
        .then(
            _only_these_minutes_departed(the_slow_minutes)
        )


@pytest.mark.unit
@_AGAINST_EITHER_CALM_STRETCH
def test_a_busy_stretch_with_nothing_else_moved_does_not_depart(calm: CalmStretch) -> None:
    # Utilisation tracks traffic, and traffic has a shape. A departure test over
    # this series would date the onset at the minute the load arrived - minutes
    # before anything was wrong, and in a busy stretch where nothing ever was.
    a_quiet_window = a_quiet_window_of(SOME_WINDOW_MINUTES, seed=SOME_SEED)
    a_busy_window = with_the_cpu_saturated(
        a_quiet_window, over=range(SOME_MINUTE_THE_LOAD_ARRIVES, SOME_WINDOW_MINUTES)
    )

    Scenario() \
        .given(a_busy_window) \
        .when(lambda: minutes_departed(a_busy_window, DEFAULT_THRESHOLDS, calm)) \
        .then(_no_minute_departed())


@pytest.mark.unit
def test_a_saturated_service_departs_only_where_a_judged_series_moved() -> None:
    # The minute customers were hurt, not the minute the resource ran out. The
    # two differ by however long the service absorbed the load, and only the
    # first is an incident.
    some_incident_rate = 0.30
    some_minutes_absorbed = 5
    the_minutes_that_failed = range(
        SOME_MINUTE_THE_LOAD_ARRIVES + some_minutes_absorbed, SOME_WINDOW_MINUTES
    )
    a_quiet_window = a_quiet_window_of(SOME_WINDOW_MINUTES, seed=SOME_SEED)
    a_saturated_window = with_the_cpu_saturated(
        a_quiet_window, over=range(SOME_MINUTE_THE_LOAD_ARRIVES, SOME_WINDOW_MINUTES)
    )
    a_window = with_the_error_rate_raised(
        a_saturated_window, to=some_incident_rate, over=the_minutes_that_failed
    )

    Scenario() \
        .given(a_window) \
        .when(lambda: minutes_departed(a_window, DEFAULT_THRESHOLDS, THE_QUIETEST_MINUTES)) \
        .then(_only_these_minutes_departed(the_minutes_that_failed))


@pytest.mark.unit
def test_the_rules_series_departs_where_nothing_else_does() -> None:
    # A model filing the shop's purchases with less confidence, while every
    # request is served as fast and as successfully as before. The five
    # request-level series are flat, and the only departure in the window is in
    # the series the paging rule evaluates - which falls, because the rule fires
    # below its line.
    some_confident_share = 0.9
    some_share_after_it_fell = 0.4
    a_confident_share = [some_confident_share] * SOME_CALM_MINUTES
    a_share_that_fell = [some_share_after_it_fell] * SOME_INCIDENT_MINUTES
    some_shares = a_confident_share + a_share_that_fell
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(some_shares),
        rule_readings=some_shares,
        worse_when="below"
    )

    the_minutes_filed_worse = range(len(a_confident_share), len(a_window))

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: minutes_departed(a_window, DEFAULT_THRESHOLDS, THE_QUIETEST_MINUTES)
        ) \
        .then(
            _only_these_minutes_departed(the_minutes_filed_worse)
        )


@pytest.mark.unit
@_AGAINST_EITHER_CALM_STRETCH
def test_a_series_that_is_worse_below_does_not_depart_by_rising(calm: CalmStretch) -> None:
    # The same climb that would be an incident in a latency is an improvement in
    # a share the shop wants high. Judged the latency's way round, a model that
    # got better would page somebody.
    some_confident_share = 0.6
    some_share_after_it_improved = 0.95
    a_confident_share = [some_confident_share] * SOME_CALM_MINUTES
    a_share_that_improved = [some_share_after_it_improved] * SOME_INCIDENT_MINUTES
    some_shares = a_confident_share + a_share_that_improved
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(some_shares),
        rule_readings=some_shares,
        worse_when="below"
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: minutes_departed(a_window, DEFAULT_THRESHOLDS, calm)
        ) \
        .then(
            _no_minute_departed()
        )


@pytest.mark.unit
@_AGAINST_EITHER_CALM_STRETCH
def test_a_series_worse_below_is_not_departed_by_a_dip_inside_its_floor(
        calm: CalmStretch) -> None:
    # A calm stretch that never varies has no spread of its own, so the floor
    # is a fraction of the baseline - and a series read the other way up has a
    # baseline below zero. Taken as it stands, that floor is negative and floors
    # nothing, and a share easing from nine in ten to eighty-five in a hundred
    # reads as departing.
    some_confident_share = 0.9
    some_share_a_little_lower = 0.85
    a_confident_share = [some_confident_share] * SOME_CALM_MINUTES
    a_share_a_little_lower = [some_share_a_little_lower] * SOME_INCIDENT_MINUTES
    some_shares = a_confident_share + a_share_a_little_lower
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(some_shares),
        rule_readings=some_shares,
        worse_when="below"
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: minutes_departed(a_window, DEFAULT_THRESHOLDS, calm)
        ) \
        .then(
            _no_minute_departed()
        )


@pytest.mark.unit
@_AGAINST_EITHER_CALM_STRETCH
def test_minutes_the_rules_series_does_not_cover_are_not_departures_in_it(
        calm: CalmStretch) -> None:
    # A window can open before the rule's series was being read - the minutes a
    # source had nothing for. A missing reading is no reading, and a series worse
    # below that took it for a zero would read every one of them as the worst
    # minute it ever had.
    some_unread_minutes = 6
    some_read_minutes = 8
    some_confident_share = 0.9
    some_shares = [None] * some_unread_minutes + [some_confident_share] * some_read_minutes
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(some_shares),
        rule_readings=some_shares,
        worse_when="below"
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: minutes_departed(a_window, DEFAULT_THRESHOLDS, calm)
        ) \
        .then(
            _no_minute_departed()
        )


@pytest.mark.unit
def test_a_window_read_for_no_rule_is_judged_on_the_five_series() -> None:
    a_window = a_window_departing_from(CALM_ERROR_RATE)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: signals_judged_in(a_window)
        ) \
        .then(
            _the_signals_judged_are(
                ("error_rate", "p50_ms", "p95_ms", "p99_ms", "memory_used_bytes")
            )
        )


@pytest.mark.unit
def test_a_window_carrying_the_rules_series_names_it_among_those_judged() -> None:
    # A disproof says what it was made over. A window that carried the rule's
    # series and judged it has to say so, or a reader cannot tell a rule whose
    # series was flat from a rule whose series nobody looked at.
    some_confident_share = 0.9
    some_shares = [some_confident_share] * SOME_CALM_MINUTES
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(some_shares),
        rule_readings=some_shares,
        worse_when="below"
    )

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: signals_judged_in(a_window)
        ) \
        .then(
            _the_signals_judged_are(
                ("error_rate", "p50_ms", "p95_ms", "p99_ms", "memory_used_bytes",
                 "rule_reading")
            )
        )


@pytest.mark.unit
def test_every_judged_signal_is_a_series_a_window_actually_carries() -> None:
    # The names exist so that a disproof can say what it was made over: an
    # assertion that nothing departed is worth exactly as much as the signals
    # behind it, and a reader handed no list has to take the claim on trust.
    #
    # What this pins is the one way such a list goes wrong. A name here that no
    # bucket carries is a signal nobody judged, reported as one that was - and
    # nothing downstream can tell the difference, because a disproof is read by
    # people rather than resolved against anything.
    Scenario() \
        .given(
            THE_JUDGED_SIGNALS
        ) \
        .when(
            lambda: [
                signal for signal in THE_JUDGED_SIGNALS
                if signal not in MetricBucket.model_fields
            ]
        ) \
        .then(
            _no_signal_was_named_that_no_window_carries()
        )


def _only_these_minutes_departed(expected: Sequence[int]) -> Assertion[list[bool]]:
    """That exactly these minutes of the window, by position, departed.

    Positions rather than a count, because which minutes departed says what went
    wrong: the incident's first minute missing means a bar set too high, a quiet
    minute present one set too low.
    """
    def only_these_minutes_departed(departures: list[bool]) -> bool:
        departed = [minute for minute, yes in enumerate(departures) if yes]

        if departed != list(expected):
            raise AssertionError(
                f"Expected minutes [{list(expected)}] to depart, and [{departed}] did."
            )

        return True

    return only_these_minutes_departed


def _no_minute_departed() -> Assertion[list[bool]]:
    """That no minute of the window departed.

    Separate from `_only_these_minutes_departed`, because "nothing departed" and
    "these departed" are different answers, and a reader of a failure wants to
    be told which was expected.
    """
    def no_minute_departed(departures: list[bool]) -> bool:
        departed = [minute for minute, yes in enumerate(departures) if yes]

        if departed:
            raise AssertionError(
                f"Expected no minute of this window to depart, and [{departed}] did."
            )

        return True

    return no_minute_departed


def _no_signal_was_named_that_no_window_carries() -> Assertion[list[str]]:
    """That every published signal name is a field of the bucket it is read from.

    Reported as the whole set of strays rather than the first, because the way
    this breaks is a field being renamed - and a rename that caught two signals
    should not be read as having caught one.
    """
    def no_signal_was_named(strays: list[str]) -> bool:
        if strays:
            raise AssertionError(
                f"Expected every judged signal to be a series a window carries, "
                f"and [{strays}] are named by nothing in a bucket - so a disproof "
                f"would report having judged a signal nobody judged, which no "
                f"reader could catch."
            )

        return True

    return no_signal_was_named


def _the_signals_judged_are(expected: tuple[str, ...]) -> Assertion[tuple[str, ...]]:
    """That a window reports exactly these signals as the ones it was judged on."""
    def the_signals_judged_are(judged: tuple[str, ...]) -> bool:
        if judged != expected:
            raise AssertionError(
                f"Expected the window to be judged on [{list(expected)}], and it "
                f"named [{list(judged)}]."
            )

        return True

    return the_signals_judged_are
