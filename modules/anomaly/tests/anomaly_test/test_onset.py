from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from anomaly import (
    earliest_bucket_is_anomalous,
    find_onset,
    has_a_departure_in_it,
    has_recovered_since,
    the_end_of_the_onset,
    where_the_rules_line_was_passed,
)
from argus_testkit import Assertion, Scenario, the_answer_was
from evidence_contract import MetricBucket, RuleLine

from anomaly_test.framework.anomaly import (
    CALM_ERROR_RATE,
    CALM_MINUTES,
    CALM_P95_MS,
    DEFAULT_THRESHOLDS,
    a_window_departing_from,
    a_window_of,
)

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
    # some of it and its bar stands at 800: that half dates the climb from the
    # minute at 820. The opening is calm throughout and its bar stands at 440,
    # so it dates the climb from the minute at 460, eighteen minutes earlier.
    the_first_p95_past_the_openings_bar = CALM_P95_MS + 260
    a_calm_stretch = [CALM_P95_MS] * 20
    a_slow_climb = [CALM_P95_MS + 20 * (minute + 1) for minute in range(40)]
    some_p95s = a_calm_stretch + a_slow_climb
    a_window = a_window_of([CALM_ERROR_RATE] * len(some_p95s), some_p95s)

    where_the_opening_dates_it = a_window[
        some_p95s.index(the_first_p95_past_the_openings_bar)
    ]

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: find_onset(a_window, DEFAULT_THRESHOLDS)
        ) \
        .then(
            _the_onset_is(where_the_opening_dates_it.bucket_id)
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


def _the_onset_is(expected: str) -> Assertion[str | None]:
    """That the incident was measured as beginning at this minute."""
    def the_onset_is(onset: str | None) -> bool:
        if onset != expected:
            raise AssertionError(
                f"Expected the onset at [{expected}], and it was [{onset}]."
            )

        return True

    return the_onset_is


def _no_onset_was_found() -> Assertion[str | None]:
    """That nothing in the window reads as the incident starting.

    Separate from `_the_onset_is`, because "no minute departed" and "it
    departed somewhere else" are different answers, and a reader of a failure
    wants to be told which.
    """
    def no_onset_was_found(onset: str | None) -> bool:
        if onset is not None:
            raise AssertionError(
                f"Expected no onset in this window, and [{onset}] was reported."
            )

        return True

    return no_onset_was_found
