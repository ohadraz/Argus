"""What the service's metrics did over an incident, level by level.

The rise in errors, the rule's own series, the latency and the load: no figure
rests on any of them, and they exist to tell the model what happened. What the
incident cost is money, and `incident_cost`'s.

Every case here is arithmetic. Nothing asks a model anything - a figure a
model could be talked out of is not a measurement.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from math import isclose
from typing import NamedTuple

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from core import the_minute
from evidence_contract import MetricBucket, RuleLine, RuleReading, WorseWhen
from postmortem_writing.estimate import (
    DemandLevels,
    ErrorRates,
    LatencyLevels,
    LoadLevels,
    RuleSeriesLevels,
    RuleSeriesSpan,
    Unmeasured,
    a_line_was_read,
    calm_to_read_for,
    demand_over,
    error_rates_over,
    first_minute_past_its_line,
    latency_over,
    rule_held_before_the_onset,
    rule_series_before,
    rule_series_over,
    why_no_error_rates,
)

INCIDENT_START = datetime(2026, 9, 2, 12, 0, tzinfo=UTC)
INCIDENT_END = INCIDENT_START + timedelta(minutes=30)

DONT_CARE_ERROR_RATE = 0.5


@pytest.mark.unit
def test_the_rise_is_measured_against_the_calm_minutes_before_it() -> None:
    # Not the raw rate while it was broken. A service that always fails two
    # requests in a hundred did not start doing so because of this incident,
    # and charging those to it overstates every estimate by the same amount.
    some_baseline_error_rate = 0.02
    some_error_rate_while_broken = 0.30
    some_recovery = INCIDENT_END
    some_time_before_the_incident = timedelta(minutes=2)
    some_time_into_the_incident = timedelta(minutes=5)

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - some_time_before_the_incident,
                          error_rate=some_baseline_error_rate),
                _a_bucket(at=INCIDENT_START + some_time_into_the_incident,
                          error_rate=some_error_rate_while_broken)
            ]
        ) \
        .when(
            lambda: error_rates_over(buckets, INCIDENT_START, some_recovery)
        ) \
        .then(
            _is_a_rise_of(some_error_rate_while_broken - some_baseline_error_rate)
        )


@pytest.mark.unit
def test_the_levels_are_measured_beside_the_rise() -> None:
    # Two questions, two numbers. The model reached past the rise for the
    # per-minute figures because severity is what it was being asked, and the
    # rise cannot answer that - a service that idles at 30% and one that idles
    # at nothing can rise by the same amount and be in very different trouble.
    some_baseline_error_rate = 0.02
    a_bad_minute = 0.30
    the_worst_minute = 0.34
    some_recovery = INCIDENT_END

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          error_rate=some_baseline_error_rate),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5),
                          error_rate=a_bad_minute),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=6),
                          error_rate=the_worst_minute)
            ]
        ) \
        .when(
            lambda: error_rates_over(buckets, INCIDENT_START, some_recovery)
        ) \
        .then(
            _the_levels_are(baseline=some_baseline_error_rate,
                            while_broken=(a_bad_minute + the_worst_minute) / 2,
                            at_its_worst=the_worst_minute)
        )


@pytest.mark.unit
def test_minutes_after_the_service_recovered_are_not_counted() -> None:
    # The defect this whole change is about. The window used to run to the
    # moment the walk closed the incident, which is minutes or hours of
    # healthy traffic after the mitigation landed - and averaging those in
    # drags the figure towards the baseline until the rise reads as nothing,
    # or as less than nothing.
    some_baseline_error_rate = 0.02
    some_error_rate_while_broken = 0.32
    a_healthy_minute_after_it = 0.01
    the_minute_it_recovered = INCIDENT_START + timedelta(minutes=6)

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          error_rate=some_baseline_error_rate),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5),
                          error_rate=some_error_rate_while_broken),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=20),
                          error_rate=a_healthy_minute_after_it)
            ]
        ) \
        .when(
            lambda: error_rates_over(buckets, INCIDENT_START, the_minute_it_recovered)
        ) \
        .then(
            _is_a_rise_of(some_error_rate_while_broken - some_baseline_error_rate)
        )


@pytest.mark.unit
def test_the_requests_that_failed_are_counted_over_the_broken_minutes() -> None:
    # What a reader asks after how long and how bad: how many it hit. Each
    # broken minute's requests at that minute's rate, and no calm minute's.
    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2), error_rate=0.02),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5), error_rate=0.30),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=6), error_rate=0.25)
            ]
        ) \
        .when(
            lambda: error_rates_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _counts_failed_requests(550)
        )


@pytest.mark.unit
def test_the_baseline_is_the_hour_before_it_began_however_far_back_the_calm_was_read() -> None:
    # The calm is read further back than the hour for how far the rate varies
    # on its own. The level a rise is measured from stays the last hour's:
    # hours earlier is another part of the day.
    some_rate_hours_earlier = 0.10
    some_baseline_error_rate = 0.02
    some_error_rate_while_broken = 0.30

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(hours=3),
                          error_rate=some_rate_hours_earlier),
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          error_rate=some_baseline_error_rate),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5),
                          error_rate=some_error_rate_while_broken)
            ]
        ) \
        .when(
            lambda: error_rates_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _is_a_rise_of(some_error_rate_while_broken - some_baseline_error_rate)
        )


@pytest.mark.unit
def test_a_calm_stretch_noisier_than_the_broken_one_reports_a_negative_rise() -> None:
    # Deliberately not clamped. Once the window is bounded by the signal
    # rather than by the workflow, a negative rise is no longer an artefact of
    # counting healthy minutes - it says the hour before the incident was
    # worse than the incident, which is a defect report about the baseline or
    # the onset and is worth seeing rather than rounding away.
    a_noisy_calm_hour = 0.40
    a_milder_broken_stretch = 0.05
    some_recovery = INCIDENT_END

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          error_rate=a_noisy_calm_hour),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5),
                          error_rate=a_milder_broken_stretch)
            ]
        ) \
        .when(
            lambda: error_rates_over(buckets, INCIDENT_START, some_recovery)
        ) \
        .then(
            _is_a_rise_of(a_milder_broken_stretch - a_noisy_calm_hour)
        )


@pytest.mark.unit
def test_how_high_the_rate_goes_on_its_own_is_read_from_stretches_as_long_in_the_calm() -> None:
    # A rise is only a rise where the broken stretch went higher than the calm
    # goes by itself over as long - the 95th percentile of every stretch that
    # long before it began, averaged, and its worst minute. Two broken minutes
    # here, so thirty-nine two-minute stretches - twenty of them apart - in
    # forty calm minutes rising by a point each.
    Scenario() \
        .given(
            buckets := [
                *(_a_bucket(at=INCIDENT_START - timedelta(minutes=40 - minute),
                            error_rate=minute / 100)
                  for minute in range(40)),
                _a_bucket(at=INCIDENT_START, error_rate=DONT_CARE_ERROR_RATE),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=1),
                          error_rate=DONT_CARE_ERROR_RATE)
            ]
        ) \
        .when(
            lambda: error_rates_over(buckets, INCIDENT_START, INCIDENT_START + timedelta(minutes=2))
        ) \
        .then(
            _goes_on_its_own_to(usual_ceiling=0.366, usual_worst=0.371)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("calm_minutes", "broken_minutes"), [
    pytest.param(5, 1, id="five-stretches"),
    pytest.param(40, 3, id="thirteen-stretches-apart-of-thirty-eight-overlapping")
])
def test_a_calm_too_short_to_hold_twenty_stretches_apart_says_nothing_of_how_high_it_goes(
    calm_minutes: int, broken_minutes: int
) -> None:
    # The 95th percentile is the value one stretch in twenty passes, and with
    # fewer than twenty there is no such value to hold the broken stretch to.
    # Twenty that do not share a minute: stretches overlapping each other are
    # mostly the same minutes, and thirty-eight of them say no more of how the
    # rate varies than the thirteen that are apart.
    Scenario() \
        .given(
            buckets := [
                *(_a_bucket(at=INCIDENT_START - timedelta(minutes=minute),
                            error_rate=DONT_CARE_ERROR_RATE)
                  for minute in range(1, calm_minutes + 1)),
                *(_a_bucket(at=INCIDENT_START + timedelta(minutes=minute),
                            error_rate=DONT_CARE_ERROR_RATE)
                  for minute in range(broken_minutes))
            ]
        ) \
        .when(
            lambda: error_rates_over(buckets, INCIDENT_START,
                                     INCIDENT_START + timedelta(minutes=broken_minutes))
        ) \
        .then(
            _goes_on_its_own_to(usual_ceiling=None, usual_worst=None)
        )


@pytest.mark.unit
def test_a_calm_as_long_as_the_read_for_a_span_holds_enough_stretches_to_vary_in() -> None:
    # The read is sized before the broken stretch is known, from the longest it
    # can come to. Never seen to recover, the stretch runs to the read's end,
    # and a range read answers for both its ends: ten minutes from one minute's
    # start to another's is eleven minutes read.
    some_span = timedelta(minutes=10)
    calm_minutes = calm_to_read_for(some_span) // timedelta(minutes=1)

    Scenario() \
        .given(
            buckets := [
                *(_a_bucket(at=INCIDENT_START - timedelta(minutes=minute))
                  for minute in range(1, calm_minutes + 1)),
                *(_a_bucket(at=INCIDENT_START + timedelta(minutes=minute))
                  for minute in range(11))
            ]
        ) \
        .when(
            lambda: error_rates_over(buckets, INCIDENT_START, None)
        ) \
        .then(
            _its_variation_is_known()
        )


@pytest.mark.unit
@pytest.mark.parametrize(("span", "calm"), [
    pytest.param(timedelta(minutes=1), timedelta(hours=1), id="never-less-than-the-hour"),
    pytest.param(timedelta(days=30), timedelta(weeks=1), id="never-more-than-a-week")
])
def test_the_calm_read_for_a_span_is_never_shorter_than_the_hour_or_longer_than_a_week(
    span: timedelta, calm: timedelta
) -> None:
    # The hour is the baseline's, whatever the span. A week covers incidents of
    # most of a working day, inside the fortnight a metrics store keeps by
    # default; past it the calm is too short and the variation says so.
    Scenario() \
        .when(
            lambda: calm_to_read_for(span)
        ) \
        .then(
            the_answer_was(calm)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("while_broken", "at_its_worst", "usual", "rose", "peaked"), [
    pytest.param(0.011, 0.015, (0.012, 0.02), False, False, id="within-its-variation"),
    pytest.param(0.30, 0.34, (0.012, 0.02), True, True, id="beyond-its-variation"),
    pytest.param(0.30, 0.34, (None, None), None, None, id="variation-unknown")
])
def test_a_rise_is_beyond_the_rate_s_own_variation_only_above_how_high_it_goes_alone(
    while_broken: float,
    at_its_worst: float,
    usual: tuple[float | None, float | None],
    *, rose: bool | None,
    peaked: bool | None
) -> None:
    Scenario() \
        .given(
            some_rates := ErrorRates(baseline=0.01, while_broken=while_broken,
                                     at_its_worst=at_its_worst,
                                     usual_ceiling=usual[0], usual_worst=usual[1])
        ) \
        .when(
            lambda: (some_rates.rose_beyond_its_variation, some_rates.peaked_beyond_its_variation)
        ) \
        .then(
            the_answer_was((rose, peaked))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("while_broken", "usual_ceiling", "measured"), [
    pytest.param(0.30, 0.012, True, id="beyond-its-variation"),
    pytest.param(0.011, 0.012, False, id="within-its-variation"),
    pytest.param(0.009, 0.005, False, id="below-the-baseline"),
    pytest.param(0.30, None, False, id="variation-unknown")
])
def test_a_rise_in_failed_requests_is_measured_only_above_the_baseline_and_beyond_its_variation(
        while_broken: float, usual_ceiling: float | None, *, measured: bool) -> None:
    # A rise nobody can tell from the rate's own noise is no rise measured, and
    # nor is one whose noise nobody could measure, nor a stretch better than the
    # calm before it. Both the brief and the impact cards say "no rise" from
    # this one answer, so the two cannot disagree about it.
    Scenario() \
        .given(
            some_rates := ErrorRates(baseline=0.01, while_broken=while_broken,
                                     at_its_worst=while_broken,
                                     usual_ceiling=usual_ceiling, usual_worst=None)
        ) \
        .when(
            lambda: some_rates.a_rise_was_measured
        ) \
        .then(
            the_answer_was(measured)
        )


@pytest.mark.unit
def test_the_calm_s_worst_minute_is_carried_however_few_stretches_it_holds() -> None:
    # Too short a calm says nothing of how high stretches as long go on their
    # own, and still says how high it went: no stretch of it averaged, or
    # peaked, above its worst minute.
    the_worst_calm_minute = 0.035

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=3), error_rate=0.01),
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          error_rate=the_worst_calm_minute),
                _a_bucket(at=INCIDENT_START - timedelta(minutes=1), error_rate=0.02),
                _a_bucket(at=INCIDENT_START, error_rate=DONT_CARE_ERROR_RATE)
            ]
        ) \
        .when(
            lambda: error_rates_over(buckets, INCIDENT_START, INCIDENT_START + timedelta(minutes=1))
        ) \
        .then(
            _the_calm_s_worst_minute_is(the_worst_calm_minute)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("while_broken", "at_its_worst", "rose", "peaked"), [
    pytest.param(0.183, 0.35, True, True, id="above-every-calm-minute"),
    pytest.param(0.02, 0.35, None, True, id="only-its-worst-minute-above-them"),
    pytest.param(0.02, 0.03, None, None, id="within-the-calm-s-worst-minute")
])
def test_a_rise_above_every_minute_of_a_calm_too_short_to_vary_in_is_beyond_its_variation(
    while_broken: float, at_its_worst: float, *, rose: bool | None, peaked: bool | None
) -> None:
    # No stretch averages above its own worst minute, so a broken stretch above
    # every calm minute read went higher than any stretch as long of the calm
    # did, however few of them there were. At or below one, nobody can say.
    Scenario() \
        .given(
            some_rates := ErrorRates(baseline=0.01, while_broken=while_broken,
                                     at_its_worst=at_its_worst, usual_ceiling=None,
                                     usual_worst=None, calm_worst=0.035)
        ) \
        .when(
            lambda: (some_rates.rose_beyond_its_variation, some_rates.peaked_beyond_its_variation)
        ) \
        .then(
            the_answer_was((rose, peaked))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("while_broken", "usual_ceiling", "rose"), [
    pytest.param(0.30, 0.012, True, id="beyond-its-variation"),
    pytest.param(0.011, 0.012, False, id="within-its-variation"),
    pytest.param(0.009, None, False, id="below-the-baseline"),
    pytest.param(0.30, None, None, id="variation-unknown")
])
def test_whether_failed_requests_rose_is_unknown_only_above_the_baseline_and_its_variation_unknown(
        while_broken: float, usual_ceiling: float | None, *, rose: bool | None) -> None:
    # "No rise" is a claim. A stretch no worse than the calm before it makes it,
    # and so does one within the rate's own variation; one above the calm, with
    # nobody able to say how high the rate goes alone, does not.
    Scenario() \
        .given(
            some_rates := ErrorRates(baseline=0.01, while_broken=while_broken,
                                     at_its_worst=while_broken,
                                     usual_ceiling=usual_ceiling, usual_worst=None)
        ) \
        .when(
            lambda: some_rates.rose
        ) \
        .then(
            the_answer_was(rose)
        )


@pytest.mark.unit
def test_a_window_with_no_calm_minutes_measures_nothing_at_all() -> None:
    # A delta against nothing is not a small delta - there is no baseline to
    # say what "normal" was, and answering zero would report an incident that
    # cost nothing rather than a question nobody could answer.
    some_time_after_the_incident = timedelta(minutes=5)

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START + some_time_after_the_incident,
                          error_rate=DONT_CARE_ERROR_RATE)
            ]
        ) \
        .when(
            lambda: error_rates_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _nothing_could_be_measured()
        )


@pytest.mark.unit
def test_a_window_with_no_minutes_inside_the_broken_stretch_measures_nothing() -> None:
    # The mirror case, and the one a too-narrow window produces: metrics that
    # stop before the incident starts describe a service that was fine.
    some_time_before_the_incident = timedelta(minutes=2)

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - some_time_before_the_incident,
                          error_rate=DONT_CARE_ERROR_RATE)
            ]
        ) \
        .when(
            lambda: error_rates_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _nothing_could_be_measured()
        )


@pytest.mark.unit
def test_a_read_that_returned_no_minute_is_unmeasured_for_want_of_any() -> None:
    # The rates can be missing for three reasons, and a reader is owed which: a
    # read that came back empty is an outage of the metrics, not of the shop.
    Scenario() \
        .given(
            buckets := list[MetricBucket]()
        ) \
        .when(
            lambda: why_no_error_rates(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            the_answer_was(Unmeasured.NOTHING_READ)
        )


@pytest.mark.unit
def test_no_minute_before_the_onset_is_unmeasured_for_want_of_a_calm_stretch() -> None:
    # A fault found a week after it began: the read reaches back only so far,
    # every minute it holds is after the onset, and nothing is left to call
    # normal. The metrics were read - they did not reach.
    Scenario() \
        .given(
            buckets := [_a_bucket(at=INCIDENT_START + timedelta(minutes=5))]
        ) \
        .when(
            lambda: why_no_error_rates(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            the_answer_was(Unmeasured.NO_MINUTE_IN_THE_HOUR_BEFORE_THE_ONSET)
        )


@pytest.mark.unit
def test_calm_read_only_before_the_hour_measures_nothing_and_says_why() -> None:
    # A gap in the metrics across the hour before the onset, with calm further
    # back: there is a variation to read and no level to measure a rise from.
    # Said as the hour that is missing - "nothing before the onset" would be
    # false, and a mean of no minutes is no figure at all.
    Scenario() \
        .given(
            buckets := [_a_bucket(at=INCIDENT_START - timedelta(hours=3)),
                        _a_bucket(at=INCIDENT_START + timedelta(minutes=5))]
        ) \
        .when(
            lambda: (error_rates_over(buckets, INCIDENT_START, INCIDENT_END),
                     why_no_error_rates(buckets, INCIDENT_START, INCIDENT_END))
        ) \
        .then(
            the_answer_was((None, Unmeasured.NO_MINUTE_IN_THE_HOUR_BEFORE_THE_ONSET))
        )


@pytest.mark.unit
def test_no_minute_inside_the_broken_stretch_is_unmeasured_for_want_of_one() -> None:
    # Metrics that stop before the incident starts: a calm hour, and nothing
    # read of the trouble itself.
    Scenario() \
        .given(
            buckets := [_a_bucket(at=INCIDENT_START - timedelta(minutes=2))]
        ) \
        .when(
            lambda: why_no_error_rates(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            the_answer_was(Unmeasured.NO_MINUTE_WHILE_BROKEN)
        )


@pytest.mark.unit
def test_rates_that_could_be_measured_are_missing_for_no_reason() -> None:
    Scenario() \
        .given(
            buckets := [_a_bucket(at=INCIDENT_START - timedelta(minutes=2)),
                        _a_bucket(at=INCIDENT_START + timedelta(minutes=5))]
        ) \
        .when(
            lambda: why_no_error_rates(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_the_rules_series_is_measured_at_the_levels_the_error_rate_is() -> None:
    # The one series a fault in what the service answers moves, so the one a
    # reader of that incident needs the levels of: what it was before, what it
    # was while broken, and how bad it got. Its worst is its lowest here, because
    # the rule calls it worse falling - a share of confident answers at its
    # highest is the service at its best.
    some_calm_share = 0.95
    a_bad_minute = 0.42
    the_worst_minute = 0.38

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          rule_reading=RuleReading(value=some_calm_share, worse_when="below")),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5),
                          rule_reading=RuleReading(value=a_bad_minute, worse_when="below")),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=6),
                          rule_reading=RuleReading(value=the_worst_minute, worse_when="below"))
            ]
        ) \
        .when(
            lambda: rule_series_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _the_rules_levels_are(RuleSeriesLevels(
                baseline=some_calm_share,
                while_broken=(a_bad_minute + the_worst_minute) / 2,
                at_its_worst=the_worst_minute,
                worse_when="below"
            ))
        )


@pytest.mark.unit
def test_the_rules_series_is_measured_from_the_hour_before_it_began_only() -> None:
    # As the error rate is: the calm read further back is for how far a rate
    # varies, and the level the incident is measured from is the last hour's.
    some_reading_hours_earlier = 0.60
    some_calm_share = 0.95
    the_worst_minute = 0.38

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(hours=3),
                          rule_reading=RuleReading(value=some_reading_hours_earlier,
                                                   worse_when="below")),
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          rule_reading=RuleReading(value=some_calm_share, worse_when="below")),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5),
                          rule_reading=RuleReading(value=the_worst_minute, worse_when="below"))
            ]
        ) \
        .when(
            lambda: rule_series_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _the_rules_levels_are(RuleSeriesLevels(
                baseline=some_calm_share,
                while_broken=the_worst_minute,
                at_its_worst=the_worst_minute,
                worse_when="below"
            ))
        )


@pytest.mark.unit
def test_the_worst_of_a_series_its_rule_calls_worse_rising_is_its_highest() -> None:
    # The other direction, and the reason the rule's own is carried: the same
    # three minutes have a different worst depending on which way the rule
    # fires, and only the rule knows.
    some_calm_level = 0.10
    a_bad_minute = 0.60
    the_worst_minute = 0.75

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          rule_reading=RuleReading(value=some_calm_level, worse_when="above")),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5),
                          rule_reading=RuleReading(value=the_worst_minute, worse_when="above")),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=6),
                          rule_reading=RuleReading(value=a_bad_minute, worse_when="above"))
            ]
        ) \
        .when(
            lambda: rule_series_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _the_rules_levels_are(RuleSeriesLevels(
                baseline=some_calm_level,
                while_broken=(a_bad_minute + the_worst_minute) / 2,
                at_its_worst=the_worst_minute,
                worse_when="above"
            ))
        )


@pytest.mark.unit
def test_the_rules_series_carries_the_line_its_rule_pages_past() -> None:
    # In the series' own unit, beside its levels: the alert's words may say
    # "80%" of a series read as 0.8, and the line is what lets a reader bridge
    # the two without anything here guessing a unit.
    some_line = RuleLine(at=0.8, fires_on_it=False)

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          rule_reading=RuleReading(value=0.9, worse_when="below",
                                                   line=some_line)),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5),
                          rule_reading=RuleReading(value=0.46, worse_when="below",
                                                   line=some_line))
            ]
        ) \
        .when(
            lambda: rule_series_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _the_rules_line_is(0.8)
        )


@pytest.mark.unit
def test_a_rules_series_whose_line_could_not_be_read_carries_none() -> None:
    # Not a line at nothing: a threshold nobody read is no threshold to show.
    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          rule_reading=RuleReading(value=0.9, worse_when="below")),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5),
                          rule_reading=RuleReading(value=0.46, worse_when="below"))
            ]
        ) \
        .when(
            lambda: rule_series_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _the_rules_line_is(None)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("worse_when", "while_broken", "got_worse"), [
    pytest.param("below", 0.46, True, id="fell-where-falling-is-worse"),
    pytest.param("below", 0.95, False, id="rose-where-falling-is-worse"),
    pytest.param("above", 0.95, True, id="rose-where-rising-is-worse"),
    pytest.param("above", 0.46, False, id="fell-where-rising-is-worse"),
    pytest.param("below", 0.90, False, id="held")
])
def test_a_series_got_worse_only_where_it_sat_on_its_rule_s_worse_side_of_before(
        worse_when: WorseWhen, while_broken: float, *, got_worse: bool) -> None:
    # On average while broken, and by the rule's own direction: a share of
    # confident answers is worse lower, a latency worse higher. No band of
    # usual variation, as the error rate has - the rule fired on this series,
    # so it crossed a line its owner drew.
    Scenario() \
        .given(
            some_levels := RuleSeriesLevels(baseline=0.90, while_broken=while_broken,
                                            at_its_worst=while_broken, worse_when=worse_when)
        ) \
        .when(
            lambda: some_levels.got_worse
        ) \
        .then(
            the_answer_was(got_worse)
        )


@pytest.mark.unit
def test_a_window_carrying_no_rules_series_measures_none() -> None:
    # A window read for no rule has no such series, and none is not a level of
    # zero: a series nobody read reported as having sat at nothing would be an
    # incident that broke its answers entirely.
    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2)),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5))
            ]
        ) \
        .when(
            lambda: rule_series_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _no_rules_series_was_measured()
        )


@pytest.mark.unit
def test_a_reading_once_the_service_recovered_is_not_counted_in_the_rules_series() -> None:
    # The bound the error rate keeps, and the one a series is likelier to test:
    # a share of confident answers can go on sagging past the minute the service
    # came back, and the recovery minute itself is the first one that is not the
    # incident however it reads.
    some_calm_share = 0.95
    the_worst_minute_while_broken = 0.42
    an_even_worse_minute_once_recovered = 0.10
    the_minute_it_recovered = INCIDENT_START + timedelta(minutes=6)

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          rule_reading=RuleReading(value=some_calm_share, worse_when="below")),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5),
                          rule_reading=RuleReading(value=the_worst_minute_while_broken,
                                                   worse_when="below")),
                _a_bucket(at=the_minute_it_recovered,
                          rule_reading=RuleReading(value=an_even_worse_minute_once_recovered,
                                                   worse_when="below"))
            ]
        ) \
        .when(
            lambda: rule_series_over(buckets, INCIDENT_START, the_minute_it_recovered)
        ) \
        .then(
            _the_rules_levels_are(RuleSeriesLevels(
                baseline=some_calm_share,
                while_broken=the_worst_minute_while_broken,
                at_its_worst=the_worst_minute_while_broken,
                worse_when="below"
            ))
        )


@pytest.mark.unit
def test_a_minute_without_a_reading_does_not_count_towards_the_rules_series() -> None:
    # A minute the series was not read in has no level of it, and counting it
    # as one - as zero, or as the minute before - would put a figure in the mean
    # that nobody measured.
    some_calm_share = 0.95
    the_one_broken_reading = 0.42

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          rule_reading=RuleReading(value=some_calm_share, worse_when="below")),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5),
                          rule_reading=RuleReading(value=the_one_broken_reading,
                                                   worse_when="below")),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=6))
            ]
        ) \
        .when(
            lambda: rule_series_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _the_rules_levels_are(RuleSeriesLevels(
                baseline=some_calm_share,
                while_broken=the_one_broken_reading,
                at_its_worst=the_one_broken_reading,
                worse_when="below"
            ))
        )


@pytest.mark.unit
def test_a_rules_series_with_no_calm_reading_measures_none() -> None:
    # Read only once the service was broken, the series has levels and nothing
    # to say they are worse than - and a level against nothing is an unanswered
    # question, not a small answer.
    dont_care_reading = 0.42

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2)),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5),
                          rule_reading=RuleReading(value=dont_care_reading,
                                                   worse_when="below"))
            ]
        ) \
        .when(
            lambda: rule_series_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _no_rules_series_was_measured()
        )


@pytest.mark.unit
def test_a_rule_held_before_the_onset_where_each_minute_of_its_wait_was_past_its_line() -> None:
    # An alert three minutes after the onset of a rule that waits five says its
    # condition held for the two minutes before - which the series either
    # bears out or does not. A minute further back is no part of the wait.
    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=3),
                          rule_reading=_a_reading(0.95)),
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          rule_reading=_a_reading(0.74)),
                _a_bucket(at=INCIDENT_START - timedelta(minutes=1),
                          rule_reading=_a_reading(0.71))
            ]
        ) \
        .when(
            lambda: rule_held_before_the_onset(buckets, INCIDENT_START,
                                               INCIDENT_START + timedelta(minutes=3),
                                               timedelta(minutes=5))
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_a_rule_did_not_hold_where_a_minute_of_its_wait_fell_short_of_its_line() -> None:
    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          rule_reading=_a_reading(0.89)),
                _a_bucket(at=INCIDENT_START - timedelta(minutes=1),
                          rule_reading=_a_reading(0.71))
            ]
        ) \
        .when(
            lambda: rule_held_before_the_onset(buckets, INCIDENT_START,
                                               INCIDENT_START + timedelta(minutes=3),
                                               timedelta(minutes=5))
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
def test_the_minute_the_rules_wait_begins_inside_is_one_it_reaches_back_to() -> None:
    # 4m 34s after the onset, a wait of five began 26 seconds before it - inside
    # the minute before, which is read whole: a minute is the finest the series
    # comes in, and one left out for starting early leaves nothing to weigh.
    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=1),
                          rule_reading=_a_reading(0.89))
            ]
        ) \
        .when(
            lambda: rule_held_before_the_onset(buckets, INCIDENT_START,
                                               INCIDENT_START + timedelta(minutes=4,
                                                                          seconds=34),
                                               timedelta(minutes=5))
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
def test_a_wait_reaching_back_to_no_reading_says_nothing_of_whether_the_rule_held() -> None:
    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=4),
                          rule_reading=_a_reading(0.71)),
                _a_bucket(at=INCIDENT_START - timedelta(minutes=1))
            ]
        ) \
        .when(
            lambda: rule_held_before_the_onset(buckets, INCIDENT_START,
                                               INCIDENT_START + timedelta(minutes=3),
                                               timedelta(minutes=5))
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_rule_whose_line_could_not_be_read_says_nothing_of_whether_it_held() -> None:
    # No line, nothing to be past: not a minute that failed to meet it.
    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=1),
                          rule_reading=RuleReading(value=0.71, worse_when="below"))
            ]
        ) \
        .when(
            lambda: rule_held_before_the_onset(buckets, INCIDENT_START,
                                               INCIDENT_START + timedelta(minutes=3),
                                               timedelta(minutes=5))
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_the_rule_s_series_passed_its_line_in_the_first_minute_from_the_onset_past_it() -> None:
    # Where the gap to the alert is measured from. The onset is the first minute
    # Argus's own reading departed from calm; a fault that grows takes minutes
    # more to reach the rule's line, and the rule could not have fired sooner.
    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START, rule_reading=_a_reading(0.95)),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=1),
                          rule_reading=_a_reading(0.9)),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=2),
                          rule_reading=_a_reading(0.71)),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=3),
                          rule_reading=_a_reading(0.6))
            ]
        ) \
        .when(
            lambda: first_minute_past_its_line(buckets, INCIDENT_START,
                                               INCIDENT_START + timedelta(minutes=6))
        ) \
        .then(
            the_answer_was(INCIDENT_START + timedelta(minutes=2))
        )


@pytest.mark.unit
@pytest.mark.parametrize("past_it", [-timedelta(minutes=1), timedelta(minutes=6)],
                         ids=["before-the-onset", "from-the-alert-on"])
def test_a_minute_past_its_line_outside_the_onset_to_the_alert_is_not_where_it_passed(
        past_it: timedelta) -> None:
    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START + past_it, rule_reading=_a_reading(0.71)),
                _a_bucket(at=INCIDENT_START, rule_reading=_a_reading(0.95))
            ]
        ) \
        .when(
            lambda: first_minute_past_its_line(buckets, INCIDENT_START,
                                               INCIDENT_START + timedelta(minutes=6))
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("at", "with_its_line", "read"), [
    (timedelta(minutes=2), True, True),
    (timedelta(minutes=2), False, False),
    (-timedelta(minutes=1), True, False)
], ids=["a-line-from-the-onset-to-the-alert", "no-line", "a-line-before-the-onset"])
def test_a_line_was_read_where_a_minute_from_the_onset_to_the_alert_carries_one(
        at: timedelta, *, with_its_line: bool, read: bool) -> None:
    # Told apart from a line never passed: a series read with its line and never
    # past it before the alert does not bear out when the rule could fire, and
    # one with no line read says nothing of it either way.
    some_calm_value = 0.95

    Scenario() \
        .given(
            buckets := [_a_bucket(at=INCIDENT_START + at,
                                  rule_reading=(_a_reading(some_calm_value) if with_its_line
                                                else RuleReading(value=some_calm_value,
                                                                 worse_when="below")))]
        ) \
        .when(
            lambda: a_line_was_read(buckets, INCIDENT_START,
                                    INCIDENT_START + timedelta(minutes=6))
        ) \
        .then(
            the_answer_was(read)
        )


@pytest.mark.unit
def test_the_rules_series_before_the_alert_runs_from_the_minute_its_look_began_inside_to_the_alerts(
) -> None:
    # What the rule looked at before it fired, for a disproof's grounds. A
    # minute is the finest the series comes in, so the one the stretch began
    # part-way through is read whole, as a wait is; a minute before it, and one
    # after the alert, are no part of what the rule looked at.
    alert_at = INCIDENT_START + timedelta(minutes=6, seconds=22)
    looked_over = timedelta(minutes=6)
    first_minute = (alert_at - looked_over).replace(second=0)
    last_minute = alert_at.replace(second=0)
    inside = {first_minute: 0.95, first_minute + timedelta(minutes=3): 0.85, last_minute: 0.9}
    outside = {first_minute - timedelta(minutes=1): 0.5, last_minute + timedelta(minutes=1): 0.2}

    Scenario() \
        .given(
            buckets := [_a_bucket(at=at, rule_reading=_a_reading(value))
                        for at, value in {**inside, **outside}.items()]
        ) \
        .when(
            lambda: rule_series_before(buckets, alert_at, looked_over)
        ) \
        .then(
            the_answer_was(RuleSeriesSpan(lowest=min(inside.values()),
                                          highest=max(inside.values()),
                                          first_minute=first_minute,
                                          last_minute=last_minute,
                                          line=_THE_LINE))
        )


@pytest.mark.unit
def test_an_alert_falling_on_a_minute_leaves_the_minute_it_begins_out_of_the_rules_series(
) -> None:
    # The minute that begins at the alert is one the rule never looked at: it
    # had not begun when the rule fired. The last minute read is the last one
    # begun before the alert.
    alert_at = INCIDENT_START + timedelta(minutes=6)
    looked_over = timedelta(minutes=6)
    first_minute = alert_at - looked_over
    last_minute = alert_at - timedelta(minutes=1)
    inside = {first_minute: 0.95, last_minute: 0.9}
    the_minute_the_alert_begins = {alert_at: 0.2}

    Scenario() \
        .given(
            buckets := [_a_bucket(at=at, rule_reading=_a_reading(value))
                        for at, value in {**inside, **the_minute_the_alert_begins}.items()]
        ) \
        .when(
            lambda: rule_series_before(buckets, alert_at, looked_over)
        ) \
        .then(
            the_answer_was(RuleSeriesSpan(lowest=min(inside.values()),
                                          highest=max(inside.values()),
                                          first_minute=first_minute,
                                          last_minute=last_minute,
                                          line=_THE_LINE))
        )


@pytest.mark.unit
def test_a_stretch_before_the_alert_carrying_no_reading_of_the_rules_series_reads_nothing(
) -> None:
    Scenario() \
        .given(
            buckets := [_a_bucket(at=INCIDENT_START)]
        ) \
        .when(
            lambda: rule_series_before(buckets, INCIDENT_START + timedelta(seconds=22),
                                       timedelta(minutes=6))
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_latency_is_measured_at_the_levels_the_error_rate_is() -> None:
    # How long requests took, which is what the people using the service felt
    # where a rule watching something else paged and nothing failed: before it
    # began, while it was broken, and at its slowest. Far past anything the calm
    # reached, so it departed.
    some_calm_p95 = 215
    some_slow_p95 = 900
    the_slowest_p95 = some_slow_p95 + 549

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2), p95_ms=some_calm_p95),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5), p95_ms=some_slow_p95),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=6), p95_ms=the_slowest_p95)
            ]
        ) \
        .when(
            lambda: latency_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _the_latency_was(LatencyLevels(
                quantile="p95",
                baseline=some_calm_p95,
                while_broken=(some_slow_p95 + the_slowest_p95) / 2,
                at_its_worst=the_slowest_p95,
                departed=True
            ))
        )


@pytest.mark.unit
def test_latency_no_slower_than_the_calm_went_on_its_own_has_not_departed() -> None:
    # A quantile wobbles from minute to minute, and a broken stretch no slower
    # than the calm's slowest minute is that wobble. Told as a slowdown, it is a
    # harm nobody measured.
    the_calm_at_its_slowest = 46
    the_calm_at_its_quickest = the_calm_at_its_slowest - 1

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=3),
                          p50_ms=the_calm_at_its_quickest),
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          p50_ms=the_calm_at_its_slowest),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5),
                          p50_ms=the_calm_at_its_slowest)
            ]
        ) \
        .when(
            lambda: latency_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _the_latency_was(LatencyLevels(
                quantile="p50",
                baseline=(the_calm_at_its_quickest + the_calm_at_its_slowest) / 2,
                while_broken=the_calm_at_its_slowest,
                at_its_worst=the_calm_at_its_slowest,
                departed=False
            ))
        )


@pytest.mark.unit
def test_latency_past_the_calm_by_no_more_than_two_of_its_own_steps_has_not_departed() -> None:
    # A median swinging a millisecond either way on its own, a millisecond
    # slower while broken: past how high stretches of the calm went, but by no
    # more than the series moves in. Told as a slowdown, it is noise.
    the_calm = [44, 45, 46] * 14

    Scenario() \
        .given(
            buckets := [
                *(_a_bucket(at=INCIDENT_START - timedelta(minutes=len(the_calm) - minute),
                            p50_ms=p50)
                  for minute, p50 in enumerate(the_calm)),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5), p50_ms=46),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=6), p50_ms=46)
            ]
        ) \
        .when(
            lambda: latency_over(buckets, INCIDENT_START, INCIDENT_END)[0].departed
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("while_broken", "departed"), [
    pytest.param(386, False, id="within-its-single-minutes"),
    pytest.param(395, True, id="beyond-them")
])
def test_latency_past_the_calm_s_stretches_departed_only_past_its_single_minutes_too(
        while_broken: int, *, departed: bool) -> None:
    # A series whose calm minutes swing by far more than its finest step: the
    # slow ones average out over a stretch, so a broken stretch passes every
    # calm one as long, by more than two steps, at a level the calm reaches one
    # minute in three. Told as a slowdown, categoriser-model-upgraded's page
    # said requests took longer where nothing had slowed.
    the_calm = [365, 366, 394] * 14

    Scenario() \
        .given(
            buckets := [
                *(_a_bucket(at=INCIDENT_START - timedelta(minutes=len(the_calm) - minute),
                            p50_ms=p50)
                  for minute, p50 in enumerate(the_calm)),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5), p50_ms=while_broken),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=6), p50_ms=while_broken)
            ]
        ) \
        .when(
            lambda: latency_over(buckets, INCIDENT_START, INCIDENT_END)[0].departed
        ) \
        .then(
            the_answer_was(departed)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("while_broken", "rose"), [
    pytest.param(0.02, False, id="as-many-as-chance-fails"),
    pytest.param(0.30, True, id="more-than-chance-fails")
])
def test_failed_requests_past_the_calm_by_no_more_than_chance_explains_did_not_rise(
        while_broken: float, *, rose: bool) -> None:
    # A rate read over a few hundred requests moves in half-percent steps, and one
    # minute landing a step higher lifted a stretch's mean past how high the
    # calm's went: told as a rise, the summary and the impact blamed the incident
    # for noise its own recorded write-up called none.
    the_calm = [0.01, 0.015, 0.02] * 14

    Scenario() \
        .given(
            buckets := [
                *(_a_bucket(at=INCIDENT_START - timedelta(minutes=len(the_calm) - minute),
                            error_rate=rate)
                  for minute, rate in enumerate(the_calm)),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5), error_rate=while_broken),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=6), error_rate=while_broken)
            ]
        ) \
        .when(
            lambda: _rose(error_rates_over(buckets, INCIDENT_START, INCIDENT_END))
        ) \
        .then(
            the_answer_was(rose)
        )


@pytest.mark.unit
def test_failures_too_many_for_chance_rose_however_little_each_minute_shows() -> None:
    # Thirty minutes that failed one request and two by turns, where three had failed in
    # the hour before. No minute stands two requests above the calm, and forty-five
    # failures where one or two are usual are no noise: the write-up said nothing rose.
    a_minutes_requests = 30
    one_failed = 1 / a_minutes_requests
    an_hour, half_an_hour = 60, 30
    calm = [one_failed if minute % 20 == 0 else 0.0 for minute in range(an_hour)]
    broken = [one_failed, 2 * one_failed] * (half_an_hour // 2)

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START + timedelta(minutes=minute - an_hour),
                          error_rate=rate, request_volume=a_minutes_requests)
                for minute, rate in enumerate(calm + broken)
            ]
        ) \
        .when(
            lambda: _rose(error_rates_over(
                buckets, INCIDENT_START, INCIDENT_START + timedelta(minutes=half_an_hour)
            ))
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("calm_volumes", "broken_volume", "broken_failed", "rose"), [
    pytest.param((190, 197, 204, 211), 40, [1, 0, 1, 0, 0], False,
                 id="traffic falls to a fifth and two fail"),
    pytest.param((200, 200, 200, 200), 40, [1, 0, 1, 0, 0], False,
                 id="the same after steady traffic"),
    pytest.param((190, 197, 204, 211), 40, [2, 1, 2, 1, 2], True,
                 id="traffic falls to a fifth and eight fail"),
    pytest.param((190, 197, 204, 211), 200, [2, 1, 2, 1, 1], False,
                 id="traffic stays and seven fail where five are usual")
])
def test_failed_requests_rose_by_their_count_and_not_by_their_share_of_fewer_requests(
    calm_volumes: tuple[int, ...], broken_volume: int, broken_failed: list[int], *, rose: bool
) -> None:
    # One request a minute always fails. Where the traffic falls that one is a larger share of
    # it, and told by the share, nothing going wrong was a rise in errors.
    calm = [(1, volume) for volume in calm_volumes] * 30
    broken = [(failed, broken_volume) for failed in broken_failed]

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START + timedelta(minutes=minute - len(calm)),
                          error_rate=failed / volume, request_volume=volume)
                for minute, (failed, volume) in enumerate(calm + broken)
            ]
        ) \
        .when(
            lambda: _rose(error_rates_over(
                buckets, INCIDENT_START, INCIDENT_START + timedelta(minutes=len(broken))
            ))
        ) \
        .then(
            the_answer_was(rose)
        )


class _Failed(NamedTuple):
    """What each minute of a stretch failed and answered: the calm minutes that failed
    any, by how many minutes before the incident they came, and every broken one."""

    calm_minutes: int
    calm_answered: int
    calm_failed: dict[int, int]
    broken_answered: int
    broken_failed: list[int]

    def minutes(self) -> list[MetricBucket]:
        calm = [
            _a_bucket(at=INCIDENT_START - timedelta(minutes=before),
                      error_rate=self.calm_failed.get(before, 0) / self.calm_answered,
                      request_volume=self.calm_answered)
            for before in range(self.calm_minutes, 0, -1)
        ]

        return calm + [
            _a_bucket(at=INCIDENT_START + timedelta(minutes=minute),
                      error_rate=failed / self.broken_answered,
                      request_volume=self.broken_answered)
            for minute, failed in enumerate(self.broken_failed)
        ]


@pytest.mark.unit
@pytest.mark.parametrize(("failed", "rose"), [
    # An hour that failed none says little of how rarely one fails: the calm before it did.
    pytest.param(_Failed(120, 30, {90: 1}, broken_answered=30, broken_failed=[1, 0, 0, 0, 0]),
                 False, id="one failed, and none in the hour before"),
    # Counted as a usual minute's thousand, the one failure of a hundred would be ten.
    pytest.param(_Failed(220, 1_000, {90: 1, 30: 1}, broken_answered=100,
                         broken_failed=[1, *[0] * 9]),
                 False, id="one failed as traffic fell to a tenth"),
    # Taken at the rate of all the calm, a blip two hours before would hide the rise.
    pytest.param(_Failed(120, 200, {118: 60, 90: 1}, broken_answered=200,
                         broken_failed=[1] * 5),
                 True, id="one failed in every minute, hours after a blip"),
    # Three of three hundred, where the hour before failed one or three in its eighteen
    # hundred: chance does it once in fifteen hundred times, or once in seventy.
    pytest.param(_Failed(220, 30, {30: 1}, broken_answered=30,
                         broken_failed=[1, 1, 1, *[0] * 7]),
                 True, id="three failed, and one in the hour before"),
    pytest.param(_Failed(220, 30, {10: 1, 30: 1, 50: 1}, broken_answered=30,
                         broken_failed=[1, 1, 1, *[0] * 7]),
                 False, id="three failed, and three in the hour before")
])
def test_chance_is_taken_at_what_the_minutes_answered_and_the_hour_before_failed(
    failed: _Failed, *, rose: bool
) -> None:
    Scenario() \
        .given(
            buckets := failed.minutes()
        ) \
        .when(
            lambda: _rose(error_rates_over(
                buckets, INCIDENT_START,
                INCIDENT_START + timedelta(minutes=len(failed.broken_failed))
            ))
        ) \
        .then(
            the_answer_was(rose)
        )


def _rose(rates: ErrorRates | None) -> bool | None:
    return rates.rose if rates is not None else None


@pytest.mark.unit
def test_the_load_and_the_cpu_it_asked_for_are_measured_before_while_broken_and_at_highest(
) -> None:
    # What a confirmed demand-saturation rests on, which nothing else the brief
    # is handed carries: the requests a minute, and the CPU in use as a share
    # of its limit. Before it began as the hour's median, not its mean - a load
    # rises minutes before the latency departs, so the hour before the onset
    # holds the start of the climb, and a mean over it reads higher than the
    # calm the climb set off from.
    some_calm_volume = 1200
    the_start_of_the_climb = 2100
    some_broken_volume = 3000
    the_highest_volume = 5400

    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=3),
                          request_volume=some_calm_volume, cpu_used_cores=0.75),
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          request_volume=some_calm_volume, cpu_used_cores=0.75),
                _a_bucket(at=INCIDENT_START - timedelta(minutes=1),
                          request_volume=the_start_of_the_climb, cpu_used_cores=1.3),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5),
                          request_volume=some_broken_volume, cpu_used_cores=1.8),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=6),
                          request_volume=the_highest_volume, cpu_used_cores=3.0)
            ]
        ) \
        .when(
            lambda: demand_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _the_demand_was(DemandLevels(
                requests=LoadLevels(before=some_calm_volume,
                                    while_broken=(some_broken_volume + the_highest_volume) / 2,
                                    at_its_highest=the_highest_volume),
                cpu_share=LoadLevels(before=0.75 / 3.0,
                                     while_broken=(1.8 / 3.0 + 3.0 / 3.0) / 2,
                                     at_its_highest=1.0)
            ))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("used", "limit"), [
    pytest.param(0.77, None, id="no-limit"),
    pytest.param(None, 3.0, id="a-use-nobody-reported")
])
def test_cpu_read_without_its_use_or_its_limit_is_no_share_of_one(used: float | None,
                                                                  limit: float | None) -> None:
    # A deployment imposing no CPU limit is ordinary, and so is a platform reporting
    # no use: the load is still measured, and the CPU is said not to be.
    Scenario() \
        .given(
            buckets := [
                _a_bucket(at=INCIDENT_START - timedelta(minutes=2),
                          cpu_used_cores=used, cpu_limit_cores=limit),
                _a_bucket(at=INCIDENT_START + timedelta(minutes=5),
                          cpu_used_cores=used, cpu_limit_cores=limit)
            ]
        ) \
        .when(
            lambda: demand_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            _the_demand_was(DemandLevels(
                requests=LoadLevels(before=_THE_BUCKETS_VOLUME,
                                    while_broken=_THE_BUCKETS_VOLUME,
                                    at_its_highest=_THE_BUCKETS_VOLUME),
                cpu_share=None
            ))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("cpu_share", "reached"), [
    (LoadLevels(before=0.25, while_broken=0.8, at_its_highest=1.0), True),
    (LoadLevels(before=0.25, while_broken=0.8, at_its_highest=0.9996), True),
    (LoadLevels(before=0.25, while_broken=0.8, at_its_highest=1.004), True),
    (LoadLevels(before=0.25, while_broken=0.8, at_its_highest=0.9994), False),
    (LoadLevels(before=0.2, while_broken=0.3, at_its_highest=0.35), False),
    (None, False)
], ids=["at-it", "said-as-100.0%", "a-little-past-it", "said-as-99.9%", "far-below-it",
        "never-read"])
def test_the_cpu_reached_its_limit_where_its_highest_minute_says_so(
        cpu_share: LoadLevels | None, *, reached: bool) -> None:
    # As its row says it: a use is a rate worked out over a minute, so a CPU at
    # its limit throughout can read a hair below it or past it, and the row
    # says 100.0%. A share nobody read reached nothing anybody can say.
    Scenario() \
        .given(
            some_demand := DemandLevels(
                requests=LoadLevels(before=1200, while_broken=4200, at_its_highest=5400),
                cpu_share=cpu_share)
        ) \
        .when(
            lambda: some_demand.reached_the_cpu_limit
        ) \
        .then(
            the_answer_was(reached)
        )


@pytest.mark.unit
def test_no_demand_is_measured_with_no_minute_before_it_began() -> None:
    # A level against nothing is an unanswered question, as the error rate's is.
    Scenario() \
        .given(
            buckets := [_a_bucket(at=INCIDENT_START + timedelta(minutes=5))]
        ) \
        .when(
            lambda: demand_over(buckets, INCIDENT_START, INCIDENT_END)
        ) \
        .then(
            the_answer_was(None)
        )


# The line `_a_reading`'s share pages under.
_THE_LINE = 0.8


def _a_reading(value: float) -> RuleReading:
    """A minute of a share that pages under `_THE_LINE`."""
    return RuleReading(value=value, worse_when="below",
                       line=RuleLine(at=_THE_LINE, fires_on_it=False))


def _the_latency_was(expected: LatencyLevels) -> Assertion[list[LatencyLevels]]:
    def assertion(measured: list[LatencyLevels]) -> bool:
        got = next((levels for levels in measured if levels.quantile == expected.quantile),
                   None)

        if (
            got is None
            or not isclose(got.baseline, expected.baseline)
            or not isclose(got.while_broken, expected.while_broken)
            or not isclose(got.at_its_worst, expected.at_its_worst)
            or got.departed != expected.departed
        ):
            raise AssertionError(
                f"Expected the {expected.quantile} latency at {expected}, got [{got}].")

        return True

    return assertion


def _the_demand_was(expected: DemandLevels) -> Assertion[DemandLevels | None]:
    def same(got: LoadLevels | None, wanted: LoadLevels | None) -> bool:
        if got is None or wanted is None:
            return got is wanted

        return (isclose(got.before, wanted.before)
                and isclose(got.while_broken, wanted.while_broken)
                and isclose(got.at_its_highest, wanted.at_its_highest))

    def assertion(measured: DemandLevels | None) -> bool:
        if (measured is None
                or not same(measured.requests, expected.requests)
                or not same(measured.cpu_share, expected.cpu_share)):
            raise AssertionError(f"Expected the demand at {expected}, got [{measured}].")

        return True

    return assertion


# The requests a minute `_a_bucket` carries unless told otherwise.
_THE_BUCKETS_VOLUME = 1_000


def _a_bucket(at: datetime,
              error_rate: float = DONT_CARE_ERROR_RATE,
              rule_reading: RuleReading | None = None,
              p50_ms: int = 20,
              p95_ms: int = 40,
              request_volume: int = _THE_BUCKETS_VOLUME,
              cpu_used_cores: float | None = 0.77,
              cpu_limit_cores: float | None = 3.0) -> MetricBucket:
    return MetricBucket(
        bucket_id=the_minute(at),
        error_rate=error_rate,
        p50_ms=p50_ms,
        p95_ms=p95_ms,
        p99_ms=90,
        request_volume=request_volume,
        memory_used_bytes=440 * 1024**2,
        process_start_time_seconds=1_756_000_000.0,
        cpu_used_cores=cpu_used_cores,
        cpu_limit_cores=cpu_limit_cores,
        rule_reading=rule_reading
    )


def _counts_failed_requests(expected: int) -> Assertion[ErrorRates | None]:
    def assertion(measured: ErrorRates | None) -> bool:
        if measured is None or measured.failed_requests != expected:
            raise AssertionError(
                f"Expected [{expected}] failed requests, got "
                f"[{measured.failed_requests if measured else None}].")

        return True

    return assertion


def _is_a_rise_of(expected: float) -> Assertion[ErrorRates | None]:
    def assertion(measured: ErrorRates | None) -> bool:
        if measured is None or not isclose(measured.rise, expected):
            raise AssertionError(
                f"Expected a rise of [{expected}], got "
                f"[{measured.rise if measured else None}]."
            )
        return True

    return assertion


def _goes_on_its_own_to(usual_ceiling: float | None,
                        usual_worst: float | None) -> Assertion[ErrorRates | None]:
    def assertion(measured: ErrorRates | None) -> bool:
        said = (measured.usual_ceiling, measured.usual_worst) if measured else None

        if said is None or not all(
                (got is None and wanted is None)
                or (got is not None and wanted is not None and isclose(got, wanted))
                for got, wanted in zip(said, (usual_ceiling, usual_worst), strict=True)):
            raise AssertionError(
                f"Expected the error rate to go on its own to [{usual_ceiling}] on average "
                f"and [{usual_worst}] at worst, got {said}.")

        return True

    return assertion


def _the_calm_s_worst_minute_is(calm_worst: float) -> Assertion[ErrorRates | None]:
    def assertion(measured: ErrorRates | None) -> bool:
        said = measured.calm_worst if measured else None

        if said is None or not isclose(said, calm_worst):
            raise AssertionError(
                f"Expected the calm's worst minute to be [{calm_worst}], got [{said}].")

        return True

    return assertion


def _its_variation_is_known() -> Assertion[ErrorRates | None]:
    def assertion(measured: ErrorRates | None) -> bool:
        said = (measured.usual_ceiling, measured.usual_worst) if measured else None

        if said is None or None in said:
            raise AssertionError(
                f"Expected how high the rate goes on its own to be known, got {said}.")

        return True

    return assertion


def _the_levels_are(baseline: float,
                    while_broken: float,
                    at_its_worst: float) -> Assertion[ErrorRates | None]:
    """That all three levels came back, not only the rise.

    The rise answers attribution - how much of the traffic failed that would
    not have failed anyway - and the levels answer severity. One number was
    being asked both questions, and the labelling defect is what that looked
    like from the outside.
    """
    def assertion(measured: ErrorRates | None) -> bool:
        if measured is None:
            raise AssertionError("Expected three levels, nothing was measured.")

        got = (measured.baseline, measured.while_broken, measured.at_its_worst)
        expected = (baseline, while_broken, at_its_worst)

        if not all(isclose(one, other) for one, other in zip(got, expected, strict=True)):
            raise AssertionError(f"Expected levels {expected}, got {got}")

        return True

    return assertion


def _the_rules_levels_are(expected: RuleSeriesLevels) -> Assertion[RuleSeriesLevels | None]:
    def assertion(measured: RuleSeriesLevels | None) -> bool:
        if measured is None:
            raise AssertionError(
                f"Expected the rule's series measured at {expected}, nothing was measured.")

        got = (measured.baseline, measured.while_broken, measured.at_its_worst)
        wanted = (expected.baseline, expected.while_broken, expected.at_its_worst)

        if (
            not all(isclose(one, other) for one, other in zip(got, wanted, strict=True))
            or measured.worse_when != expected.worse_when
        ):
            raise AssertionError(f"Expected the rule's series at {expected}, got {measured}.")

        return True

    return assertion


def _the_rules_line_is(expected: float | None) -> Assertion[RuleSeriesLevels | None]:
    def assertion(measured: RuleSeriesLevels | None) -> bool:
        if measured is None:
            raise AssertionError(
                f"Expected the rule's series measured with its line at {expected}, "
                f"nothing was measured.")

        if measured.line != expected:
            raise AssertionError(
                f"Expected the rule's line at {expected}, got {measured.line}.")

        return True

    return assertion


def _no_rules_series_was_measured() -> Assertion[RuleSeriesLevels | None]:
    def assertion(measured: RuleSeriesLevels | None) -> bool:
        if measured is not None:
            raise AssertionError(
                f"Expected the rule's series left unmeasured, got [{measured}].")

        return True

    return assertion


def _nothing_could_be_measured() -> Assertion[ErrorRates | None]:
    def assertion(measured: ErrorRates | None) -> bool:
        if measured is not None:
            raise AssertionError(
                f"Expected no measurement where one side of it is missing, "
                f"got [{measured}].")
        return True

    return assertion
