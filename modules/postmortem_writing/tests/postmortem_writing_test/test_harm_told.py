"""What the incident cost, as the model is told it: the failed requests, the
series the alert rule watches, how long requests took, and what the shop lost.

What nobody could measure is said to be that, with why, and never as nothing.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from argus_testkit import Scenario, all_of
from core import to_iso
from evidence_contract import SeriesQuery, Unit
from investigation_contract import ChannelReading
from postmortem_writing.answer import LOGS_SHOW_SERVING_AS_BEFORE_FIELD
from postmortem_writing.estimate import ErrorRates, LatencyLevels, RuleSeriesLevels, Unmeasured
from postmortem_writing.figures import CUSTOMER_LOSS_FIGURE
from postmortem_writing.harm_told import the_harm_told
from postmortem_writing.measuring import PagingRule, WatchedSeries

from postmortem_writing_test.framework.builders import (
    ONSET,
    RECOVERED_AT,
    a_measured_incident,
    an_evidence_bundle,
)
from postmortem_writing_test.framework.telling import (
    HOW_MUCH_LONGER_REQUESTS_TOOK,
    REQUESTS_TOOK_LONGER,
    THE_SERIES_AS_THE_HARM,
    WHAT_AN_UNREAD_METRIC_IS_CALLED,
    does_not_say,
    says,
    says_on_one_line,
)

# What a rise at or below nothing is told as, and one within the rate's own
# variation.
THE_RISE_WHEN_THERE_WAS_NONE = "Rise above baseline: none"

THE_RISE_WITHIN_ITS_VARIATION = "none beyond its normal variation"

A_PEAK_WITHIN_ITS_VARIATION = "no higher than"

A_VARIATION_NOBODY_COULD_MEASURE = "can't be told apart from its normal variation"

# What the model is asked of a series that got worse: what that meant for the
# people using the service.
WHAT_IT_MEANT_FOR_USERS = "meant for the people using the service"

# Error rates in each relation to their baseline that the prompt tells apart.
ERRORS_THAT_STAYED_FLAT = ErrorRates(baseline=0.02, while_broken=0.02, at_its_worst=0.03,
                                     usual_ceiling=0.03, usual_worst=0.05)

ERRORS_THAT_FELL = ErrorRates(baseline=0.02, while_broken=0.017, at_its_worst=0.03,
                              usual_ceiling=0.03, usual_worst=0.05)

ERRORS_THAT_ROSE = ErrorRates(baseline=0.02, while_broken=0.30, at_its_worst=0.34,
                              usual_ceiling=0.03, usual_worst=0.05)

# A series that moved, for the cases about how it is told rather than what it did.
SOME_RULE_SERIES = RuleSeriesLevels(baseline=0.95, while_broken=0.4,
                                    at_its_worst=0.38, worse_when="below")

# How long the slowest request in twenty took, far past anything the calm
# reached: the latency of a service a rule watching its memory paged about.
A_LATENCY_THAT_DEPARTED = LatencyLevels(quantile="p95", baseline=215, while_broken=576,
                                        at_its_worst=1449, departed=True)

# And one that went no slower than the calm went on its own.
A_LATENCY_THAT_HELD = LatencyLevels(quantile="p50", baseline=45, while_broken=46,
                                    at_its_worst=46, departed=False)


@pytest.mark.unit
def test_the_model_is_told_how_far_the_errors_rose() -> None:
    # Stated as a share of traffic, which is what the measurement is. A model
    # given a bare number writes prose about a bare number.
    some_baseline = 0.02
    some_rate_while_broken = 0.30

    Scenario() \
        .given(
            an_incident_whose_errors_rose := a_measured_incident(
                error_rates=ErrorRates(baseline=some_baseline,
                                       while_broken=some_rate_while_broken,
                                       at_its_worst=0.34,
                                       usual_ceiling=0.03, usual_worst=0.05))
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_whose_errors_rose)
        ) \
        .then(
            says(f"{some_rate_while_broken - some_baseline:.1%}")
        )


@pytest.mark.unit
def test_the_error_rate_is_said_to_be_over_all_the_service_s_requests() -> None:
    # Labelled only "Error rate", beside logs warning of the account page's own
    # rate, 6 of 13 write-ups called this figure the account page's. It is every
    # request the service answered.
    Scenario() \
        .given(
            an_incident_whose_errors_rose := a_measured_incident(error_rates=ERRORS_THAT_ROSE)
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_whose_errors_rose)
        ) \
        .then(all_of(
            says("The service's error rate over all its requests, before it began: "),
            says("The same rate while it was broken: ")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("error_rates", [ERRORS_THAT_STAYED_FLAT, ERRORS_THAT_FELL],
                         ids=["flat", "fell"])
def test_a_rise_at_or_below_nothing_is_told_as_none(error_rates: ErrorRates) -> None:
    # The rise is attribution - the traffic that failed and would not have
    # otherwise - and none failed that way. "-0.3% of traffic failed" says the
    # opposite of what it means, and a model handed it explains a failure
    # nobody measured. The levels beside it still say what the rate was.
    Scenario() \
        .given(
            an_incident_whose_errors_did_not_rise := a_measured_incident(
                error_rates=error_rates)
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_whose_errors_did_not_rise)
        ) \
        .then(
            says(THE_RISE_WHEN_THERE_WAS_NONE)
        )


@pytest.mark.unit
def test_a_rise_within_the_rate_s_own_variation_is_told_as_none_beyond_it() -> None:
    # A service that idles between one and two percent goes above its average
    # in half its quiet stretches, and a write-up told each one was a rise
    # blamed the incident for noise - its peak with it.
    Scenario() \
        .given(
            an_incident_whose_errors_wandered := a_measured_incident(
                error_rates=ErrorRates(baseline=0.010, while_broken=0.011, at_its_worst=0.015,
                                       usual_ceiling=0.012, usual_worst=0.02))
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_whose_errors_wandered)
        ) \
        .then(all_of(
            says(THE_RISE_WITHIN_ITS_VARIATION),
            says(A_PEAK_WITHIN_ITS_VARIATION)
        ))


_NO_MORE_THAN_CHANCE = "no more requests failed than chance alone explains"


@pytest.mark.unit
def test_a_rise_of_no_more_failures_than_chance_explains_is_told_as_none_beyond_its_variation(
) -> None:
    # Said as that rather than as stretches averaging as high on their own,
    # which none did where a failure more lifted this one past the calm's ceiling.
    Scenario() \
        .given(
            an_incident_whose_errors_moved_a_step := a_measured_incident(
                error_rates=ErrorRates(baseline=0.011, while_broken=0.016, at_its_worst=0.025,
                                       usual_ceiling=0.015, usual_worst=0.025,
                                       within_its_own_noise=True))
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_whose_errors_moved_a_step)
        ) \
        .then(all_of(
            says(f"{THE_RISE_WITHIN_ITS_VARIATION} - {_NO_MORE_THAN_CHANCE}."),
            does_not_say("averaged as high on their own")
        ))


@pytest.mark.unit
def test_a_rise_chance_explains_no_higher_than_the_calm_s_stretches_is_told_as_those() -> None:
    # The count turns only a rise that passed the calm's ceiling: one at or
    # under it already averaged as high on its own, and is told that.
    Scenario() \
        .given(
            an_incident_whose_errors_stayed_in_their_calm := a_measured_incident(
                error_rates=ErrorRates(baseline=0.010, while_broken=0.014, at_its_worst=0.020,
                                       usual_ceiling=0.015, usual_worst=0.025,
                                       within_its_own_noise=True))
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(),
                                  an_incident_whose_errors_stayed_in_their_calm)
        ) \
        .then(all_of(
            says(f"{THE_RISE_WITHIN_ITS_VARIATION} - stretches as long before it began averaged "
                 f"as high on their own."),
            does_not_say(_NO_MORE_THAN_CHANCE)
        ))


@pytest.mark.unit
def test_a_rise_against_a_calm_too_short_to_vary_in_is_told_as_unknowable() -> None:
    # With too little calm to say how high the rate goes on its own, a rise is
    # one nobody can tell from noise - which is not the same as none.
    Scenario() \
        .given(
            an_incident_with_too_little_calm := a_measured_incident(
                error_rates=ErrorRates(baseline=0.02, while_broken=0.30, at_its_worst=0.34,
                                       usual_ceiling=None, usual_worst=None))
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_with_too_little_calm)
        ) \
        .then(
            says(A_VARIATION_NOBODY_COULD_MEASURE)
        )


@pytest.mark.unit
def test_the_model_is_told_the_levels_as_well_as_the_rise() -> None:
    # Two questions, two numbers. Severity is what the levels answer and
    # attribution is what the rise answers, and a model handed one figure
    # labelled as the error rate went to the per-minute logs for the other -
    # correctly, because the page could not tell it what it was asking for.
    some_baseline = 0.02
    some_rate_while_broken = 0.31
    the_worst_minute = 0.34

    Scenario() \
        .given(
            an_incident_measured_at_every_level := a_measured_incident(
                error_rates=ErrorRates(baseline=some_baseline,
                                       while_broken=some_rate_while_broken,
                                       at_its_worst=the_worst_minute,
                                       usual_ceiling=0.03, usual_worst=0.05))
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(),
                                  an_incident_measured_at_every_level)
          ) \
          .then(all_of(
              says(f"{some_baseline:.1%}"),
              says(f"{some_rate_while_broken:.1%}"),
              says(f"{the_worst_minute:.1%}")
          ))


@pytest.mark.unit
@pytest.mark.parametrize(("why", "said"), [
    (Unmeasured.NOTHING_READ, WHAT_AN_UNREAD_METRIC_IS_CALLED),
    (Unmeasured.NO_MINUTE_IN_THE_HOUR_BEFORE_THE_ONSET, "from the hour before the onset"),
    (Unmeasured.NO_MINUTE_WHILE_BROKEN, "while the service was broken")
])
def test_an_error_rate_nobody_could_measure_is_told_with_the_reason(why: Unmeasured,
                                                                    said: str) -> None:
    # Three gaps that read alike as an absent figure and are not alike: a read
    # that came back empty, one that never reached the calm before a week-old
    # onset, and one holding nothing of the broken stretch. Each is what the
    # model has to explain, so each is what it is told.
    Scenario() \
        .given(
            an_incident_measured_without_error_rates := a_measured_incident(
                error_rates=None).model_copy(update={"error_rates_unmeasured": why})
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_measured_without_error_rates)
        ) \
        .then(
            says(said)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("why", "onset_at", "anchored_at", "escalated", "deploys", "logs"), [
    pytest.param(Unmeasured.NO_MINUTE_IN_THE_HOUR_BEFORE_THE_ONSET, None, None, True,
                 ChannelReading.NOT_ASKED, ChannelReading.NOT_ASKED,
                 id="metrics read, none before the onset"),
    pytest.param(Unmeasured.NO_MINUTE_WHILE_BROKEN, None, None, True,
                 ChannelReading.NOT_ASKED, ChannelReading.NOT_ASKED,
                 id="metrics read, none while broken"),
    pytest.param(Unmeasured.NOTHING_READ, ONSET, None, True,
                 ChannelReading.NOT_ASKED, ChannelReading.NOT_ASKED,
                 id="an onset the alert dated"),
    pytest.param(Unmeasured.NOTHING_READ, None, ONSET, True,
                 ChannelReading.NOT_ASKED, ChannelReading.NOT_ASKED,
                 id="anchored on the alarm's minute"),
    pytest.param(Unmeasured.NOTHING_READ, None, None, True,
                 ChannelReading.READ, ChannelReading.NOT_ASKED,
                 id="deploys read"),
    pytest.param(Unmeasured.NOTHING_READ, None, None, True,
                 ChannelReading.NOT_ASKED, ChannelReading.READ,
                 id="logs read"),
    pytest.param(Unmeasured.NOTHING_READ, None, None, False,
                 ChannelReading.NOT_ASKED, ChannelReading.NOT_ASKED,
                 id="ended other than escalated")
])
def test_an_incident_that_line_is_false_of_is_never_told_there_was_nothing_to_look_back_from(
        why: Unmeasured, onset_at: datetime | None, anchored_at: datetime | None,
        *, escalated: bool, deploys: ChannelReading, logs: ChannelReading) -> None:
    # The line says four things - no minute of metrics, nothing else to date or
    # anchor the walk, no deploys or logs read, and an escalation - and of an
    # incident where any one is untrue, it is false. A walk anchored on the
    # alarm's minute that ran out before reading anything had a minute to read
    # from.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(escalated=escalated).model_copy(
                update={"deploys_reading": deploys, "logs_reading": logs,
                        "anchored_at": anchored_at}),
            measured := a_measured_incident(error_rates=None, onset_at=onset_at).model_copy(
                update={"error_rates_unmeasured": why})
        ) \
        .when(
            lambda: the_harm_told(evidence, measured)
        ) \
        .then(
            does_not_say("nothing to look back from")
        )


@pytest.mark.unit
def test_an_incident_nobody_could_see_is_not_said_to_have_been_broken() -> None:
    # The line before this one says the metrics did not cover the stretch, not one
    # the service is known to have spent in trouble. A reason naming its minutes
    # as the ones "while the service was broken" contradicts that, and hands the
    # model an outage the evidence does not show.
    Scenario() \
        .given(
            an_incident_nobody_could_see := a_measured_incident(
                error_rates=None, back_to_normal_at=None, metrics_stopped_at=ONSET
            ).model_copy(update={"error_rates_unmeasured": Unmeasured.NO_MINUTE_WHILE_BROKEN})
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_nobody_could_see)
        ) \
        .then(all_of(
            says("none were collected after the metrics stopped"),
            does_not_say("none from while the service was broken")))


@pytest.mark.unit
def test_an_error_rate_the_metrics_missed_until_they_resumed_is_said_so() -> None:
    # "None were collected after the metrics stopped" says no minute came back
    # at all, of a read holding the minutes they resumed with.
    some_resumption = ONSET + timedelta(minutes=5)

    Scenario() \
        .given(
            measured := a_measured_incident(
                error_rates=None, back_to_normal_at=some_resumption, metrics_stopped_at=ONSET,
                metrics_resumed_at=some_resumption
            ).model_copy(update={"error_rates_unmeasured": Unmeasured.NO_MINUTE_WHILE_BROKEN})
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), measured)
        ) \
        .then(all_of(
            says("none were collected from when the metrics stopped until they resumed"),
            does_not_say("none were collected after the metrics stopped")))


@pytest.mark.unit
@pytest.mark.parametrize(("back_to_normal_at", "said"), [
    (RECOVERED_AT, "Customer loss:"),
    (None, "Customer loss: at least")
], ids=["measured", "a-lower-bound"])
def test_the_model_is_told_the_customer_loss_and_how_it_was_measured(
        back_to_normal_at: datetime | None, said: str) -> None:
    # Argus's one direct measure of who the incident affected. Never told it,
    # a write-up over a loss of nothing said the shop only "appears to have
    # kept serving". With how it is measured, so it is weighed as a shortfall
    # in takings and not as a count of shoppers - and as a floor where the
    # service was not seen back to normal, as the page says it.
    Scenario() \
        .given(
            measured := a_measured_incident(loss=Decimal("1297.31"),
                                            back_to_normal_at=back_to_normal_at)
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), measured)
        ) \
        .then(
            says_on_one_line(said, f"{{{CUSTOMER_LOSS_FIGURE}}}",
                             "fell short of the same hours whole weeks earlier")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("back_to_normal_at", "said"), [
    (RECOVERED_AT, "Customer loss: none - "),
    (None, "Customer loss: none so far - ")
], ids=["measured", "a-lower-bound"])
def test_a_customer_loss_of_nothing_is_told_as_none(
        back_to_normal_at: datetime | None, said: str) -> None:
    # In words, as the page says it: "0.00 USD" reads as a figure nobody filled
    # in. "So far" where the takings were counted with the service not seen back
    # to normal.
    Scenario() \
        .given(
            measured := a_measured_incident(loss=Decimal(0),
                                            back_to_normal_at=back_to_normal_at)
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), measured)
        ) \
        .then(
            says_on_one_line(said, "no more than those hours vary on their own")
        )


@pytest.mark.unit
def test_a_customer_loss_nobody_estimated_is_told_as_not_estimated() -> None:
    Scenario() \
        .given(
            measured := a_measured_incident(baseline_revenue=None)
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), measured)
        ) \
        .then(
            says("Customer loss: not estimated")
        )


@pytest.mark.unit
def test_the_model_is_told_what_the_rules_series_did() -> None:
    # The series that paged, at the levels the error rate is given at, and which
    # way its rule calls worse. On an incident only that series moved in, the
    # error rate says nothing happened - and a write-up from it alone describes
    # a service that was fine.
    some_calm_share = 0.95
    some_share_while_broken = 0.4
    the_worst_minute = 0.38

    Scenario() \
        .given(
            an_incident_whose_answers_got_worse := a_measured_incident(
                rule_series=RuleSeriesLevels(baseline=some_calm_share,
                                             while_broken=some_share_while_broken,
                                             at_its_worst=the_worst_minute,
                                             worse_when="below"))
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_whose_answers_got_worse)
        ) \
        .then(
            says(f"{some_calm_share:g}", f"{some_share_while_broken:g}",
                 f"{the_worst_minute:g}", "worse falling")
        )


@pytest.mark.unit
def test_the_rules_series_is_named_by_the_alert_it_paged_under() -> None:
    # "The series the paging rule evaluates" names nothing the model can write
    # about. The alert does: it is what the page was raised under, and a
    # write-up has to say what moved, not that something did.
    some_alert = "categoriser confidence low on io-shop"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(alert_title=some_alert)
        ) \
        .when(
            lambda: the_harm_told(evidence, a_measured_incident(rule_series=SOME_RULE_SERIES))
        ) \
        .then(
            says_on_one_line(some_alert, f"{SOME_RULE_SERIES.baseline:g}")
        )


@pytest.mark.unit
def test_the_rules_series_is_named_by_the_alerts_own_words_where_it_sent_any() -> None:
    # A title is the rule's name, and three latency rules share one. The words
    # the alert was sent with say which series it is - which percentile, which
    # share of purchases - and that is what a write-up has to name. Its figures
    # go by the names the alert's own line gives them, being the same figures.
    some_words = "Share of purchases categorised confidently below 80% for 5m"

    Scenario() \
        .given(
            evidence := an_evidence_bundle().model_copy(update={"alert_finding": some_words})
        ) \
        .when(
            lambda: the_harm_told(evidence, a_measured_incident(rule_series=SOME_RULE_SERIES))
        ) \
        .then(
            says_on_one_line("confidently below 80% {A1} for 5m {A2}",
                             f"{SOME_RULE_SERIES.baseline:g}")
        )


@pytest.mark.unit
def test_the_rules_series_is_named_by_its_query_as_written() -> None:
    # The alert's words are the rule's condition - its threshold and its wait -
    # and a series named by them is named by when it pages. The query is what
    # the series is, said as written: its numbers are none of the incident's,
    # and tagged as figures they would be offered as some. Said in words in the
    # document, since a reader does not read PromQL.
    some_query = SeriesQuery('max(http_request_duration_seconds{quantile="0.99"}) * 1000')

    Scenario() \
        .given(
            evidence := an_evidence_bundle().model_copy(
                update={"alert_finding": "p99 latency above threshold for 5m"})
        ) \
        .when(
            lambda: the_harm_told(evidence, a_measured_incident(rule_series=SOME_RULE_SERIES)
                                  .model_copy(update={"rule": PagingRule(
                                      waits=timedelta(0),
                                      looks_back=timedelta(0),
                                      evaluated_every=timedelta(minutes=1),
                                      watches=WatchedSeries(query=some_query))}))
          ) \
          .then(
              says_on_one_line(f"The series behind the alert, `{some_query}`",
                               'its alert said "p99 latency above threshold for 5m {A1}"',
                               f"{SOME_RULE_SERIES.baseline:g}",
                               "in words, not by its query")
        )


@pytest.mark.unit
def test_a_rules_series_whose_query_is_unknown_is_told_by_what_its_alert_said() -> None:
    # No query to name it by, and the alert's words still its condition: said
    # as the alert's, and nothing asked of a query the model was never shown.
    Scenario() \
        .given(
            evidence := an_evidence_bundle().model_copy(
                update={"alert_finding": "p99 latency above threshold for 5m"})
        ) \
        .when(
            lambda: the_harm_told(evidence, a_measured_incident(rule_series=SOME_RULE_SERIES))
        ) \
        .then(all_of(
            says_on_one_line('The series behind the alert - its alert said "p99 latency',
                             f"{SOME_RULE_SERIES.baseline:g}"),
            does_not_say("by its query")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("error_rates", [ERRORS_THAT_STAYED_FLAT, ERRORS_THAT_FELL, None],
                         ids=["flat", "fell", "not known"])
def test_where_no_rise_in_errors_was_measured_the_rules_series_is_the_harm(
        error_rates: ErrorRates | None) -> None:
    # Every request succeeded, so failed requests say nothing happened - and a
    # write-up reading them called the harm "small to none" while its series
    # tripled. Where the errors rose not at all, or nobody could say, what the
    # series did is the harm, and the model is told to report it as that.
    Scenario() \
        .given(
            an_incident_only_its_series_measured := a_measured_incident(
                error_rates=error_rates, rule_series=SOME_RULE_SERIES)
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_only_its_series_measured)
        ) \
        .then(
            says(THE_SERIES_AS_THE_HARM)
        )


@pytest.mark.unit
def test_where_the_errors_rose_they_are_left_to_say_what_the_harm_was() -> None:
    # Failed requests are the harm wherever they rose, in the one unit every
    # reader shares. Pointed at the series as well, a model weighs a share of
    # traffic against a figure in whatever unit the rule watches.
    Scenario() \
        .given(
            an_incident_whose_errors_rose := a_measured_incident(
                error_rates=ERRORS_THAT_ROSE, rule_series=SOME_RULE_SERIES)
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_whose_errors_rose)
        ) \
        .then(
            does_not_say(THE_SERIES_AS_THE_HARM)
        )


@pytest.mark.unit
def test_where_nothing_failed_and_no_series_of_the_rule_was_read_the_slower_requests_are_told(
) -> None:
    # A rule whose own series nobody could read says nothing of the people using
    # the service, so its brief holds less than one whose series was read - and
    # a write-up from it can say nobody saw anything wrong just as well.
    Scenario() \
        .given(
            an_incident_that_only_slowed := a_measured_incident(
                error_rates=ERRORS_THAT_STAYED_FLAT, rule_series=None,
                latency=[A_LATENCY_THAT_DEPARTED])
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_that_only_slowed)
        ) \
        .then(all_of(
            says_on_one_line(REQUESTS_TOOK_LONGER, "p95", "{latency_p95_at_worst}"),
            says_on_one_line(THE_SERIES_AS_THE_HARM, HOW_MUCH_LONGER_REQUESTS_TOOK)
        ))


@pytest.mark.unit
def test_a_rule_paging_on_a_latency_is_not_told_the_latency_again() -> None:
    # Its series is how long requests took, said already at its own levels -
    # and told the latency beside it, the model is told one figure twice.
    Scenario() \
        .given(
            an_incident_paged_on_a_latency := a_measured_incident(
                error_rates=ERRORS_THAT_STAYED_FLAT, rule_series=SOME_RULE_SERIES,
                rule_series_is_a_latency=True, latency=[A_LATENCY_THAT_DEPARTED])
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_paged_on_a_latency)
        ) \
        .then(
            does_not_say(REQUESTS_TOOK_LONGER)
        )


@pytest.mark.unit
def test_where_the_errors_rose_the_latency_is_not_told() -> None:
    # Failed requests are the harm wherever they rose, and the brief points the
    # model at them rather than at a second measure of it.
    Scenario() \
        .given(
            an_incident_whose_errors_rose := a_measured_incident(
                error_rates=ERRORS_THAT_ROSE, rule_series=SOME_RULE_SERIES,
                latency=[A_LATENCY_THAT_DEPARTED])
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_whose_errors_rose)
        ) \
        .then(
            does_not_say(REQUESTS_TOOK_LONGER)
        )


@pytest.mark.unit
def test_latency_that_did_not_depart_is_not_told() -> None:
    # Told a latency no slower than the calm went on its own, a model is handed
    # a slowdown nobody measured - and the brief of an incident whose requests
    # took no longer says nothing of them, as it always did.
    Scenario() \
        .given(
            an_incident_whose_requests_took_no_longer := a_measured_incident(
                error_rates=ERRORS_THAT_STAYED_FLAT, rule_series=SOME_RULE_SERIES,
                latency=[A_LATENCY_THAT_HELD])
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_whose_requests_took_no_longer)
        ) \
        .then(
            does_not_say(REQUESTS_TOOK_LONGER)
        )


@pytest.mark.unit
def test_where_the_errors_rose_another_series_is_still_asked_what_it_meant_for_users() -> None:
    # A rule watching something besides the failed requests - a latency, a
    # share filed with confidence - says something of its own about the people
    # using the service, and the failed requests rising does not say it for it.
    Scenario() \
        .given(
            an_incident_paged_on_another_series := a_measured_incident(
                error_rates=ERRORS_THAT_ROSE, rule_series=SOME_RULE_SERIES)
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_paged_on_another_series)
        ) \
        .then(
            says(WHAT_IT_MEANT_FOR_USERS)
        )


@pytest.mark.unit
def test_a_rule_paging_on_the_error_rate_is_not_asked_what_its_series_meant_for_users() -> None:
    # Its series is the failed requests, so what their rise meant for the
    # people using the service is the symptom the write-up has already said -
    # and asked it again, about 8 write-ups in 28 said the symptom twice.
    the_error_rate_as_the_rules_series = RuleSeriesLevels(
        baseline=ERRORS_THAT_ROSE.baseline, while_broken=ERRORS_THAT_ROSE.while_broken,
        at_its_worst=ERRORS_THAT_ROSE.at_its_worst, worse_when="above")

    Scenario() \
        .given(
            an_incident_paged_on_its_error_rate := a_measured_incident(
                error_rates=ERRORS_THAT_ROSE, rule_series=the_error_rate_as_the_rules_series,
                rule_series_is_the_error_rate=True)
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_paged_on_its_error_rate)
        ) \
        .then(
            does_not_say(WHAT_IT_MEANT_FOR_USERS)
        )


@pytest.mark.unit
@pytest.mark.parametrize("series", [
    RuleSeriesLevels(baseline=0.95, while_broken=0.95, at_its_worst=0.9, worse_when="below"),
    RuleSeriesLevels(baseline=0.95, while_broken=0.97, at_its_worst=0.93, worse_when="below"),
    RuleSeriesLevels(baseline=0.2, while_broken=0.2, at_its_worst=0.25, worse_when="above"),
    RuleSeriesLevels(baseline=0.2, while_broken=0.15, at_its_worst=0.22, worse_when="above")
], ids=["level falling-worse", "better falling-worse", "level rising-worse",
        "better rising-worse"])
@pytest.mark.parametrize("error_rates", [ERRORS_THAT_STAYED_FLAT, ERRORS_THAT_ROSE],
                         ids=["errors flat", "errors rose"])
def test_a_rules_series_that_did_not_get_worse_is_not_reported_as_the_harm(
        series: RuleSeriesLevels, error_rates: ErrorRates) -> None:
    # Asked what a series that held meant for the people using the service, a
    # model has to invent a meaning for it or report nothing as the harm.
    Scenario() \
        .given(
            an_incident_whose_series_held := a_measured_incident(
                error_rates=error_rates, rule_series=series)
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_whose_series_held)
        ) \
        .then(all_of(
            does_not_say(WHAT_IT_MEANT_FOR_USERS),
            does_not_say(THE_SERIES_AS_THE_HARM)
        ))


@pytest.mark.unit
def test_a_rules_series_in_no_unit_anybody_named_is_said_to_be_so() -> None:
    # Left unsaid, a model writes a bare number beside an alert in percent - or
    # supplies a unit nothing measured. Told, it says the levels as numbers.
    Scenario() \
        .given(
            an_incident_whose_series_names_no_unit := a_measured_incident(
                rule_series=SOME_RULE_SERIES, rule_series_unit=None)
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(), an_incident_whose_series_names_no_unit)
        ) \
        .then(
            says("does not say what unit its series is in")
        )


@pytest.mark.unit
def test_a_rules_series_in_a_named_unit_is_not_said_to_be_in_none() -> None:
    Scenario() \
        .given(
            an_incident_whose_series_is_in_milliseconds := a_measured_incident(
                rule_series=SOME_RULE_SERIES, rule_series_unit=Unit.MILLISECONDS)
        ) \
        .when(
            lambda: the_harm_told(an_evidence_bundle(),
                                  an_incident_whose_series_is_in_milliseconds)
          ) \
          .then(
              does_not_say("does not say what unit its series is in")
        )


@pytest.mark.unit
def test_the_error_rate_line_names_the_log_rows_whose_figures_reach_into_the_stretch() -> None:
    # Told the logs reaching into the stretch were the service's own account,
    # a write-up still said no error rate existed for it - beside a row whose
    # figures inside the stretch were the shop's own logged rate. Named, and
    # not called a rate: code knows which rows carry figures there, not what
    # those figures measure. And what they show is left to the field that
    # says it: told here to say it, beside a gap paragraph telling it to say
    # it nowhere else, the brief asked both ways.
    some_lines_inside = [
        f"{to_iso(ONSET + timedelta(minutes=minute))} WARN io-shop: account page error rate "
        f"{rate}"
        for minute, rate in ((2, "0.50"), (4, "1.00"), (6, "2.00"))
    ]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=some_lines_inside),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_harm_told(evidence, measured)
        ) \
        .then(
            says_on_one_line("Error rate: not measured by the metrics", "[G",
                             "do not say nothing was measured",
                             LOGS_SHOW_SERVING_AS_BEFORE_FIELD)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("log_lines", "pointed_to"), [
    ([f"{to_iso(ONSET + timedelta(minutes=5))} WARN io-shop: some warning"], True),
    ([f"{to_iso(ONSET - timedelta(minutes=10))} WARN io-shop: some warning"], False)
], ids=["a-line-reaches-in", "no-line-reaches-in"])
def test_an_error_rate_the_metrics_did_not_measure_over_a_gap_points_to_the_logs_in_it(
        log_lines: list[str], *, pointed_to: bool) -> None:
    # "Not measured by the metrics" alone, and a model wrote that the error rate
    # over the gap could not be measured - of a gap the shop's own logged rate
    # covered. Pointed to only where a line does reach in.
    a_metrics_gap = a_measured_incident(
        error_rates=None, back_to_normal_at=None, metrics_stopped_at=ONSET
    ).model_copy(update={"error_rates_unmeasured": Unmeasured.NO_MINUTE_WHILE_BROKEN})

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=log_lines)
        ) \
        .when(
            lambda: the_harm_told(evidence, a_metrics_gap)
        ) \
        .then(
            says_on_one_line("Error rate: not measured by the metrics",
                             "the log lines that reach into that stretch")
            if pointed_to else
            does_not_say("the log lines that reach into that stretch")
        )
