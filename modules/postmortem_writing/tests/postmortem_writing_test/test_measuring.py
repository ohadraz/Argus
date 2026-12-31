"""Everything about an incident that is a number, measured before anything is
asked of a model.

One function, because the figures are not independent: the loss is a
subtraction between two windows, both windows are dated from the same instant,
and the currency the answer is published in is a property of the table that
converted them. Measured separately they could disagree with each other, and a
document whose duration and whose loss describe different incidents is worse
than one carrying neither.

Two costs, and they are the same kind of thing: what the outage cost customers,
and what the response cost the business. Both are money, both come from ports,
and both are reported side by side on the page - so both are measured here.

Nothing here is a judgement and no figure rests on another's absence. Metrics
nobody could read cost the document a sentence of narrative; they do not touch
the money, because the money was measured by the party that took it.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from math import isclose
from unittest.mock import Mock, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    the_answer_was,
    these_were_collected,
)
from evidence_contract import (
    Measure,
    MetricBucket,
    RuleLine,
    RuleReading,
    SeriesQuery,
    Unit,
    Window,
)
from incident_cost import Revenue
from mitigation_contract import Verdict
from postmortem_writing import EngagedResponder, IncidentEvidence
from postmortem_writing.estimate import (
    DemandLevels,
    LatencyLevels,
    LoadLevels,
    RuleSeriesLevels,
    RuleSeriesSpan,
    Unmeasured,
    calm_to_read_for,
)
from postmortem_writing.measuring import Measurements, measure
from postmortem_writing.sources import AlertRule, EngagementAnswer, Metrics

from postmortem_writing_test.framework.builders import (
    ENDED_AT,
    ONSET,
    RECORDED_RECOVERY_AT,
    RECOVERED_AT,
    SOME_CURRENCY,
    SOME_OTHER_CURRENCY,
    STARTED_AT,
    a_bucket,
    a_resolution,
    an_action,
    an_alert_rule,
    an_engagement_source_reporting_each,
    an_engagement_source_that_cannot_answer,
    an_evidence_bundle,
    hours_between,
    metrics_recording_the_rule_into,
    metrics_recording_the_window_into,
    metrics_showing_error_rates,
    metrics_that_answer_with_nothing,
    metrics_that_recovered,
    metrics_that_stop_at_the_onset,
    metrics_whose_rule_series_went,
    rates_published,
    revenue_that_was,
    some_sources,
)

SOME_TITLE = "Senior Kuki"
SOME_ENGAGED_MINUTES = 30

A_WEEK = timedelta(weeks=1)
A_MINUTE = timedelta(minutes=1)

# How long the paging rule waits and how far back its condition looks, and
# the line it pages above.
SOME_WAIT = timedelta(minutes=5)
SOME_LOOK_BACK = timedelta(minutes=1)
SOME_LINE = 0.1


@pytest.mark.unit
def test_the_incident_is_measured_from_its_onset_rather_than_from_the_alert() -> None:
    # The two differ by however long the alert rule took to trip. Counting
    # those minutes as calm trade would raise the baseline using the very
    # minutes the shop was already failing in, and shorten the incident the
    # loss is spread over - wrong twice, both times flatteringly.
    an_incident_dated_from_its_onset = hours_between(ONSET, ENDED_AT)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(started_at=STARTED_AT,
                                           ended_at=ENDED_AT,
                                           onset_at=ONSET)
        ) \
        .when(
            lambda: measure(evidence, some_sources())
        ) \
        .then(
            _ran_for(an_incident_dated_from_its_onset)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("lasting", "weeks_back"), [
    (timedelta(minutes=10), 1),
    (timedelta(days=8), 2)
])
def test_takings_are_compared_at_the_incident_s_own_hours_whole_weeks_earlier(
        lasting: timedelta, weeks_back: int) -> None:
    # The same hours on the same weekday, so a shop's day and week cancel out:
    # a morning incident against the night before it is a loss the morning rush
    # invented. Far enough back that the stretch never overlaps the incident.
    recovered = ONSET + lasting
    back = A_WEEK * weeks_back
    windows_asked_for: Kept[tuple[datetime, datetime]] = Kept()

    Scenario() \
        .given(
            evidence := an_evidence_bundle(ended_at=recovered + timedelta(minutes=5),
                                           recorded_recovery_at=recovered)
        ) \
        .when(
            lambda: measure(
                evidence,
                some_sources(metrics=metrics_that_recovered(),
                             revenue=_revenue_recording_the_windows_into(windows_asked_for)))
        ) \
        .then(
            _asked_for_the_takings_over([(ONSET - 2 * back, recovered - 2 * back),
                                         (ONSET - back, recovered - back),
                                         (ONSET, recovered)],
                                        windows_asked_for)
        )


@pytest.mark.unit
def test_the_takings_a_loss_is_worked_out_from_are_the_incident_s_service_s() -> None:
    services_asked_for: Kept[str] = Kept()

    def noting_the_service(service: str,
                           dont_care_start: datetime,
                           dont_care_end: datetime) -> Mapping[str, Decimal] | None:
        services_asked_for.take(service)

        return {}

    Scenario() \
        .given(evidence := an_evidence_bundle()) \
        .when(lambda: measure(evidence, some_sources(metrics=metrics_that_recovered(),
                                                     revenue=noting_the_service))) \
        .then(these_were_collected(services_asked_for, [evidence.service] * 3))


@pytest.mark.unit
def test_a_currency_first_taken_during_the_incident_is_measured_as_converted() -> None:
    # The document says each rate its loss rests on, and it is written from what
    # was measured: a currency lost here is a conversion no reader is told of.
    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(
                evidence,
                some_sources(
                    metrics=metrics_that_recovered(),
                    revenue=revenue_that_was(
                        per_hour={SOME_CURRENCY: 1_200},
                        until=ONSET,
                        and_then={SOME_CURRENCY: Decimal("100.00"),
                                  SOME_OTHER_CURRENCY: Decimal("40.00")}),
                    rates=rates_published(on=ONSET.date(),
                                          per_unit={SOME_OTHER_CURRENCY: Decimal("0.80")},
                                          base=SOME_CURRENCY)))
        ) \
        .then(
            _converted(SOME_OTHER_CURRENCY)
        )


@pytest.mark.unit
def test_an_incident_with_no_onset_is_not_costed() -> None:
    # No onset means no minute departed from baseline (spec §9): there is no
    # measured incident to attribute a loss to. Dating one from the alert would
    # invent a window nobody measured, and the alert is late by however long
    # the rule took to trip - so the figure would be both fabricated and short.
    #
    # The duration is still measured, from the alert, because the model is told
    # how long the incident ran whether or not anybody can price it.
    an_incident_dated_from_the_alert = hours_between(STARTED_AT, ENDED_AT)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None)
        ) \
        .when(
            lambda: measure(evidence, some_sources())
        ) \
        .then(
            all_of(
                _nothing_was_costed(),
                _ran_for(an_incident_dated_from_the_alert)
            )
        )


@pytest.mark.unit
def test_an_incident_with_no_onset_runs_from_its_sender_s_alert_not_its_opening() -> None:
    # A sender holds an alert back before delivering it. Measured from the
    # incident's opening, the duration ran from a later instant than the one
    # the brief and the page say it began at.
    some_alert_before_the_opening = STARTED_AT - timedelta(minutes=20)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None,
                                           alerted_at=some_alert_before_the_opening)
        ) \
        .when(
            lambda: measure(evidence, some_sources())
        ) \
        .then(
            _ran_for(hours_between(some_alert_before_the_opening, ENDED_AT))
        )


@pytest.mark.unit
def test_a_disproven_alarm_is_measured_over_the_minutes_its_rule_looked_at_before_firing(
) -> None:
    # The grounds of the disproof, in figures: the alarm claims its condition
    # held over its wait and how far it looks back, and these are the minutes
    # it claims it held in - given only that no minute departed, a reader takes
    # the disproof on trust. From the minute that stretch began inside to the
    # alert's own; the minute before and the one after are no part of it.
    alert_at = ONSET + timedelta(minutes=8, seconds=22)
    first_minute = (alert_at - SOME_WAIT - SOME_LOOK_BACK).replace(second=0)
    last_minute = alert_at.replace(second=0)
    inside = {first_minute: 0.0, first_minute + A_MINUTE * 3: 0.015, last_minute: 0.01}

    Scenario() \
        .given(
            evidence := _an_alarm_closed_seconds_after_it_fired(alerted_at=alert_at, disproven=True)
        ) \
        .when(
            lambda: measure(evidence,
                            some_sources(metrics=_the_rules_series_reading(
                                             {**inside,
                                              first_minute - A_MINUTE: 0.5,
                                              last_minute + A_MINUTE: 0.9}),
                                         alert_rule=_a_rule_waiting_and_looking_back())
                            ).rule_series_before_the_alert
        ) \
        .then(
            the_answer_was(RuleSeriesSpan(lowest=min(inside.values()),
                                          highest=max(inside.values()),
                                          first_minute=first_minute,
                                          last_minute=last_minute,
                                          line=SOME_LINE))
        )


@pytest.mark.unit
def test_an_alarm_not_disproven_is_not_measured_before_its_alert() -> None:
    # Only a disproof rests on those minutes; any other ending is measured
    # over the stretch the service was broken.
    some_alert_at = ONSET + timedelta(minutes=8, seconds=22)

    Scenario() \
        .given(
            evidence := _an_alarm_closed_seconds_after_it_fired(alerted_at=some_alert_at,
                                                                disproven=False)
        ) \
        .when(
            lambda: measure(evidence,
                            some_sources(metrics=_the_rules_series_reading(
                                             {some_alert_at.replace(second=0): 0.01}),
                                         alert_rule=_a_rule_waiting_and_looking_back())
                            ).rule_series_before_the_alert
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_metrics_that_cannot_be_read_leave_the_rise_unknown_and_the_money_alone() -> None:
    # The rise in errors is told to the model and nothing else: what the
    # incident cost is a subtraction between two sums the payment provider
    # reported. So metrics nobody could read cost the document a sentence of
    # narrative and not its figure - which is the point of measuring the loss
    # rather than modelling it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(
                evidence, some_sources(metrics=metrics_that_answer_with_nothing()))
        ) \
        .then(
            all_of(
                _the_rise_is_unknown(),
                _something_was_costed()
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("unread", [True, False])
def test_a_memory_missing_from_a_minute_read_is_measured_as_unread(*, unread: bool) -> None:
    a_window = [a_bucket(at=ONSET + minute * A_MINUTE, error_rate=0.0) for minute in range(3)]

    if unread:
        a_window[1] = a_window[1].model_copy(update={"memory_used_bytes": None})

    Scenario() \
        .given(sources := some_sources(metrics=create_autospec(Metrics, return_value=a_window))) \
        .when(lambda: measure(an_evidence_bundle(), sources).memory_unread) \
        .then(the_answer_was(unread))


@pytest.mark.unit
@pytest.mark.parametrize("lacked", [True, False])
def test_the_memory_of_a_disproven_alarm_is_unread_where_its_disproof_lacked_it(
        *, lacked: bool) -> None:
    # The disproof was made on another window than the one read here, which says the
    # opposite both ways round.
    a_window = [a_bucket(at=ONSET, error_rate=0.0).model_copy(
        update={} if lacked else {"memory_used_bytes": None})]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None, disproven=True).model_copy(
                update={"disproof_lacked_the_memory": lacked}),
            sources := some_sources(metrics=create_autospec(Metrics, return_value=a_window))
        ) \
        .when(
            lambda: measure(evidence, sources).memory_unread
        ) \
        .then(
            the_answer_was(lacked)
        )


@pytest.mark.unit
def test_metrics_that_cannot_be_read_say_why_the_rise_is_unknown() -> None:
    # An unknown rise alone leaves the reader to guess: an empty read and a read
    # that held no calm minute are different gaps, and only one is an outage.
    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(
                evidence, some_sources(metrics=metrics_that_answer_with_nothing())
            ).error_rates_unmeasured
        ) \
        .then(
            the_answer_was(Unmeasured.NOTHING_READ)
        )


@pytest.mark.unit
def test_the_rise_is_measured_against_the_calm_minutes_before_the_incident() -> None:
    # Not the raw rate during it. A service that always fails two requests in a
    # hundred did not start doing so because of this incident, and charging
    # those to it overstates the story by the same amount every time.
    some_baseline_error_rate = 0.02
    some_error_rate_during_the_incident = 0.30

    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(
                evidence,
                some_sources(metrics=metrics_showing_error_rates(
                    baseline=some_baseline_error_rate,
                    during=some_error_rate_during_the_incident)))
        ) \
        .then(
            _the_rise_was(some_error_rate_during_the_incident - some_baseline_error_rate)
        )


@pytest.mark.unit
def test_every_figure_is_measured_to_the_minute_the_service_came_back() -> None:
    # The defect. Argus held this incident for thirty minutes and the service
    # was broken for ten of them: the mitigation landed, the metrics
    # recovered, and the verification wait, the code-fix attempt and the
    # write-up all ran afterwards. Measured to the close, the rise averages
    # twenty healthy minutes in with ten broken ones and reads as almost
    # nothing - or, on a quieter baseline, as less than nothing.
    #
    # Recovery is read off the series and nothing else. Not the moment the
    # action was applied, and not the verdict that confirmed it: those say
    # when Argus acted, and a service does not recover because somebody acted
    # on it.
    some_baseline_error_rate = 0.02
    some_error_rate_while_broken = 0.30
    ten_of_the_thirty_minutes = 10 / 60

    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(
                evidence,
                some_sources(metrics=metrics_that_recovered(
                    baseline=some_baseline_error_rate,
                    during=some_error_rate_while_broken)))
        ) \
        .then(all_of(
            _it_was_back_to_normal_at(RECOVERED_AT),
            _ran_for(ten_of_the_thirty_minutes),
            _the_rise_was(some_error_rate_while_broken - some_baseline_error_rate)
        ))


@pytest.mark.unit
def test_an_incident_still_broken_when_the_metrics_run_out_reports_no_recovery() -> None:
    # Not a recovery at the last minute read, which is what falling back to
    # the close amounts to. The read still has to end somewhere - a window
    # cannot be unbounded - so it ends at the close and the absent recovery is
    # the mark saying so. Every figure measured over it is then a lower bound,
    # and whatever renders them has to say which it is holding.
    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(evidence, some_sources())
        ) \
        .then(_it_never_recovered())


@pytest.mark.unit
def test_an_incident_watched_and_never_seen_to_recover_reports_no_recovery() -> None:
    # The recovery belongs to the party that was watching at the time, and so
    # does its absence: Mitigation watched and never saw the service come back.
    # Asked again of this window, a service that flaps shows a lull that reads as
    # a recovery in one run and not in the next.
    some_baseline_error_rate = 0.02
    some_error_rate_while_broken = 0.30

    Scenario() \
        .given(
            evidence := an_evidence_bundle(watched_and_never_recovered=True)
        ) \
        .when(
            lambda: measure(
                evidence,
                some_sources(metrics=metrics_that_recovered(
                    baseline=some_baseline_error_rate,
                    during=some_error_rate_while_broken)))
        ) \
        .then(
            _it_never_recovered()
        )


@pytest.mark.unit
def test_a_recovery_read_off_the_series_is_never_dated_before_the_onset() -> None:
    # Where nothing recorded a recovery it is read off the series, and the series
    # opens an hour before the onset. On a service that flapped before this
    # incident, the first persisted run in it is the earlier episode, whose end
    # is a recovery from an incident that had not yet begun.
    the_minute_it_came_back = ONSET + timedelta(minutes=3)

    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(evidence,
                            some_sources(metrics=_metrics_that_flapped_before_the_onset()))
        ) \
        .then(
            _it_was_back_to_normal_at(the_minute_it_came_back)
        )


def _metrics_that_flapped_before_the_onset() -> Metrics:
    """Calm, an earlier episode - higher than this incident, and over - calm
    again, then three minutes of the incident from `ONSET`, and calm to the
    close."""
    some_calm_rate = 0.01
    calm_before = [some_calm_rate] * 6
    earlier_episode = [some_calm_rate * 9, some_calm_rate * 18, some_calm_rate * 18]
    calm_between = [some_calm_rate] * 4
    the_incident = [some_calm_rate * 4] * 3
    calm_after = [some_calm_rate] * 28
    first_minute = ONSET - timedelta(
        minutes=len(calm_before) + len(earlier_episode) + len(calm_between)
    )

    def metrics_between(dont_care_service: str,
                        dont_care_window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        return [
            a_bucket(at=first_minute + timedelta(minutes=minute), error_rate=rate)
            for minute, rate in enumerate(
                calm_before + earlier_episode + calm_between + the_incident + calm_after
            )
        ]

    return metrics_between


# What the service fails at when nothing is wrong, in the cases that read a calm
# hour before the onset and their own minutes from it.
_A_CALM_RATE = 0.01


@pytest.mark.unit
def test_an_incident_longer_than_the_calm_read_before_it_ends_where_its_action_ended_it() -> None:
    # Two hours of incident against the hour of calm before it. The range the
    # service keeps was read from the quietest half of all of it, which is mostly
    # the incident - and a service that had come back was said never to have. The
    # minute the action fell inside is part broken still, and is not the end of it.
    the_minute_it_was_acted_on = ONSET + timedelta(hours=2)
    the_minute_it_came_back = the_minute_it_was_acted_on + timedelta(minutes=1)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(ended_at=the_minute_it_came_back + timedelta(minutes=20))
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=_metrics_reading_from_the_onset(
                [_A_CALM_RATE * 30] * 120 + [_A_CALM_RATE * 4] + [_A_CALM_RATE] * 20
            )))
        ) \
        .then(
            _it_was_back_to_normal_at(the_minute_it_came_back)
        )


@pytest.mark.unit
def test_an_incident_that_only_eased_after_its_first_minutes_has_not_ended() -> None:
    # Failing worst in its first five minutes and up ever since. For most of the
    # window, what it eased to was taken for the range the service keeps, and the
    # incident was said to be over five minutes in.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(ended_at=ONSET + timedelta(minutes=110))
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=_metrics_reading_from_the_onset(
                [_A_CALM_RATE * 30] * 5 + [_A_CALM_RATE * 8] * 105
            )))
        ) \
        .then(_it_never_recovered())


@pytest.mark.unit
def test_an_incident_only_its_rules_line_tells_from_the_calm_ends_where_the_line_was_left() -> None:
    # Too small to depart from its calm, it had no end, and every figure of it was called a
    # lower bound.
    a_usual_reading, a_reading_just_past_the_line = SOME_LINE * 0.8, SOME_LINE * 1.02
    minutes_past_it = 10
    readings = ([a_usual_reading] * 60 + [a_reading_just_past_the_line] * minutes_past_it
                + [a_usual_reading] * 15)
    first_minute = ONSET - timedelta(minutes=60)

    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=_the_rules_series_reading({
                first_minute + timedelta(minutes=minute): reading
                for minute, reading in enumerate(readings)
            })))
        ) \
        .then(
            _it_was_back_to_normal_at(ONSET + timedelta(minutes=minutes_past_it))
        )


def _metrics_reading_from_the_onset(error_rates: list[float]) -> Metrics:
    """The calm hour before `ONSET`, and then a minute per rate from it."""
    the_hour = [_A_CALM_RATE] * 60
    first_minute = ONSET - timedelta(minutes=len(the_hour))

    def metrics_between(dont_care_service: str,
                        dont_care_window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        return [
            a_bucket(at=first_minute + timedelta(minutes=minute), error_rate=rate)
            for minute, rate in enumerate(the_hour + error_rates)
        ]

    return metrics_between


@pytest.mark.unit
def test_where_the_service_came_back_is_judged_on_the_hour_before_it_only() -> None:
    # The calm read further back is for how far the rate varies. Where the
    # service came back is judged on the window it always was: a noisier
    # stretch hours earlier raises the bar a minute is told apart by, and
    # leaves a service that came back never back at all.
    the_minute_it_came_back = ONSET + timedelta(minutes=3)

    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(evidence,
                            some_sources(metrics=_metrics_noisier_hours_before_the_onset()))
        ) \
        .then(
            _it_was_back_to_normal_at(the_minute_it_came_back)
        )


def _metrics_noisier_hours_before_the_onset() -> Metrics:
    """Five hours at three times the calm rate, the calm hour, three minutes of
    the incident from `ONSET`, and calm to the close."""
    some_calm_rate = 0.01
    hours_before = [some_calm_rate * 3] * 300
    the_hour = [some_calm_rate] * 60
    the_incident = [some_calm_rate * 4] * 3
    calm_after = [some_calm_rate] * 27
    first_minute = ONSET - timedelta(minutes=len(hours_before) + len(the_hour))

    def metrics_between(dont_care_service: str,
                        dont_care_window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        return [
            a_bucket(at=first_minute + timedelta(minutes=minute), error_rate=rate)
            for minute, rate in enumerate(hours_before + the_hour + the_incident + calm_after)
        ]

    return metrics_between


@pytest.mark.unit
def test_metrics_that_stopped_hours_before_the_onset_leave_a_metrics_gap_from_it() -> None:
    # The calm is read back further than the hour, so a source whose rows
    # stopped two hours before the onset answers with them: it was read, and
    # collected nothing from the onset on - which is not a source that could
    # not answer.
    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(evidence,
                            some_sources(metrics=_metrics_that_stopped_hours_before_the_onset()))
        ) \
        .then(
            _the_metrics_stopped_at(ONSET)
        )


def _metrics_that_stopped_hours_before_the_onset() -> Metrics:
    """Ten calm minutes ending two hours before `ONSET`, and nothing after -
    each minute answered only where the window asked for covers it."""
    some_calm_rate = 0.01
    collected = [ONSET - timedelta(hours=2, minutes=minute) for minute in range(1, 11)]

    def metrics_between(dont_care_service: str,
                        window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        return [a_bucket(at=at, error_rate=some_calm_rate)
                for at in collected if at in window]

    return metrics_between


@pytest.mark.unit
def test_an_incident_whose_metrics_stop_at_the_onset_has_a_metrics_gap_from_it() -> None:
    # A lower bound is not the whole of it. "Still broken when the metrics ran
    # out" and "nothing was collected from the onset on" both leave no recovery,
    # and they are different facts: the first measured a service in trouble to
    # the end of the window, the second measured nothing at all after the onset.
    # A document that said only the first would be reporting a short window as
    # an incident.
    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(evidence,
                            some_sources(metrics=metrics_that_stop_at_the_onset()))
        ) \
        .then(all_of(
            _it_never_recovered(),
            _the_metrics_stopped_at(ONSET)
        ))


@pytest.mark.unit
def test_an_incident_whose_metrics_went_on_was_observed_throughout() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_that_recovered()))
        ) \
        .then(_the_metrics_never_stopped())


@pytest.mark.unit
def test_metrics_that_could_not_be_read_are_not_said_to_have_stopped() -> None:
    # An empty read is a source that did not answer, not a shop nobody collected
    # from. Saying it went unobserved would be a claim about the service drawn
    # from a failure of the read.
    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(evidence,
                            some_sources(metrics=metrics_that_answer_with_nothing()))
        ) \
        .then(_the_metrics_never_stopped())


@pytest.mark.unit
def test_an_incident_closed_before_its_first_minute_could_be_reported_has_no_metrics_gap() -> None:
    # A read holds no minute the source has not reported yet, and the newest it
    # can hold by the close is the close's own minute less the source's lag. An
    # incident closed sooner than its first minute is reported finds no row after
    # it began however well the service was watched - the window had not arrived,
    # which is no loss of sight. A disproven alarm is the incident that closes
    # this fast.
    a_source_a_minute_late = 1
    alerted_at = ONSET + timedelta(seconds=7)
    closed_at = ONSET + timedelta(minutes=1, seconds=30)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(started_at=alerted_at,
                                           ended_at=closed_at,
                                           onset_at=None)
        ) \
        .when(
            lambda: measure(evidence,
                            some_sources(
                                metrics=metrics_that_stop_at_the_onset(),
                                metrics_reporting_lag_minutes=a_source_a_minute_late))
        ) \
        .then(_the_metrics_never_stopped())


@pytest.mark.unit
def test_metrics_that_resume_in_the_minute_argus_acted_in_end_the_gap_at_the_action() -> None:
    # An action that restores the sight puts rows after the onset, and counted as
    # sight they answered the question with what the action did about it: a blind
    # spot read as a service broken to the close, its error rate while "broken"
    # taken from the minutes after the hole. The rows come back in the minute the
    # action fell in, which holds only the seconds after it - so the stretch the
    # metrics did not cover ends at the action, and nothing in it was measured.
    the_action = STARTED_AT + timedelta(minutes=2, seconds=20)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action("dont care", taken_at=the_action)])
        ) \
        .when(
            lambda: measure(evidence, some_sources(
                metrics=_metrics_missing_until(the_action.replace(second=0))))
        ) \
        .then(all_of(
            _the_metrics_stopped_at(ONSET),
            _the_metrics_resumed_at(the_action),
            _it_was_back_to_normal_at(the_action),
            _ran_for(hours_between(ONSET, the_action)),
            _the_rise_is_unknown(),
            _the_error_rates_went_unmeasured_because(Unmeasured.NO_MINUTE_WHILE_BROKEN)
        ))


@pytest.mark.unit
def test_metrics_that_resume_as_a_person_reports_it_over_end_it_as_theirs_not_the_report() -> None:
    # The metrics coming back end the stretch they did not cover, and a person's
    # report landing at the same instant is no second end: said as their report,
    # the page would tell a resume as a word nobody had to take.
    the_action = STARTED_AT + timedelta(minutes=2, seconds=20)
    dont_care_reporter = "Some Person"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action("dont care", taken_at=the_action)],
                                           resolution=a_resolution(the_action,
                                                                   by=dont_care_reporter))
        ) \
        .when(
            lambda: measure(evidence, some_sources(
                metrics=_metrics_missing_until(the_action.replace(second=0))))
        ) \
        .then(all_of(
            _the_metrics_resumed_at(the_action),
            _it_was_back_to_normal_at(the_action),
            _it_was_reported_by(None)
        ))


@pytest.mark.unit
def test_metrics_back_in_the_minute_before_the_write_answered_end_the_gap_at_the_action() -> None:
    # What CI met, as the write-up reads it. The plan was read late in a minute,
    # the shop restored its rows from that minute, and the write's answer - which
    # dates the action - came back in the next. Up to the answer's minute, the
    # restored rows sat before the action and read as the sight never lost. Up to
    # the minute the action is dated from - the plan's read, before the write was
    # sent - they are the action's own, and the stretch ends at the action.
    the_plan_s_read = STARTED_AT + timedelta(minutes=2, seconds=58)
    the_action = STARTED_AT + timedelta(minutes=3, seconds=1)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action("dont care", taken_at=the_action,
                                                              acted_from=the_plan_s_read)])
        ) \
        .when(
            lambda: measure(evidence, some_sources(
                metrics=_metrics_missing_until(the_plan_s_read.replace(second=0))))
        ) \
        .then(all_of(
            _the_metrics_stopped_at(ONSET),
            _the_metrics_resumed_at(the_action),
            _ran_for(hours_between(ONSET, the_action))
        ))


@pytest.mark.unit
def test_metrics_that_resume_minutes_after_argus_acted_resume_at_their_first_minute() -> None:
    the_action = STARTED_AT + timedelta(minutes=2, seconds=20)
    the_first_minute_back = STARTED_AT + timedelta(minutes=4)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action("dont care", taken_at=the_action)])
        ) \
        .when(
            lambda: measure(evidence, some_sources(
                metrics=_metrics_missing_until(the_first_minute_back)))
        ) \
        .then(all_of(
            _the_metrics_stopped_at(ONSET),
            _the_metrics_resumed_at(the_first_minute_back),
            _ran_for(hours_between(ONSET, the_first_minute_back))
        ))


@pytest.mark.unit
def test_metrics_read_between_the_onset_and_the_action_were_never_lost() -> None:
    # A row before the minute Argus acted in is the sight being there: the
    # incident was watched, whatever the action did after.
    the_action = STARTED_AT + timedelta(minutes=2, seconds=20)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action("dont care", taken_at=the_action)])
        ) \
        .when(
            lambda: measure(evidence, some_sources(
                metrics=_metrics_missing_until(the_action.replace(second=0) - A_MINUTE)))
        ) \
        .then(all_of(
            _the_metrics_never_stopped(),
            _the_metrics_never_resumed()
        ))


@pytest.mark.unit
def test_an_action_inside_the_onset_s_own_minute_loses_no_sight() -> None:
    # No whole minute lies between the onset and the minute Argus acted in, so
    # there is none a read could have held: the window had not arrived, which is
    # no loss of sight - the same reason as an incident closed that fast.
    the_action = ONSET + timedelta(seconds=30)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action("dont care", taken_at=the_action)])
        ) \
        .when(
            lambda: measure(evidence, some_sources(
                metrics=_metrics_missing_until(ONSET + A_MINUTE)))
        ) \
        .then(_the_metrics_never_stopped())


@pytest.mark.unit
def test_an_action_inside_the_onset_s_own_minute_leaves_metrics_that_never_came_back_stopped(
) -> None:
    # Only rows back after such an action are no loss of sight. With none at
    # all, the metrics stopped at the onset, as they did before Argus acted.
    the_action = ONSET + timedelta(seconds=30)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action("dont care", taken_at=the_action)])
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_that_stop_at_the_onset()))
        ) \
        .then(all_of(
            _the_metrics_stopped_at(ONSET),
            _the_metrics_never_resumed()
        ))


@pytest.mark.unit
def test_metrics_that_resume_past_the_rule_s_line_are_not_back_to_normal() -> None:
    # The stretch still ends where they resumed, but the rows it resumed with
    # read on the firing side of the paging rule's line: back to normal is what
    # the metrics show, and these did not.
    the_action = STARTED_AT + timedelta(minutes=2, seconds=20)
    some_reading_past_the_line = SOME_LINE * 5

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action("dont care", taken_at=the_action)])
        ) \
        .when(
            lambda: measure(evidence, some_sources(
                metrics=_metrics_missing_until(the_action.replace(second=0),
                                               reading_back=some_reading_past_the_line)))
        ) \
        .then(all_of(
            _the_metrics_resumed_at(the_action),
            _it_never_recovered(),
            _ran_for(hours_between(ONSET, the_action))
        ))


@pytest.mark.unit
def test_metrics_that_never_resumed_after_argus_acted_still_stopped() -> None:
    the_action = STARTED_AT + timedelta(minutes=2, seconds=20)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action("dont care", taken_at=the_action)])
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_that_stop_at_the_onset()))
        ) \
        .then(all_of(
            _the_metrics_stopped_at(ONSET),
            _the_metrics_never_resumed()
        ))


def _metrics_missing_until(resumed_in: datetime, reading_back: float | None = None) -> Metrics:
    """Ten calm minutes before `ONSET`, nothing from it, and calm minutes again
    from `resumed_in` to `ENDED_AT` - each carrying the paging rule's series at
    `reading_back` against a line at `SOME_LINE`, where that is given."""
    some_calm_rate = 0.01
    back = int((ENDED_AT - resumed_in) / A_MINUTE)

    def metrics_between(dont_care_service: str,
                        dont_care_window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        return [
            *(a_bucket(at=ONSET - timedelta(minutes=minute), error_rate=some_calm_rate)
              for minute in range(10, 0, -1)),
            *(a_bucket(at=resumed_in + timedelta(minutes=minute), error_rate=some_calm_rate,
                       rule_reading=(RuleReading(value=reading_back, worse_when="above",
                                                 line=RuleLine(at=SOME_LINE, fires_on_it=False))
                                     if reading_back is not None else None))
              for minute in range(back))
        ]

    return metrics_between


@pytest.mark.unit
def test_the_impact_ends_where_the_service_was_back_to_normal_after_its_recorded_recovery() -> None:
    # Mitigation records when the service fell off the incident's own level,
    # which is what its verdict needs. The harm is over when the service is
    # back inside the range it keeps when nothing is wrong, and a fix landing
    # mid-minute leaves the minutes between the two still broken. The metrics
    # here are broken until RECOVERED_AT and the record says RECORDED_RECOVERY_AT,
    # earlier: looking starts at the record and ends at the first normal minute.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(recorded_recovery_at=RECORDED_RECOVERY_AT)
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_that_recovered()))
        ) \
        .then(
            _it_was_back_to_normal_at(RECOVERED_AT)
        )


@pytest.mark.unit
def test_no_minute_before_the_recorded_recovery_is_where_it_was_back_to_normal() -> None:
    # The record is where looking starts, and belongs to the party that was
    # watching: a lull before Mitigation saw the service leave the incident is
    # not the end of it.
    the_record = RECOVERED_AT + timedelta(minutes=2)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(recorded_recovery_at=the_record)
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_that_recovered()))
        ) \
        .then(
            _it_was_back_to_normal_at(the_record)
        )


@pytest.mark.unit
def test_a_service_never_back_to_normal_after_its_recorded_recovery_reports_no_end() -> None:
    # Off the incident's level and never back inside its range by the last
    # minute read: every figure a lower bound, said as such, rather than an end
    # dated at the record the minutes after it contradict.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(recorded_recovery_at=RECORDED_RECOVERY_AT)
        ) \
        .when(
            lambda: measure(evidence, some_sources())
        ) \
        .then(
            _it_never_recovered()
        )


@pytest.mark.unit
def test_a_confirmed_action_is_no_end_where_the_service_was_never_back_to_normal() -> None:
    # Mitigation confirms an action by the service leaving the incident's own
    # level. Never back inside its range, it had no recovery to credit to the
    # action, and the action's moment is not one.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                recorded_recovery_at=RECORDED_RECOVERY_AT,
                actions=[an_action("dont care", verdict=Verdict.CONFIRMED,
                                   taken_at=RECORDED_RECOVERY_AT)])
        ) \
        .when(
            lambda: measure(evidence, some_sources())
        ) \
        .then(
            _it_never_recovered()
        )


@pytest.mark.unit
def test_a_persons_resolution_is_where_the_incident_ended_whatever_the_series_reads() -> None:
    # A person saying the incident is over is the fact (spec §16). The series
    # here never gets back to normal, and searching it from the report would be
    # Argus testing the report against a level falling - which it may not do,
    # and which would end the incident nowhere. Said as theirs, by name: an end
    # a person's word set is not one the metrics showed.
    the_report = ENDED_AT - timedelta(minutes=1)
    the_reporter = "Some Person"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(resolution=a_resolution(the_report, by=the_reporter))
        ) \
        .when(
            lambda: measure(evidence, some_sources())
        ) \
        .then(all_of(
            _it_was_back_to_normal_at(the_report),
            _it_was_reported_by(the_reporter)
        ))


@pytest.mark.unit
def test_a_persons_resolution_ends_an_incident_mitigation_never_saw_recover() -> None:
    # Mitigation's looks said the service was still broken, and then a person
    # said it was over. The looks are Argus's answer and the report is the
    # person's, and the person's is the fact.
    the_report = ENDED_AT - timedelta(minutes=1)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(resolution=a_resolution(the_report),
                                           watched_and_never_recovered=True)
        ) \
        .when(
            lambda: measure(evidence, some_sources())
        ) \
        .then(
            _it_was_back_to_normal_at(the_report)
        )


@pytest.mark.unit
def test_a_recovery_argus_recorded_stands_over_a_later_resolution() -> None:
    # Not a contradiction of the report: Argus measured the service coming back,
    # and the person reported the incident over afterwards. The earlier
    # measurement is the better answer to when it came back - and the end is
    # the metrics', said as nobody's report.
    some_later_report = ENDED_AT - timedelta(minutes=1)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(recorded_recovery_at=RECORDED_RECOVERY_AT,
                                           resolution=a_resolution(some_later_report))
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_that_recovered()))
        ) \
        .then(all_of(
            _it_was_back_to_normal_at(RECOVERED_AT),
            _it_was_reported_by(None)
        ))


@pytest.mark.unit
def test_a_persons_resolution_ends_an_incident_its_recorded_recovery_never_ended() -> None:
    # Mitigation saw the service fall off the incident's level, and the minutes
    # after it never get back inside its normal range - so the recorded minute
    # answers nothing about when it was over. The person's report does.
    the_report = ENDED_AT - timedelta(minutes=1)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(recorded_recovery_at=RECORDED_RECOVERY_AT,
                                           resolution=a_resolution(the_report))
        ) \
        .when(
            lambda: measure(evidence, some_sources())
        ) \
        .then(
            _it_was_back_to_normal_at(the_report)
        )


@pytest.mark.unit
def test_a_service_back_to_normal_in_the_minute_its_fix_landed_ended_at_the_fix() -> None:
    # The minute holding the action reads as normal, and only its seconds after
    # the action can be: it says nothing of the seconds before. The end is the
    # action, and nothing was back before it.
    the_fix = RECOVERED_AT + timedelta(seconds=20)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                recorded_recovery_at=RECORDED_RECOVERY_AT,
                actions=[an_action("dont care", verdict=Verdict.CONFIRMED, taken_at=the_fix)])
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_that_recovered()))
        ) \
        .then(all_of(
            _it_was_back_to_normal_at(the_fix),
            _back_before_the_action(expected=False)
        ))


@pytest.mark.unit
def test_the_broken_stretch_stops_before_the_normal_minute_the_fix_landed_in() -> None:
    # The incident ends at the fix, seconds into the first normal minute - and
    # that minute read normal, so it is no part of the broken stretch. Counted
    # in, it pulled the rate while broken down towards the baseline. How long
    # it lasted still runs to the fix.
    some_baseline_error_rate = 0.02
    some_error_rate_while_broken = 0.30
    the_fix = RECOVERED_AT + timedelta(seconds=1)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                recorded_recovery_at=RECORDED_RECOVERY_AT,
                actions=[an_action("dont care", verdict=Verdict.CONFIRMED, taken_at=the_fix)])
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_that_recovered(
                baseline=some_baseline_error_rate,
                during=some_error_rate_while_broken)))
        ) \
        .then(all_of(
            _it_was_back_to_normal_at(the_fix),
            _ran_for(hours_between(ONSET, the_fix)),
            _the_rise_was(some_error_rate_while_broken - some_baseline_error_rate)
        ))


@pytest.mark.unit
def test_a_service_back_to_normal_before_its_fix_landed_is_found_so() -> None:
    # A whole normal minute ending before the action: the service was back
    # before Argus acted, so the action credited with it did not bring it back -
    # which the write-up has to say rather than end the incident at the action.
    the_fix = RECOVERED_AT + timedelta(minutes=2, seconds=30)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                recorded_recovery_at=RECORDED_RECOVERY_AT,
                actions=[an_action("dont care", verdict=Verdict.CONFIRMED, taken_at=the_fix)])
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_that_recovered()))
        ) \
        .then(all_of(
            _it_was_back_to_normal_at(RECOVERED_AT),
            _back_before_the_action(expected=True)
        ))


@pytest.mark.unit
def test_how_long_argus_held_the_incident_is_measured_apart_from_the_fault() -> None:
    # Two clocks, and the whole defect was one field trying to be both. This
    # one starts at the alert rather than at the onset - the minutes before
    # anybody was told belong to the fault, not to the responder - and it is
    # the only figure on the page measuring Argus rather than the incident,
    # which is why it is kept and why it never stands in for the duration.
    twenty_of_the_thirty_minutes = 20 / 60

    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_that_recovered()))
        ) \
        .then(all_of(
            _the_time_to_close_was(twenty_of_the_thirty_minutes),
            _ran_for(10 / 60)
        ))


@pytest.mark.unit
def test_the_metrics_window_spans_the_whole_incident() -> None:
    # The Investigator stops reading the moment it has a cause, so what it
    # stored ends somewhere in the middle: the recovery between the mitigation
    # landing and the incident ending was never fetched, and that recovery is
    # most of what the duration covers. Reusing that window here would describe
    # an incident that never got better.
    windows_asked_for: Kept[Window] = Kept()

    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(
                evidence,
                some_sources(
                    metrics=metrics_recording_the_window_into(windows_asked_for)))
        ) \
        .then(
            _asked_metrics_for_a_window_spanning(STARTED_AT, ENDED_AT, windows_asked_for)
        )


@pytest.mark.unit
def test_the_calm_is_read_back_as_far_as_the_rate_s_own_variation_needs() -> None:
    # Twenty stretches as long as the incident can come to - bounded by its
    # close, since how long it was broken is only known once the read is in.
    windows_asked_for: Kept[Window] = Kept()

    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(
                evidence,
                some_sources(
                    metrics=metrics_recording_the_window_into(windows_asked_for)))
        ) \
        .then(
            _asked_metrics_from(ONSET - calm_to_read_for(ENDED_AT - ONSET), windows_asked_for)
        )


@pytest.mark.unit
def test_an_incident_whose_alert_is_dated_ahead_of_its_close_is_measured_from_no_minute() -> None:
    # Nothing but the sender's clock dates an incident no onset was found for. One dated
    # further ahead than the calm before it is read back is read over no minute at all,
    # and is written up saying so - not lost for a window that cannot be asked for.
    windows_asked_for: Kept[Window] = Kept()
    an_alert_dated_ahead = ENDED_AT + timedelta(minutes=90)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None, alerted_at=an_alert_dated_ahead)
        ) \
        .when(
            lambda: measure(
                evidence,
                some_sources(
                    metrics=metrics_recording_the_window_into(windows_asked_for)))
        ) \
        .then(all_of(
            _asked_metrics_over(Window(start=ENDED_AT, end=ENDED_AT), windows_asked_for),
            _the_error_rates_went_unmeasured_because(Unmeasured.NOTHING_READ)
        ))


@pytest.mark.unit
def test_the_metrics_are_read_for_the_rule_that_paged() -> None:
    # The document reports the rule series' own figures, and only a window read
    # for the rule carries that series. Read for no rule, the postmortem of an
    # incident only that series departed in would describe five series that
    # never moved.
    some_rule = "kuki-rule"
    rules_asked_for: Kept[str | None] = Kept()

    Scenario() \
        .given(
            evidence := an_evidence_bundle(rule=some_rule)
        ) \
        .when(
            lambda: measure(
                evidence,
                some_sources(metrics=metrics_recording_the_rule_into(rules_asked_for)))
        ) \
        .then(
            _asked_metrics_for_the_rule(some_rule, rules_asked_for)
        )


@pytest.mark.unit
def test_the_metrics_and_the_rule_are_read_for_the_service_the_incident_is_on() -> None:
    # Another service's minutes would give this incident's page another outage's
    # duration, rise and recovery, and nothing on it would say so.
    some_service = "shuki-service"
    metrics: Mock = create_autospec(Metrics, instance=True, return_value=[])
    alert_rule: Mock = create_autospec(AlertRule, instance=True, return_value=None)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(rule="dont-care-rule", service=some_service)
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics, alert_rule=alert_rule))
        ) \
        .then(
            lambda dont_care: _each_was_asked_once_about(some_service, metrics, alert_rule)
        )


@pytest.mark.unit
def test_how_long_the_paging_rule_waits_is_read_for_the_rule_that_paged() -> None:
    # The rule as it is defined when the document is written, minutes after it
    # paged - the same rule the metrics are read for.
    some_rule = "kuki-rule"
    rules_asked_about: Kept[str] = Kept()

    Scenario() \
        .given(
            evidence := an_evidence_bundle(rule=some_rule)
        ) \
        .when(
            lambda: measure(evidence, some_sources(
                alert_rule=an_alert_rule(300, asked=rules_asked_about)))
        ) \
        .then(
            all_of(
                _the_rule_waits(timedelta(minutes=5)),
                _asked_how_long_these_rules_wait([some_rule], rules_asked_about)
            )
        )


@pytest.mark.unit
def test_a_rule_whose_wait_could_not_be_read_is_measured_as_unread() -> None:
    # Unread is not "fires at once": a write-up told the rule waits for nothing
    # would call the rule's own wait slow detection.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(rule="dont-care-rule")
        ) \
        .when(
            lambda: measure(evidence, some_sources(alert_rule=an_alert_rule(None)))
        ) \
        .then(
            _the_rule_wait_was_unread()
        )


@pytest.mark.unit
def test_an_incident_no_rule_paged_for_asks_no_rule_how_long_it_waits() -> None:
    rules_asked_about: Kept[str] = Kept()

    Scenario() \
        .given(
            evidence := an_evidence_bundle(rule=None)
        ) \
        .when(
            lambda: measure(evidence, some_sources(
                alert_rule=an_alert_rule(300, asked=rules_asked_about)))
        ) \
        .then(
            all_of(
                _the_rule_waits(None),
                _asked_how_long_these_rules_wait([], rules_asked_about)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("rule", "looks_back"), [
    ("dont-care-rule", timedelta(minutes=5)),
    (None, None)
], ids=["a-rule-paged", "no-rule-paged"])
def test_how_far_back_the_paging_rule_s_condition_looks_is_read_off_the_rule_that_paged(
        rule: str | None, looks_back: timedelta | None) -> None:
    # Part of the time from the onset to the alert can be the condition's own
    # window filling - "no sample for 5m" holds only once five minutes have
    # passed with none - and a write-up not told how long that is either leaves
    # the gap unweighed or calls it slow detection.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(rule=rule)
        ) \
        .when(
            lambda: measure(evidence, some_sources(
                alert_rule=an_alert_rule(0, looks_back_seconds=300)))
        ) \
        .then(
            _the_rule_looks_back(looks_back)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("rule", "evaluated_every"), [
    ("dont-care-rule", timedelta(seconds=30)),
    (None, None)
], ids=["a-rule-paged", "no-rule-paged"])
def test_how_often_the_paging_rule_is_evaluated_is_read_off_the_rule_that_paged(
        rule: str | None, evaluated_every: timedelta | None) -> None:
    # A condition that comes to hold between two evaluations is seen at the
    # second, so up to one interval of the time from the onset to the alert is
    # the rule not having looked yet - which the detection lesson counts.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(rule=rule)
        ) \
        .when(
            lambda: measure(evidence, some_sources(
                alert_rule=an_alert_rule(0, evaluated_every_seconds=30)))
        ) \
        .then(
            _the_rule_is_evaluated_every(evaluated_every)
        )


@pytest.mark.unit
def test_the_query_of_the_rules_series_is_read_off_the_rule_that_paged() -> None:
    # What the series is. The alert's words say when the rule pages, and only
    # the rule's query says what it pages on.
    some_query = SeriesQuery("avg(some_confident_ratio)")

    Scenario() \
        .given(
            evidence := an_evidence_bundle(rule="dont-care-rule")
        ) \
        .when(
            lambda: measure(evidence, some_sources(
                alert_rule=an_alert_rule(300, series_query=some_query))).rule_watches.query
        ) \
        .then(
            the_answer_was(some_query)
        )


@pytest.mark.unit
def test_the_unit_of_the_rules_series_is_read_off_the_rule_that_paged() -> None:
    # Only the rule's panel or its metric's name says what unit its levels are
    # in, and both are read where the rule is.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(rule="dont-care-rule")
        ) \
        .when(
            lambda: measure(evidence, some_sources(
                alert_rule=an_alert_rule(300, series_unit=Unit.MILLISECONDS))).rule_watches.unit
        ) \
        .then(
            the_answer_was(Unit.MILLISECONDS)
        )


@pytest.mark.unit
def test_whether_the_rules_series_is_the_error_rate_is_read_off_the_rule_that_paged() -> None:
    # Only the rule's query says so, and the query is read where the rule is.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(rule="dont-care-rule")
        ) \
        .when(
            lambda: measure(evidence, some_sources(
                alert_rule=an_alert_rule(300, series_measures=Measure.ERROR_RATE))
            ).rule_watches.is_the_error_rate
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_whether_the_rules_series_is_a_latency_is_read_off_the_rule_that_paged() -> None:
    # Only the rule's query says so, and the query is read where the rule is.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(rule="dont-care-rule")
        ) \
        .when(
            lambda: measure(evidence, some_sources(
                alert_rule=an_alert_rule(300, series_measures=Measure.LATENCY))
            ).rule_watches.is_a_latency
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_latency_is_measured_over_the_stretch_the_service_was_broken() -> None:
    # Over the same stretch as the error rate, bounded by the same onset and the
    # same recovery. The minute it recovered in is back to the calm, so a
    # stretch that ran past it would average lower than the broken minute.
    some_calm_p95 = 215
    some_slow_p95 = 900
    dont_care_error_rate = 0.01

    def metrics_between(dont_care_service: str,
                        dont_care_window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        return [a_bucket(at=ONSET - timedelta(minutes=2), error_rate=dont_care_error_rate,
                         p95_ms=some_calm_p95),
                a_bucket(at=ONSET + timedelta(minutes=1), error_rate=dont_care_error_rate,
                         p95_ms=some_slow_p95),
                a_bucket(at=ENDED_AT, error_rate=dont_care_error_rate,
                         p95_ms=some_calm_p95)]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(recorded_recovery_at=ENDED_AT)
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_between))
        ) \
        .then(
            _the_latency_was(LatencyLevels(quantile="p95", baseline=some_calm_p95,
                                           while_broken=some_slow_p95,
                                           at_its_worst=some_slow_p95, departed=True))
        )


@pytest.mark.unit
def test_the_load_is_measured_over_the_stretch_the_service_was_broken() -> None:
    # Over the same stretch as the error rate, bounded by the same onset and the
    # same recovery: the minute it recovered in carries the load the scale-out
    # met, and a stretch that ran past it would average it in.
    some_calm_volume = 1200
    some_broken_volume = 5400
    dont_care_error_rate = 0.01

    def metrics_between(dont_care_service: str,
                        dont_care_window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        return [a_bucket(at=ONSET - timedelta(minutes=2), error_rate=dont_care_error_rate,
                         request_volume=some_calm_volume, cpu_used_cores=0.75),
                a_bucket(at=ONSET + timedelta(minutes=1), error_rate=dont_care_error_rate,
                         request_volume=some_broken_volume, cpu_used_cores=3.0),
                a_bucket(at=ENDED_AT, error_rate=dont_care_error_rate,
                         request_volume=some_broken_volume, cpu_used_cores=3.4)]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(recorded_recovery_at=ENDED_AT)
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_between)).demand
        ) \
        .then(
            the_answer_was(DemandLevels(
                requests=LoadLevels(before=some_calm_volume, while_broken=some_broken_volume,
                                    at_its_highest=some_broken_volume),
                cpu_share=LoadLevels(before=0.25, while_broken=1.0, at_its_highest=1.0)))
        )


@pytest.mark.unit
def test_whether_the_rule_held_before_the_onset_is_read_off_the_minutes_its_wait_reaches() -> None:
    # The alert 4m 34s after the onset, from a rule that waits five, and the
    # minute before the onset short of the rule's line: the record a page said
    # the condition held before the onset of.
    dont_care_error_rate = 0.01

    def metrics_between(dont_care_service: str,
                        dont_care_window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        return [a_bucket(at=ONSET - timedelta(minutes=1), error_rate=dont_care_error_rate,
                         rule_reading=RuleReading(value=0.89, worse_when="below",
                                                  line=RuleLine(at=0.8, fires_on_it=False)))]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(alerted_at=ONSET + timedelta(minutes=4, seconds=34),
                                           rule="dont-care-rule")
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_between,
                                                   alert_rule=an_alert_rule(300))
                            ).rule_held_before_the_onset
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("onset_at", "past_its_line_at", "read"), [
    (ONSET, ONSET + timedelta(minutes=2), True),
    (None, None, False)
], ids=["an-onset", "no-onset"])
def test_where_the_rules_series_passed_its_line_is_read_off_the_minutes_from_the_onset_to_the_alert(
        onset_at: datetime | None, past_its_line_at: datetime | None, *, read: bool) -> None:
    # Calm at the onset and past the line two minutes on: the alert is weighed
    # from there. Without an onset there is no stretch to read it in.
    dont_care_error_rate = 0.01

    def metrics_between(dont_care_service: str,
                        dont_care_window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        return [a_bucket(at=ONSET + timedelta(minutes=minutes), error_rate=dont_care_error_rate,
                         rule_reading=RuleReading(value=value, worse_when="below",
                                                  line=RuleLine(at=0.8, fires_on_it=False)))
                for minutes, value in ((0, 0.9), (1, 0.85), (2, 0.71))]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=onset_at,
                                           alerted_at=ONSET + timedelta(minutes=6),
                                           rule="dont-care-rule")
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_between,
                                                   alert_rule=an_alert_rule(0)))
        ) \
        .then(
            _the_rules_series_passed_its_line(past_its_line_at, read=read)
        )


@pytest.mark.unit
def test_the_rules_series_is_measured_over_the_stretch_the_service_was_broken() -> None:
    # Over the same stretch as the error rate, bounded by the same onset and the
    # same recovery: a series measured to a different end would be a second
    # incident on the same page. The reading at the recovery minute is the worst
    # of all, so a stretch that ran past it would say so.
    some_calm_share = 0.95
    a_bad_minute = 0.42
    the_worst_minute = 0.38
    an_even_worse_minute_once_recovered = 0.10

    Scenario() \
        .given(
            evidence := an_evidence_bundle(recorded_recovery_at=ENDED_AT)
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_whose_rule_series_went(
                baseline=some_calm_share,
                while_broken=a_bad_minute,
                at_its_worst=the_worst_minute,
                worse_when="below",
                once_recovered=an_even_worse_minute_once_recovered
            )))
        ) \
        .then(
            _the_rules_series_was(RuleSeriesLevels(
                baseline=some_calm_share,
                while_broken=(a_bad_minute + the_worst_minute) / 2,
                at_its_worst=the_worst_minute,
                worse_when="below"
            ))
        )


@pytest.mark.unit
def test_the_rules_series_stops_before_the_normal_minute_the_fix_landed_in() -> None:
    # As the error rate does: the incident ends at the fix, seconds into the
    # first normal minute, and that minute is no part of the broken stretch.
    # Its reading is the worst of all, so a stretch that ran on to the fix
    # would say so.
    some_calm_share = 0.95
    a_bad_minute = 0.42
    the_worst_minute = 0.38
    an_even_worse_minute_once_recovered = 0.10
    the_fix = ENDED_AT + timedelta(seconds=20)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                recorded_recovery_at=ENDED_AT,
                actions=[an_action("dont care", verdict=Verdict.CONFIRMED, taken_at=the_fix)])
        ) \
        .when(
            lambda: measure(evidence, some_sources(metrics=metrics_whose_rule_series_went(
                baseline=some_calm_share,
                while_broken=a_bad_minute,
                at_its_worst=the_worst_minute,
                worse_when="below",
                once_recovered=an_even_worse_minute_once_recovered
            )))
        ) \
        .then(all_of(
            _it_was_back_to_normal_at(the_fix),
            _the_rules_series_was(RuleSeriesLevels(
                baseline=some_calm_share,
                while_broken=(a_bad_minute + the_worst_minute) / 2,
                at_its_worst=the_worst_minute,
                worse_when="below"
            ))
        ))


@pytest.mark.unit
def test_the_response_is_measured_from_the_engagement_source() -> None:
    # The minutes, and nothing priced: only the executive synopsis prices the
    # response, and these sources' bands fail any read of them.
    a_responder = EngagedResponder(minutes=SOME_ENGAGED_MINUTES, job_title=SOME_TITLE)

    Scenario() \
        .given(
            a_responder
        ) \
        .when(
            lambda: measure(
                an_evidence_bundle(),
                some_sources(engagement=an_engagement_source_reporting_each([a_responder])))
        ) \
        .then(
            _the_response_took(SOME_ENGAGED_MINUTES)
        )


@pytest.mark.unit
def test_an_engagement_source_that_cannot_be_read_measures_no_response_at_all() -> None:
    # A response nobody could measure, rather than one of zero minutes, which
    # would say the incident took nobody's night.
    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: measure(
                evidence,
                some_sources(engagement=an_engagement_source_that_cannot_answer()))
        ) \
        .then(
            _measured_no_response()
        )


def _ran_for(expected: float) -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        if not isclose(measured.duration_in_hours, expected):
            raise AssertionError(
                f"Expected an incident of [{expected}] hours, got "
                f"[{measured.duration_in_hours}].")

        return True

    return assertion


def _converted(*expected: str) -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        if measured.currencies_converted != list(expected):
            raise AssertionError(
                f"Expected the currencies converted into the loss to be {list(expected)}, "
                f"got {measured.currencies_converted}.")

        return True

    return assertion


def _nothing_was_costed() -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        if measured.loss is not None:
            raise AssertionError(
                f"Expected no loss where a term of it could not be read, got "
                f"[{measured.loss}].")

        return True

    return assertion


def _something_was_costed() -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        if measured.loss is None:
            raise AssertionError(
                "Expected a loss: both windows were readable, and no figure rests "
                "on the metrics.")

        return True

    return assertion


def _an_alarm_closed_seconds_after_it_fired(alerted_at: datetime,
                                            *, disproven: bool) -> IncidentEvidence:
    """An alarm with no onset, opened and closed seconds after it fired - closed
    as disproven where `disproven` says so, and on another ending otherwise."""
    return an_evidence_bundle(onset_at=None,
                              alerted_at=alerted_at,
                              started_at=alerted_at + timedelta(seconds=2),
                              ended_at=alerted_at + timedelta(seconds=5),
                              rule="dont-care-rule",
                              disproven=disproven)


def _each_was_asked_once_about(service: str, metrics: Mock, alert_rule: Mock) -> bool:
    asked = ([read.args[0] for read in metrics.call_args_list],
             [read.kwargs["service"] for read in alert_rule.call_args_list])

    if asked != ([service], [service]):
        raise AssertionError(f"Expected the metrics and the rule each read once for [{service}], "
                             f"got {asked[0]} and {asked[1]}.")

    return True


def _a_rule_waiting_and_looking_back() -> AlertRule:
    """The rule that paged, waiting `SOME_WAIT` and looking back `SOME_LOOK_BACK`."""
    return an_alert_rule(int(SOME_WAIT.total_seconds()),
                         looks_back_seconds=int(SOME_LOOK_BACK.total_seconds()))


def _the_rules_series_reading(readings: Mapping[datetime, float]) -> Metrics:
    """A window whose minutes carry the paging rule's series, each reading as
    given, against a line the rule pages above at `SOME_LINE`."""
    dont_care_error_rate = 0.01

    def metrics_between(dont_care_service: str,
                        dont_care_window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        return [a_bucket(at=at, error_rate=dont_care_error_rate,
                         rule_reading=RuleReading(value=value, worse_when="above",
                                                  line=RuleLine(at=SOME_LINE,
                                                                fires_on_it=False)))
                for at, value in readings.items()]

    return metrics_between


def _the_rise_was(expected: float) -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        rates = measured.error_rates

        if rates is None or not isclose(rates.rise, expected):
            raise AssertionError(
                f"Expected a rise of [{expected}], got "
                f"[{rates.rise if rates else None}].")

        return True

    return assertion


def _the_rise_is_unknown() -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        if measured.error_rates is not None:
            raise AssertionError(
                f"Expected no rise where the metrics could not be read, got "
                f"[{measured.error_rates}].")

        return True

    return assertion


def _it_was_back_to_normal_at(expected: datetime) -> Assertion[Measurements]:
    """That the incident was measured as ending at this instant.

    Read off the metrics or a person's report, so it is a fact about the
    service. A test asserting it against the moment the walk closed the
    incident would be asserting a fact about Argus, which is the substitution
    all of this exists to undo.
    """
    def assertion(measured: Measurements) -> bool:
        if measured.back_to_normal_at != expected:
            raise AssertionError(
                f"Expected recovery at [{expected}], got "
                f"[{measured.back_to_normal_at}].")

        return True

    return assertion


def _it_was_reported_by(expected: str | None) -> Assertion[Measurements]:
    """Whose report the end was - `None` where nobody's was."""
    def assertion(measured: Measurements) -> bool:
        if measured.reported_by != expected:
            raise AssertionError(
                f"Expected the end reported by [{expected}], got [{measured.reported_by}].")

        return True

    return assertion


def _back_before_the_action(*, expected: bool) -> Assertion[Measurements]:
    """Whether the service was found back to normal before the action credited
    with bringing it back - a finding about attribution, not about the end."""
    def assertion(measured: Measurements) -> bool:
        if measured.back_before_the_action != expected:
            raise AssertionError(
                f"Expected back before the action to be [{expected}], got "
                f"[{measured.back_before_the_action}].")

        return True

    return assertion


def _it_never_recovered() -> Assertion[Measurements]:
    """That the metrics ran out with the service still broken.

    Which makes every figure measured over the window a lower bound. Asserted
    on its own rather than folded into the duration, because a bound and a
    measurement can carry the same number and mean different things.
    """
    def assertion(measured: Measurements) -> bool:
        if measured.back_to_normal_at is not None:
            raise AssertionError(
                f"Expected the window to end still broken, and recovery was "
                f"measured at [{measured.back_to_normal_at}].")

        return True

    return assertion


def _the_metrics_stopped_at(expected: datetime) -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        if measured.metrics_stopped_at != expected:
            raise AssertionError(
                f"Expected the metrics to have stopped at [{expected}], got "
                f"[{measured.metrics_stopped_at}].")

        return True

    return assertion


def _the_metrics_never_stopped() -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        if measured.metrics_stopped_at is not None:
            raise AssertionError(
                f"Expected the metrics to cover the incident, and they stopped at "
                f"[{measured.metrics_stopped_at}].")

        return True

    return assertion


def _the_metrics_resumed_at(expected: datetime) -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        if measured.metrics_resumed_at != expected:
            raise AssertionError(
                f"Expected the metrics to have resumed at [{expected}], got "
                f"[{measured.metrics_resumed_at}].")

        return True

    return assertion


def _the_metrics_never_resumed() -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        if measured.metrics_resumed_at is not None:
            raise AssertionError(
                f"Expected no resumption of metrics that never stopped or never came "
                f"back, got [{measured.metrics_resumed_at}].")

        return True

    return assertion


def _the_error_rates_went_unmeasured_because(expected: Unmeasured) -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        if measured.error_rates_unmeasured is not expected:
            raise AssertionError(
                f"Expected the error rates unmeasured because [{expected}], got "
                f"[{measured.error_rates_unmeasured}].")

        return True

    return assertion


def _the_time_to_close_was(expected: float) -> Assertion[Measurements]:
    """That the response clock reads this, whatever the fault's clock reads.

    The one figure measuring Argus rather than the incident, and the reason
    it is kept: the responder is what is under evaluation here. It is asserted
    separately from the duration for the same reason it is reported
    separately - one field answering both questions is where this began.
    """
    def assertion(measured: Measurements) -> bool:
        if not isclose(measured.time_to_close_in_hours, expected):
            raise AssertionError(
                f"Expected a time to close of [{expected}] hours, got "
                f"[{measured.time_to_close_in_hours}].")

        return True

    return assertion


def _the_response_took(expected: int) -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        if not isinstance(measured.engaged, EngagementAnswer):
            raise AssertionError(
                f"Expected a response of [{expected}] minutes, and none was measured.")

        if measured.engaged.minutes != expected:
            raise AssertionError(
                f"Expected a response of [{expected}] minutes, got "
                f"[{measured.engaged.minutes}].")

        return True

    return assertion


def _measured_no_response() -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        if measured.engaged is not None:
            raise AssertionError(
                f"Expected no response where nobody could say, got "
                f"[{measured.engaged}].")

        return True

    return assertion


def _the_latency_was(expected: LatencyLevels) -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        got = next((levels for levels in measured.latency
                    if levels.quantile == expected.quantile), None)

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


def _the_rules_series_was(expected: RuleSeriesLevels) -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        got = measured.rule_series

        if (
            got is None
            or not isclose(got.baseline, expected.baseline)
            or not isclose(got.while_broken, expected.while_broken)
            or not isclose(got.at_its_worst, expected.at_its_worst)
            or got.worse_when != expected.worse_when
        ):
            raise AssertionError(f"Expected the rule's series at {expected}, got [{got}].")

        return True

    return assertion


def _the_rule_waits(expected: timedelta | None) -> Assertion[Measurements]:
    """How long the paging rule waits, as read - and read, not unread."""
    def assertion(measured: Measurements) -> bool:
        waits = measured.rule.waits if measured.rule is not None else None

        if waits != expected or measured.rule_unread:
            raise AssertionError(
                f"Expected the rule to wait [{expected}], read, got "
                f"[{waits}], unread [{measured.rule_unread}].")

        return True

    return assertion


def _the_rule_looks_back(expected: timedelta | None) -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        looks_back = measured.rule.looks_back if measured.rule is not None else None

        if looks_back != expected:
            raise AssertionError(
                f"Expected the rule's condition to look back over [{expected}], got "
                f"[{looks_back}].")

        return True

    return assertion


def _the_rules_series_passed_its_line(at: datetime | None, *,
                                      read: bool) -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        if measured.rule_past_its_line_at != at or measured.rule_line_read != read:
            raise AssertionError(
                f"Expected the rule's series past its line at [{at}], its line read "
                f"[{read}], got [{measured.rule_past_its_line_at}], read "
                f"[{measured.rule_line_read}].")

        return True

    return assertion


def _the_rule_is_evaluated_every(expected: timedelta | None) -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        evaluated_every = measured.rule.evaluated_every if measured.rule is not None else None

        if evaluated_every != expected:
            raise AssertionError(
                f"Expected the rule to be evaluated every [{expected}], got "
                f"[{evaluated_every}].")

        return True

    return assertion


def _the_rule_wait_was_unread() -> Assertion[Measurements]:
    def assertion(measured: Measurements) -> bool:
        if measured.rule is not None or not measured.rule_unread:
            raise AssertionError(
                f"Expected how long the rule waits to be unread, got "
                f"[{measured.rule}], unread [{measured.rule_unread}].")

        return True

    return assertion


def _asked_how_long_these_rules_wait(rules: list[str],
                                     asked: Kept[str]) -> Assertion[Measurements]:
    def assertion(dont_care_measured: Measurements) -> bool:
        if asked.taken != rules:
            raise AssertionError(
                f"Expected the rules {rules} to be asked how long they wait, got "
                f"{asked.taken}.")

        return True

    return assertion


def _asked_metrics_for_the_rule(rule: str,
                                rules: Kept[str | None]) -> Assertion[Measurements]:
    def assertion(dont_care_measured: Measurements) -> bool:
        asked = rules.only()

        if asked != rule:
            raise AssertionError(
                f"Expected the metrics to be read for the rule [{rule}], "
                f"got [{asked}].")

        return True

    return assertion


def _asked_metrics_for_a_window_spanning(
        started_at: datetime,
        ended_at: datetime,
        windows: Kept[Window]) -> Assertion[Measurements]:
    def assertion(dont_care_measured: Measurements) -> bool:
        window = windows.only()

        if window.start > started_at:
            raise AssertionError(
                f"Expected a window starting at or before the incident "
                f"[{started_at}], got [{window.start}].")

        if window.end < ended_at:
            raise AssertionError(
                f"Expected a window reaching the end of the incident "
                f"[{ended_at}], got [{window.end}].")

        return True

    return assertion


def _asked_metrics_over(expected: Window, windows: Kept[Window]) -> Assertion[Measurements]:
    def assertion(dont_care_measured: Measurements) -> bool:
        asked = windows.only()

        if asked != expected:
            raise AssertionError(
                f"Expected the metrics read over [{expected}], got [{asked}].")

        return True

    return assertion


def _asked_metrics_from(window_start: datetime,
                        windows: Kept[Window]) -> Assertion[Measurements]:
    def assertion(dont_care_measured: Measurements) -> bool:
        asked_from = windows.only().start

        if asked_from != window_start:
            raise AssertionError(
                f"Expected the metrics read from [{window_start}], got [{asked_from}].")

        return True

    return assertion


def _revenue_recording_the_windows_into(
        windows: Kept[tuple[datetime, datetime]]) -> Revenue:
    """A revenue source noting each window it was asked for, and answering
    that nothing was taken - what is asked of it is the question."""
    def revenue_between(dont_care_service: str,
                        window_start: datetime,
                        window_end: datetime) -> Mapping[str, Decimal] | None:
        windows.take((window_start, window_end))

        return {}

    return revenue_between


def _asked_for_the_takings_over(
        expected: list[tuple[datetime, datetime]],
        windows: Kept[tuple[datetime, datetime]]) -> Assertion[Measurements]:
    def assertion(dont_care_measured: Measurements) -> bool:
        if sorted(windows.taken) != sorted(expected):
            raise AssertionError(
                f"Expected the takings read over {sorted(expected)}, got "
                f"{sorted(windows.taken)}.")

        return True

    return assertion
