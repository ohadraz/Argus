"""Where an alert rule stands, composed whole: the real Grafana adapter, over an
HTTP client answering the paths the adapter reads as Grafana answers them,
and the real Prometheus classifier.

So the query the one reads out of a rule is the query the other says the
meaning of, with nothing between: a latency rule reads as a latency in the unit
its panel shows, and one whose panel shows no unit reads in the unit its
metric's name carries.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import create_autospec

import httpx2
import pytest
from alerting_platform.grafana import (
    ANNOTATIONS,
    CONDITION,
    CONDITIONS,
    DASHBOARD,
    DASHBOARD_PATH,
    DASHBOARD_UID_ANNOTATION,
    DATA,
    DATASOURCE_UID,
    DEFAULTS,
    EVALUATOR,
    EXPR,
    EXPRESSION,
    EXPRESSION_DATASOURCE,
    FIELD_CONFIG,
    FOLDER_UID,
    GROUPS,
    GT,
    HEALTH,
    HEALTHY,
    ID,
    INACTIVE,
    INTERVAL,
    LAST_EVALUATION,
    MILLISECONDS_UNIT,
    MODEL,
    PANEL_ID_ANNOTATION,
    PANELS,
    PARAMS,
    REDUCE,
    REF_ID,
    RULE_DEFINITION_PATH,
    RULE_GROUP,
    RULE_GROUP_PATH,
    RULE_STATE_PATH,
    RULES,
    STATE,
    THRESHOLD,
    TYPE,
    UID,
    UNIT,
    Grafana,
    GrafanaSettings,
)
from argus_testkit import as_handed
from argus_testkit.assertions import Assertion
from argus_testkit.scenario import Scenario
from evidence_contract import AlertRuleStanding, SeriesQuery, Unit
from metrics_source import SeriesKind
from metrics_source.prometheus_adapter import QUERIES, what_the_series_is
from metrics_source.prometheus_settings import PrometheusSettings
from read_mcp_server.alert_rules import how_the_rule_stands

SOME_RULE = "some-rule"
# The Prometheus the queries are read for watches one service, so none is named.
# What a series measures is said without asking it.
DONT_CARE_SERVICE = "dont-care-service"
A_PROMETHEUS_WATCHING_ONE_SERVICE = as_handed(PrometheusSettings)(
    prometheus_base_url="http://dont-care:9090"
)
DONT_CARE_EVALUATION = datetime(2026, 10, 6, 10, 20, tzinfo=UTC)

# Where the faked Grafana answers, and the folder, group, dashboard and panel
# its rule names.
SOME_BASE_URL = "http://grafana.invalid"
SOME_FOLDER = "some-folder"
SOME_GROUP = "some-group"
SOME_DASHBOARD = "some-dashboard"
SOME_PANEL = 4
# Required by a rule's shape and read by nothing these cases assert.
DONT_CARE_DATASOURCE = "some-prometheus"
DONT_CARE_THRESHOLD = 0.8
DONT_CARE_INTERVAL_SECONDS = 60
# The query the metrics read takes the slowest one request in twenty by -
# rescaled to milliseconds from a metric named in seconds, so only the panel
# says its unit rightly.
THE_P95_QUERY = QUERIES["p95_ms"]
# A ratio the metrics read takes no figure by, whose metric's name ends in
# `_ratio` - which the name route reads as a share of one.
A_RATIO_QUERY = SeriesQuery("avg(some_confident_ratio)")


@pytest.mark.component
def test_a_latency_rule_reads_as_a_latency_in_the_unit_its_panel_shows() -> None:
    Scenario() \
        .when(
            lambda: how_the_rule_stands(
                SOME_RULE,
                service=DONT_CARE_SERVICE,
                rules=Grafana(a_grafana_settings(), get=a_grafana_over_http(
                    THE_P95_QUERY, panel_unit=MILLISECONDS_UNIT)),
                classify=_as_prometheus_says
            )
        ) \
        .then(
            _the_series_reads(query=THE_P95_QUERY, unit=Unit.MILLISECONDS,
                              the_error_rate=False, a_latency=True)
        )


@pytest.mark.component
def test_a_rule_whose_panel_shows_no_unit_reads_in_the_unit_its_metric_s_name_carries() -> None:
    Scenario() \
        .when(
            lambda: how_the_rule_stands(
                SOME_RULE,
                service=DONT_CARE_SERVICE,
                rules=Grafana(a_grafana_settings(), get=a_grafana_over_http(A_RATIO_QUERY,
                                                                            panel_unit=None)),
                classify=_as_prometheus_says
            )
        ) \
        .then(
            _the_series_reads(query=A_RATIO_QUERY, unit=Unit.SHARE_OF_ONE,
                              the_error_rate=False, a_latency=False)
        )


def _as_prometheus_says(service: str, query: SeriesQuery, /) -> SeriesKind:
    """What a series measures, by the adapter a deployment reads metrics through."""
    return what_the_series_is(service, query, A_PROMETHEUS_WATCHING_ONE_SERVICE)


def a_grafana_settings() -> GrafanaSettings:
    return as_handed(GrafanaSettings)(grafana_base_url=SOME_BASE_URL, grafana_auth_token="")


def a_grafana_over_http(query: str, panel_unit: str | None) -> Any:
    """Grafana's HTTP answers for `SOME_RULE`: a definition reading `query`
    through a reduce and a threshold and naming its panel, the group, the
    rule's state, and the dashboard holding the panel - its unit in its field
    defaults where it has one. Any other URL fails the test that asked it."""
    definition = {
        FOLDER_UID: SOME_FOLDER,
        RULE_GROUP: SOME_GROUP,
        CONDITION: "C",
        ANNOTATIONS: {DASHBOARD_UID_ANNOTATION: SOME_DASHBOARD,
                      PANEL_ID_ANNOTATION: str(SOME_PANEL)},
        DATA: [
            {REF_ID: "A", DATASOURCE_UID: DONT_CARE_DATASOURCE,
             MODEL: {REF_ID: "A", EXPR: query}},
            _an_expression("B", {TYPE: REDUCE, EXPRESSION: "A"}),
            _an_expression("C", {
                TYPE: THRESHOLD,
                EXPRESSION: "B",
                CONDITIONS: [{EVALUATOR: {TYPE: GT, PARAMS: [DONT_CARE_THRESHOLD]}}]
            })
        ]
    }
    state = {DATA: {GROUPS: [{RULES: [{
        UID: SOME_RULE,
        STATE: INACTIVE,
        HEALTH: HEALTHY,
        LAST_EVALUATION: DONT_CARE_EVALUATION.isoformat().replace("+00:00", "Z")
    }]}]}}
    defaults = {UNIT: panel_unit} if panel_unit is not None else {}
    dashboard = {DASHBOARD: {UID: SOME_DASHBOARD,
                             PANELS: [{ID: SOME_PANEL, FIELD_CONFIG: {DEFAULTS: defaults}}]}}
    answers = {
        RULE_DEFINITION_PATH.format(rule=SOME_RULE): definition,
        RULE_GROUP_PATH.format(folder=SOME_FOLDER, group=SOME_GROUP):
            {INTERVAL: DONT_CARE_INTERVAL_SECONDS},
        RULE_STATE_PATH.format(rule=SOME_RULE): state,
        DASHBOARD_PATH.format(uid=SOME_DASHBOARD): dashboard
    }

    def answer(url: str, **_: Any) -> httpx2.Response:
        path = url.removeprefix(SOME_BASE_URL)

        if path not in answers:
            raise AssertionError(f"Grafana was asked for [{path}], which it does not serve.")

        return httpx2.Response(200, json=answers[path], request=httpx2.Request("GET", url))

    get = create_autospec(httpx2.get)
    get.side_effect = answer

    return get


def _an_expression(ref_id: str, model: dict[str, Any]) -> dict[str, Any]:
    return {REF_ID: ref_id, DATASOURCE_UID: EXPRESSION_DATASOURCE, MODEL: {REF_ID: ref_id, **model}}


def _the_series_reads(query: str, unit: Unit, *, the_error_rate: bool,
                      a_latency: bool) -> Assertion[AlertRuleStanding]:
    """The standing's series, every part of it at once: a composition that lost
    two parts reports both."""
    def assertion(standing: AlertRuleStanding) -> bool:
        expected = (SeriesQuery(query), unit, the_error_rate, a_latency)
        read = (standing.series_query, standing.series_unit,
                standing.series_is_the_error_rate, standing.series_is_a_latency)

        if read != expected:
            raise AssertionError(
                f"Expected the series as (query, unit, the error rate, a latency) "
                f"{expected}, got {read}."
            )

        return True

    return assertion
