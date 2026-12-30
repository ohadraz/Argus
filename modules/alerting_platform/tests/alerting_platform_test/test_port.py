"""The alerting platform's port, as every adapter of it answers.

What the port promises, asked of each adapter over one seed: the Grafana adapter
against `grafana_double`, served in-process, and the in-memory double
(`alerting_platform_double`). A promise one of them keeps and the other does not
fails here, so the double cannot drift from the port, and the port names nothing
only Grafana's wire could answer.

The promises and nothing beyond them. Which rule shapes a series is followed
through, and how each of Grafana's answers is read, is `test_grafana.py`'s.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol

import pytest
from alerting_platform import AlertingPlatform, AlertRuleUnreadable, RuleEvaluation
from alerting_platform.grafana import Grafana
from alerting_platform_double import (
    AlertingState,
    HeldRule,
    HeldService,
    InMemoryAlertingPlatform,
)
from argus_testkit import (
    Assertion,
    Scenario,
    an_error_was_raised,
    attempting,
    the_answer_was,
)
from evidence_contract import (
    RuleLine,
    RuleSeries,
    SeriesQuery,
    ServiceUnderRule,
    Unit,
    WorseWhen,
)

from alerting_platform_test.framework import grafana_holding, grafana_settings

SOME_RULE = "some-rule"
SOME_OTHER_RULE = "some-other-rule"
NO_SUCH_RULE = "no-such-rule"

SOME_SERVICE = "some-service"
SOME_OTHER_SERVICE = "some-other-service"
A_SERVICE_THE_RULE_DOES_NOT_WATCH = "a-service-the-rule-does-not-watch"

SOME_QUERY = SeriesQuery("avg(rate(some_errors_total[1m]))")
SOME_LINE_AT = 0.05

# To the microsecond, so a moment the platform cuts is seen cut.
SOME_EVALUATION = datetime(2026, 11, 28, 9, 30, 15, 417000, tzinfo=UTC)

SOME_RANGE_SECONDS = 300
SOME_INTERVAL_SECONDS = 60
SOME_KEEP_FIRING_FOR_SECONDS = 120
SOME_PENDING_SECONDS = 90
# A whole number of evaluations, as a platform counts it, and neither none nor one:
# those are what an adapter that never read it would answer.
SOME_HELD_OVER_FOR_SECONDS = 3 * SOME_INTERVAL_SECONDS

SOME_SERIES = RuleSeries(query=SOME_QUERY, worse_when="above",
                         line=RuleLine(at=SOME_LINE_AT, fires_on_it=False))
SOME_OTHER_SERIES = RuleSeries(query=SeriesQuery("max(some_latency_seconds)"), worse_when="below",
                               line=None)
SOME_UNIT = Unit.SHARE_OF_ONE


def _an_evaluation(rule: str = SOME_RULE,
                   *,
                   service_is: ServiceUnderRule = ServiceUnderRule.NORMAL,
                   series: RuleSeries | None = SOME_SERIES,
                   series_unit: Unit | None = SOME_UNIT) -> RuleEvaluation:
    """A rule's evaluation, every duration a different number - here rather
    than among the helpers below, since the cases' parameters are built from
    it."""
    return RuleEvaluation(rule=rule,
                          service_is=service_is,
                          evaluated_at=SOME_EVALUATION,
                          range_seconds=SOME_RANGE_SECONDS,
                          interval_seconds=SOME_INTERVAL_SECONDS,
                          keep_firing_for_seconds=SOME_KEEP_FIRING_FOR_SECONDS,
                          pending_seconds=SOME_PENDING_SECONDS,
                          held_over_for_seconds=SOME_HELD_OVER_FOR_SECONDS,
                          series=series,
                          series_unit=series_unit)


class _StandsUp(Protocol):
    def __call__(self, state: AlertingState, *, unreachable: bool = ...) -> AlertingPlatform:
        ...


def _in_memory(state: AlertingState, *, unreachable: bool = False) -> AlertingPlatform:
    return InMemoryAlertingPlatform(state, unreachable=unreachable)


def _grafana(state: AlertingState, *, unreachable: bool = False) -> AlertingPlatform:
    return Grafana(grafana_settings(), transport=grafana_holding(state, unreachable=unreachable))


EVERY_ADAPTER = pytest.mark.parametrize("stand_up", [
    pytest.param(_in_memory, id="in-memory"),
    pytest.param(_grafana, id="grafana")
])


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize(("service_is", "the_other_rule_is"), [
    pytest.param(ServiceUnderRule.NORMAL, ServiceUnderRule.NOT_NORMAL, id="normal"),
    pytest.param(ServiceUnderRule.NOT_NORMAL, ServiceUnderRule.NORMAL, id="firing")
])
@pytest.mark.parametrize(("worse_when", "line"), [
    pytest.param("above", RuleLine(at=SOME_LINE_AT, fires_on_it=False), id="above-the-line"),
    pytest.param("above", RuleLine(at=SOME_LINE_AT, fires_on_it=True), id="on-or-above-the-line"),
    pytest.param("below", RuleLine(at=SOME_LINE_AT, fires_on_it=False), id="below-the-line"),
    pytest.param("below", RuleLine(at=SOME_LINE_AT, fires_on_it=True), id="on-or-below-the-line"),
    pytest.param("above", None, id="above-no-line"),
    pytest.param("below", None, id="below-no-line")
])
def test_an_evaluation_is_the_rule_as_the_platform_keeps_it(
    stand_up: _StandsUp, service_is: ServiceUnderRule, the_other_rule_is: ServiceUnderRule,
    worse_when: WorseWhen, line: RuleLine | None
) -> None:
    # Another rule held first, so an adapter answering the first rule it holds
    # would be caught.
    evaluation = _an_evaluation(service_is=service_is,
                                series=RuleSeries(query=SOME_QUERY, worse_when=worse_when,
                                                  line=line))

    Scenario() \
        .given(platform := stand_up(_a_platform_holding(
            _an_evaluation(SOME_OTHER_RULE, service_is=the_other_rule_is, series=None), evaluation
        ))) \
        .when(lambda: platform.evaluation_of(SOME_RULE, service=SOME_SERVICE)) \
        .then(the_answer_was(evaluation))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("unit", list(Unit))
def test_the_unit_a_rule_s_series_is_shown_in_is_answered_beside_it(
    stand_up: _StandsUp, unit: Unit
) -> None:
    Scenario() \
        .given(platform := stand_up(_a_platform_holding(_an_evaluation(series_unit=unit)))) \
        .when(lambda: platform.evaluation_of(SOME_RULE, service=SOME_SERVICE).series_unit) \
        .then(the_answer_was(unit))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_rule_with_no_series_has_no_unit_whatever_its_panel_shows(
    stand_up: _StandsUp
) -> None:
    # The panel shows a unit, and there is no series for it to be the unit of
    # - so a unit handed on would be one no series query stands beside.
    Scenario() \
        .given(platform := stand_up(_a_platform_holding(
            _an_evaluation(series=None, series_unit=SOME_UNIT)
        ))) \
        .when(lambda: platform.evaluation_of(SOME_RULE, service=SOME_SERVICE)) \
        .then(the_answer_was(_an_evaluation(series=None, series_unit=None)))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize(("service", "service_is"), [
    pytest.param(SOME_SERVICE, ServiceUnderRule.NORMAL, id="the-one-that-came-back"),
    pytest.param(SOME_OTHER_SERVICE, ServiceUnderRule.NOT_NORMAL, id="the-one-still-firing")
])
def test_a_rule_of_several_services_answers_for_the_one_asked_about(
    stand_up: _StandsUp, service: str, service_is: ServiceUnderRule
) -> None:
    # The rule is firing, for one of them: answered for the rule as a whole, a
    # change that brought the other back would be refuted and put back.
    Scenario() \
        .given(platform := stand_up(_a_rule_of_two_services_one_firing())) \
        .when(lambda: platform.evaluation_of(SOME_RULE, service=service)) \
        .then(the_answer_was(_an_evaluation(service_is=service_is)))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_service_the_rule_found_nothing_of_was_not_measured(stand_up: _StandsUp) -> None:
    # Neither normal, which confirms whatever was just done, nor the firing of
    # another service, which puts it back. How the rule reads is said all the same.
    Scenario() \
        .given(platform := stand_up(_a_rule_of_two_services_one_firing())) \
        .when(lambda: platform.evaluation_of(SOME_RULE,
                                             service=A_SERVICE_THE_RULE_DOES_NOT_WATCH)) \
        .then(_nothing_was_measured_and_the_rest_is(_an_evaluation()))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("service", [
    pytest.param(SOME_SERVICE, id="found-to-have-no-data"),
    pytest.param(A_SERVICE_THE_RULE_DOES_NOT_WATCH, id="not-found-at-all")
])
def test_a_service_is_normal_for_want_of_data_where_the_rule_calls_no_data_normal(
    stand_up: _StandsUp, service: str
) -> None:
    # Said apart from a service measured normal: a service that stopped reporting
    # reads the same, and only its caller can tell which it is.
    Scenario() \
        .given(platform := stand_up(AlertingState(rules=(HeldRule(
            evaluation=_an_evaluation(),
            services=(HeldService(SOME_SERVICE, ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA),
                      HeldService(SOME_OTHER_SERVICE, ServiceUnderRule.NOT_NORMAL))
        ),)))) \
        .when(lambda: platform.evaluation_of(SOME_RULE, service=service)) \
        .then(the_answer_was(
            _an_evaluation(service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA)
        ))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("services", [
    pytest.param((), id="telling-no-services-apart"),
    pytest.param((HeldService(SOME_SERVICE, ServiceUnderRule.NORMAL),), id="of-several-services")
])
def test_an_evaluation_that_measured_nothing_says_so_and_still_how_the_rule_reads(
    stand_up: _StandsUp, services: tuple[HeldService, ...]
) -> None:
    # Normal, as held: an adapter that took the platform's word for it, or what the
    # service was left in from before, would answer normal.
    Scenario() \
        .given(platform := stand_up(AlertingState(rules=(
            HeldRule(evaluation=_an_evaluation(), measured=False, services=services),
        )))) \
        .when(lambda: platform.evaluation_of(SOME_RULE, service=SOME_SERVICE)) \
        .then(_nothing_was_measured_and_the_rest_is(_an_evaluation()))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize(("rule", "unreachable"), [
    pytest.param(NO_SUCH_RULE, False, id="a rule the platform does not evaluate"),
    pytest.param(SOME_RULE, True, id="a platform nothing reaches")
])
def test_a_rule_the_platform_cannot_read_is_refused_rather_than_normal(
    stand_up: _StandsUp, rule: str, *, unreachable: bool
) -> None:
    # Normal, as held: an adapter that answered at all would answer normal.
    Scenario() \
        .given(platform := stand_up(_a_platform_holding(_an_evaluation()),
                                    unreachable=unreachable)) \
        .when(attempting(lambda: platform.evaluation_of(rule, service=SOME_SERVICE))) \
        .then(an_error_was_raised(AlertRuleUnreadable))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("measured", [
    pytest.param(True, id="measured"),
    pytest.param(False, id="measured-nothing")
])
def test_the_series_a_rule_watches_is_its_own_whatever_its_last_evaluation_measured(
    stand_up: _StandsUp, *, measured: bool
) -> None:
    # Another rule, watching another series, held first.
    Scenario() \
        .given(platform := stand_up(AlertingState(rules=(
            HeldRule(evaluation=_an_evaluation(SOME_OTHER_RULE, series=SOME_OTHER_SERIES)),
            HeldRule(evaluation=_an_evaluation(), measured=measured)
        )))) \
        .when(lambda: platform.series_of(SOME_RULE)) \
        .then(the_answer_was(SOME_SERIES))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize(("rule", "unreachable"), [
    pytest.param(SOME_OTHER_RULE, False, id="a rule with no series"),
    pytest.param(NO_SUCH_RULE, False, id="a rule the platform does not evaluate"),
    pytest.param(SOME_RULE, True, id="a platform nothing reaches")
])
def test_a_series_that_cannot_be_said_is_none_rather_than_refused(
    stand_up: _StandsUp, rule: str, *, unreachable: bool
) -> None:
    Scenario() \
        .given(platform := stand_up(_a_platform_holding(
            _an_evaluation(), _an_evaluation(SOME_OTHER_RULE, series=None)
        ), unreachable=unreachable)) \
        .when(lambda: platform.series_of(rule)) \
        .then(the_answer_was(None))


def _a_platform_holding(*evaluations: RuleEvaluation) -> AlertingState:
    """A platform whose every rule's last evaluation measured something."""
    return AlertingState(rules=tuple(HeldRule(evaluation=each) for each in evaluations))


def _a_rule_of_two_services_one_firing() -> AlertingState:
    return AlertingState(rules=(HeldRule(
        evaluation=_an_evaluation(),
        services=(HeldService(SOME_SERVICE, ServiceUnderRule.NORMAL),
                  HeldService(SOME_OTHER_SERVICE, ServiceUnderRule.NOT_NORMAL))
    ),))


def _nothing_was_measured_and_the_rest_is(expected: RuleEvaluation) -> Assertion[RuleEvaluation]:
    """The reason is each platform's own to word, and has to be there; everything
    else is the rule's definition as held."""
    def assertion(answer: RuleEvaluation) -> bool:
        if answer.service_is is not ServiceUnderRule.NOT_MEASURED or not answer.unmeasured_because:
            raise AssertionError(
                f"Expected nothing to have been measured of the service, and why, got "
                f"[{answer.service_is}] because [{answer.unmeasured_because}]."
            )

        rest = answer.model_copy(update={"service_is": expected.service_is,
                                         "unmeasured_because": expected.unmeasured_because})

        if rest != expected:
            raise AssertionError(f"Expected the rule to read as {expected}, got {rest}.")

        return True

    return assertion
