"""What an alert rule says of a service, as the read tier answers it: two ports'
answers, met.

The alerting platform says what the rule says of the service, which series it
watches and the unit its dashboard shows that series in. The metrics source says what the
series measures and the unit its metric's name carries. What is decided here is
only how the two meet: the dashboard's unit before the name's, and the series
classified only where there is one.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast
from unittest.mock import create_autospec

import pytest
from alerting_platform import AlertingPlatform, AlertRuleUnreadable, RuleEvaluation
from argus_testkit.assertions import Assertion, all_of, an_error_was_raised, the_answer_was
from argus_testkit.scenario import Scenario, attempting
from evidence_contract import (
    AlertRuleStanding,
    RuleLine,
    RuleSeries,
    SeriesQuery,
    ServiceUnderRule,
    Unit,
)
from metrics_source import Measure, SeriesClassifier, SeriesKind
from read_mcp_server.alert_rules import how_the_rule_stands

SOME_RULE = "some-rule"
SOME_SERVICE = "kukibuki-service"
SOME_EVALUATION = datetime(2026, 10, 6, 10, 20, tzinfo=UTC)
SOME_QUERY = SeriesQuery("avg(some_confident_ratio)")
SOME_SERIES = RuleSeries(query=SOME_QUERY, worse_when="below",
                         line=RuleLine(at=0.8, fires_on_it=False))


@pytest.mark.unit
@pytest.mark.parametrize(("service_is", "because"), [
    pytest.param(ServiceUnderRule.NORMAL, "", id="normal"),
    pytest.param(ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA, "", id="normal-for-want-of-data"),
    pytest.param(ServiceUnderRule.NOT_NORMAL, "", id="firing"),
    pytest.param(ServiceUnderRule.NOT_MEASURED, "nothing was found of it", id="not-measured")
])
def test_the_standing_is_what_the_platform_says_of_the_service(
    service_is: ServiceUnderRule, because: str
) -> None:
    # Every duration as the platform read it, and the series by its query.
    the_platforms = RuleEvaluation(rule=SOME_RULE, service_is=service_is,
                                   unmeasured_because=because, evaluated_at=SOME_EVALUATION,
                                   range_seconds=300, interval_seconds=60,
                                   keep_firing_for_seconds=120, pending_seconds=180,
                                   held_over_for_seconds=240, series=SOME_SERIES)

    Scenario() \
        .when(
            lambda: how_the_rule_stands(SOME_RULE,
                                        service=SOME_SERVICE,
                                        rules=a_platform_answering(the_platforms),
                                        classify=a_classifier(Measure.OTHER, unit=None))
        ) \
        .then(
            the_answer_was(AlertRuleStanding(
                rule=the_platforms.rule,
                service_is=the_platforms.service_is,
                unmeasured_because=the_platforms.unmeasured_because,
                evaluated_at=the_platforms.evaluated_at,
                range_seconds=the_platforms.range_seconds,
                interval_seconds=the_platforms.interval_seconds,
                keep_firing_for_seconds=the_platforms.keep_firing_for_seconds,
                pending_seconds=the_platforms.pending_seconds,
                held_over_for_seconds=the_platforms.held_over_for_seconds,
                series_query=SOME_SERIES.query
            ))
        )


@pytest.mark.unit
def test_the_platform_is_asked_about_the_service_the_standing_is_of() -> None:
    # One rule can watch several services, and answers for each.
    platform = create_autospec(AlertingPlatform, instance=True)
    platform.evaluation_of.return_value = an_evaluation()

    Scenario() \
        .when(
            lambda: how_the_rule_stands(SOME_RULE,
                                        service=SOME_SERVICE,
                                        rules=cast(AlertingPlatform, platform),
                                        classify=a_classifier(Measure.OTHER, unit=None))
        ) \
        .then(_the_one_evaluation_asked_for_was(platform, SOME_RULE, SOME_SERVICE))


@pytest.mark.unit
def test_the_unit_the_platform_shows_the_series_in_is_its_unit() -> None:
    # A dashboard is somebody saying what the series is in. A query rescaled to
    # milliseconds names a metric in seconds, and the name would say it wrongly.
    Scenario() \
        .when(
            lambda: how_the_rule_stands(
                SOME_RULE,
                service=SOME_SERVICE,
                rules=a_platform_answering(an_evaluation(series_unit=Unit.MILLISECONDS)),
                classify=a_classifier(Measure.OTHER, unit=Unit.SECONDS)
            )
        ) \
        .then(_its_series_is_in(Unit.MILLISECONDS))


@pytest.mark.unit
def test_where_the_platform_shows_no_unit_the_series_is_in_its_metric_s() -> None:
    Scenario() \
        .when(
            lambda: how_the_rule_stands(
                SOME_RULE,
                service=SOME_SERVICE,
                rules=a_platform_answering(an_evaluation(series_unit=None)),
                classify=a_classifier(Measure.OTHER, unit=Unit.SECONDS)
            )
        ) \
        .then(_its_series_is_in(Unit.SECONDS))


@pytest.mark.unit
def test_a_series_neither_the_platform_nor_its_name_says_the_unit_of_has_none() -> None:
    # Unknown rather than guessed: a level said in the wrong unit is wrong by
    # its scale.
    Scenario() \
        .when(
            lambda: how_the_rule_stands(
                SOME_RULE,
                service=SOME_SERVICE,
                rules=a_platform_answering(an_evaluation(series_unit=None)),
                classify=a_classifier(Measure.OTHER, unit=None)
            )
        ) \
        .then(_its_series_is_in(None))


@pytest.mark.unit
@pytest.mark.parametrize(("measures", "the_error_rate", "a_latency"), [
    (Measure.ERROR_RATE, True, False),
    (Measure.LATENCY, False, True),
    (Measure.OTHER, False, False)
], ids=["the-error-rate", "a-latency", "something-else"])
def test_the_standing_says_what_the_metrics_source_says_its_series_measures(
        measures: Measure, *, the_error_rate: bool, a_latency: bool) -> None:
    # Then what the rule watched is a figure every reader is already given, and
    # whoever says both would say it twice.
    Scenario() \
        .when(
            lambda: how_the_rule_stands(SOME_RULE,
                                        service=SOME_SERVICE,
                                        rules=a_platform_answering(an_evaluation()),
                                        classify=a_classifier(measures, unit=None))
        ) \
        .then(_it_watches(the_error_rate=the_error_rate, a_latency=a_latency))


@pytest.mark.unit
def test_the_series_is_classified_as_the_service_it_is_asked_about_is_read() -> None:
    # The same query is one service's error rate and not another's.
    classify = a_classifier(Measure.ERROR_RATE, unit=None)

    Scenario() \
        .when(
            lambda: how_the_rule_stands(
                SOME_RULE,
                service=SOME_SERVICE,
                rules=a_platform_answering(an_evaluation()),
                classify=classify
            )
        ) \
        .then(_the_one_series_classified_was(classify, SOME_SERVICE, SOME_QUERY))


@pytest.mark.unit
def test_a_rule_followed_to_no_series_is_not_classified() -> None:
    # No query, so nothing for the metrics source to read - and a standing that
    # watches nothing in particular, in no unit.
    classify = a_classifier(Measure.ERROR_RATE, unit=Unit.SECONDS)

    Scenario() \
        .when(
            lambda: how_the_rule_stands(
                SOME_RULE,
                service=SOME_SERVICE,
                rules=a_platform_answering(an_evaluation(series=None)),
                classify=classify
            )
        ) \
        .then(all_of(
            _its_series_query_is(None),
            _it_watches(the_error_rate=False, a_latency=False),
            _its_series_is_in(None),
            _the_metrics_source_was_not_asked(classify)
        ))


@pytest.mark.unit
def test_a_rule_the_platform_cannot_read_is_unreadable() -> None:
    # Answered as normal, it would confirm whatever was just done.
    platform = create_autospec(AlertingPlatform, instance=True)
    platform.evaluation_of.side_effect = AlertRuleUnreadable("dont-care")

    Scenario() \
        .when(
            attempting(lambda: how_the_rule_stands(
                SOME_RULE,
                service=SOME_SERVICE,
                rules=cast(AlertingPlatform, platform),
                classify=a_classifier(Measure.OTHER, unit=None)
            ))
        ) \
        .then(an_error_was_raised(AlertRuleUnreadable))


def an_evaluation(series: RuleSeries | None = SOME_SERIES,
                  series_unit: Unit | None = None) -> RuleEvaluation:
    return RuleEvaluation(rule=SOME_RULE, service_is=ServiceUnderRule.NORMAL,
                          evaluated_at=SOME_EVALUATION,
                          range_seconds=60, interval_seconds=60, keep_firing_for_seconds=0,
                          pending_seconds=0, held_over_for_seconds=0, series=series,
                          series_unit=series_unit)


def a_platform_answering(evaluation: RuleEvaluation) -> AlertingPlatform:
    platform = create_autospec(AlertingPlatform, instance=True)
    platform.evaluation_of.return_value = evaluation

    return cast(AlertingPlatform, platform)


def a_classifier(measures: Measure, unit: Unit | None) -> SeriesClassifier:
    classify = create_autospec(SeriesClassifier, instance=True)
    classify.return_value = SeriesKind(measures=measures, unit=unit)

    return cast(SeriesClassifier, classify)


def _the_one_evaluation_asked_for_was(platform: Any, rule: str, service: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        asked = [(each.args, each.kwargs) for each in platform.evaluation_of.call_args_list]

        if asked != [((rule,), {"service": service})]:
            raise AssertionError(
                f"Expected [{rule}] asked once what it says of [{service}], got {asked}."
            )

        return True

    return assertion


def _its_series_query_is(expected: SeriesQuery | None) -> Assertion[AlertRuleStanding]:
    def assertion(standing: AlertRuleStanding) -> bool:
        if standing.series_query != expected:
            raise AssertionError(
                f"Expected the rule's series query to be [{expected}], got "
                f"[{standing.series_query}]."
            )

        return True

    return assertion


def _its_series_is_in(expected: Unit | None) -> Assertion[AlertRuleStanding]:
    def assertion(standing: AlertRuleStanding) -> bool:
        if standing.series_unit != expected:
            raise AssertionError(
                f"Expected the rule's series to be in [{expected}], got "
                f"[{standing.series_unit}]."
            )

        return True

    return assertion


def _it_watches(*, the_error_rate: bool, a_latency: bool) -> Assertion[AlertRuleStanding]:
    def assertion(standing: AlertRuleStanding) -> bool:
        said = (standing.series_is_the_error_rate, standing.series_is_a_latency)

        if said != (the_error_rate, a_latency):
            raise AssertionError(
                f"Expected the rule's series to be the error rate [{the_error_rate}] and a "
                f"latency [{a_latency}], got [{said[0]}] and [{said[1]}]."
            )

        return True

    return assertion


def _the_one_series_classified_was(classify: Any, service: str,
                                   query: SeriesQuery) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        asked = [each.args for each in classify.call_args_list]

        if asked != [(service, query)]:
            raise AssertionError(f"Expected [{(service, query)}] classified once, got {asked}.")

        return True

    return assertion


def _the_metrics_source_was_not_asked(classify: Any) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if classify.call_args_list:
            raise AssertionError(
                f"Expected no series to be classified, got {classify.call_args_list}."
            )

        return True

    return assertion
