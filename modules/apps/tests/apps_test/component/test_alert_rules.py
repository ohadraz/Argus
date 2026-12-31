"""Where an alert rule stands, through the two vendors the read tier's root pairs: the
real Grafana adapter, over an HTTP transport answering the paths the adapter reads as
Grafana answers them, and the real Prometheus classifier.

So the query the one reads out of a rule is the query the other says the meaning of, with
nothing between but the tier's own tool: a latency rule reads as a latency in the unit its
panel shows, and one whose panel shows no unit reads in the unit its metric's name carries.
Here and not in the tier's suite, since which two vendors meet is what a deployment
chooses; what the tool makes of any two is `read_mcp_server_test.test_alert_rules`'s.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPMethod
from typing import Any
from unittest.mock import Mock, create_autospec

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
from code_host import CodeHostReads
from core.embedding import Embedder
from deployment_platform import DeploymentPlatformReads
from evidence_contract import AlertRuleStanding, EvidenceWindows, Measure, SeriesQuery, Unit
from log_source import LogSource
from mcp.types import CallToolResult
from mcp_transport import ReadMcpEndpoint
from metrics_source import MetricsSource
from metrics_source.prometheus_adapter import QUERIES, Prometheus
from metrics_source.prometheus_settings import PrometheusSettings
from postgres import Connections
from read_mcp_server import build_server
from repository_index import IndexSettings
from service_register import ServiceRegister
from target_repository import CodeSearch, RepositoryOf

# The read tier's tool that says where a rule stands.
THE_ALERT_RULE = "get_alert_rule"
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
        .when(_the_standing_of_a_rule_over(THE_P95_QUERY, panel_unit=MILLISECONDS_UNIT)) \
        .then(_the_series_reads(query=THE_P95_QUERY, unit=Unit.MILLISECONDS,
                                measures=Measure.LATENCY))


@pytest.mark.component
def test_a_rule_whose_panel_shows_no_unit_reads_in_the_unit_its_metric_s_name_carries() -> None:
    Scenario() \
        .when(_the_standing_of_a_rule_over(A_RATIO_QUERY, panel_unit=None)) \
        .then(_the_series_reads(query=A_RATIO_QUERY, unit=Unit.SHARE_OF_ONE,
                                measures=Measure.OTHER))


def _the_standing_of_a_rule_over(query: str,
                                 *,
                                 panel_unit: str | None) -> Callable[[], AlertRuleStanding]:
    """What the read tier answers of `SOME_RULE`, over the two vendors and nothing else
    behind it."""
    def step() -> AlertRuleStanding:
        prometheus = Prometheus(A_PROMETHEUS_WATCHING_ONE_SERVICE,
                                transport=httpx2.MockTransport(_a_prometheus_not_to_be_asked),
                                reported_by=None)
        server = build_server(
            as_handed(ReadMcpEndpoint)(read_mcp_host="dont-care", read_mcp_port=8198),
            as_handed(EvidenceWindows)(),
            create_autospec(LogSource, instance=True),
            create_autospec(MetricsSource, instance=True),
            create_autospec(DeploymentPlatformReads, instance=True),
            create_autospec(CodeHostReads, instance=True),
            create_autospec(ServiceRegister, instance=True),
            create_autospec(RepositoryOf, instance=True),
            CodeSearch.GREP,
            create_autospec(IndexSettings, instance=True),
            Mock(),
            create_autospec(Embedder, instance=True),
            Grafana(a_grafana_settings(), transport=a_grafana_over_http(query, panel_unit)),
            prometheus.classify,
            create_autospec(Connections, instance=True),
            told={}
        )
        answered = asyncio.run(server.call_tool(THE_ALERT_RULE, {"rule": SOME_RULE,
                                                                 "service": DONT_CARE_SERVICE}))

        if not isinstance(answered, CallToolResult) or answered.is_error:
            raise AssertionError(f"Expected the rule's standing, got {answered!r}.")

        return AlertRuleStanding.model_validate(answered.structured_content)

    return step


def _a_prometheus_not_to_be_asked(request: httpx2.Request) -> httpx2.Response:
    raise AssertionError(f"Expected Prometheus not to be asked, got [{request.url}].")


def a_grafana_settings() -> GrafanaSettings:
    return as_handed(GrafanaSettings)(grafana_base_url=SOME_BASE_URL, grafana_auth_token="")


def a_grafana_over_http(query: str, panel_unit: str | None) -> httpx2.BaseTransport:
    """Grafana's HTTP answers for `SOME_RULE`: a definition reading `query`
    through a reduce and a threshold and naming its panel, the group, the
    rule's state, and the dashboard holding the panel - its unit in its field
    defaults where it has one. Any other request fails the test that made it."""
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

    def answer(request: httpx2.Request) -> httpx2.Response:
        path = str(request.url).removeprefix(SOME_BASE_URL)

        if request.method != HTTPMethod.GET or path not in answers:
            raise AssertionError(
                f"Grafana was asked for [{request.method} {path}], which it does not serve."
            )

        return httpx2.Response(200, json=answers[path])

    return httpx2.MockTransport(answer)


def _an_expression(ref_id: str, model: dict[str, Any]) -> dict[str, Any]:
    return {REF_ID: ref_id, DATASOURCE_UID: EXPRESSION_DATASOURCE, MODEL: {REF_ID: ref_id, **model}}


def _the_series_reads(query: str, unit: Unit,
                      measures: Measure) -> Assertion[AlertRuleStanding]:
    """The standing's series, every part of it at once: a composition that lost
    two parts reports both."""
    def assertion(standing: AlertRuleStanding) -> bool:
        expected = (SeriesQuery(query), unit, measures)
        read = (standing.series_query, standing.series_unit, standing.series_measures)

        if read != expected:
            raise AssertionError(
                f"Expected the series as (query, unit, what it measures) {expected}, got {read}."
            )

        return True

    return assertion
