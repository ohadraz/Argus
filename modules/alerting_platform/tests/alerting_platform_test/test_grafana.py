"""Where an alert rule stands, as Grafana answers it.

What Mitigation judges an action on a series alert by: whether the rule that
paged has stopped firing, as of an evaluation it can date, and how long the rule
looks back - which is what says how long a recovery takes to show in it.

Read from Grafana and answered in a shape that names no vendor. Nothing here
judges either: a rule that is normal is reported normal, and whether that
evaluation came late enough to say anything about an action is the caller's.
Nor is the rule's query read: what it measures, and the unit its metric's name
carries, are the metrics source's to say.
"""

from __future__ import annotations

import logging
import traceback
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from unittest.mock import create_autospec

import httpx2
import pytest
from alerting_platform import AlertRuleUnreadable, RuleEvaluation
from alerting_platform.grafana import (
    ANNOTATIONS,
    BYTES_UNIT,
    CLASSIC_CONDITIONS,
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
    FOR,
    FROM,
    GROUPS,
    GT,
    GTE,
    HEALTH,
    HEALTHY,
    ID,
    INACTIVE,
    INTERVAL,
    KEEP_FIRING_FOR,
    LAST_EVALUATION,
    LT,
    LTE,
    MILLISECONDS_UNIT,
    MODEL,
    PANEL_ID_ANNOTATION,
    PANELS,
    PARAMS,
    PERCENT_OF_ONE_UNIT,
    PERCENT_UNIT,
    QUERY,
    REDUCE,
    REF_ID,
    RELATIVE_TIME_RANGE,
    RULE_DEFINITION_PATH,
    RULE_GROUP,
    RULE_GROUP_PATH,
    RULE_STATE_PATH,
    RULES,
    SECONDS_UNIT,
    STATE,
    THRESHOLD,
    TYPE,
    UID,
    UNIT,
    FetchFromGrafana,
    Grafana,
    GrafanaSettings,
    fetch_from_grafana,
    the_evaluation_of,
    the_series_the_rule_watches,
)
from argus_testkit import as_handed
from argus_testkit.assertions import (
    Assertion,
    all_of,
    an_error_was_raised,
    the_error_mentioned,
)
from argus_testkit.logs import one_record_was_logged
from argus_testkit.scenario import Scenario, attempting
from core import AUTHORIZATION_HEADER, BEARER_SCHEME
from evidence_contract import RuleLine, RuleSeries, SeriesQuery, Unit, WorseWhen

from alerting_platform_test.framework import FIRING, NO_DATA

SOME_RULE = "some-rule"
SOME_OTHER_RULE = "some-other-rule"
SOME_FOLDER = "some-folder"
SOME_GROUP = "some-group"
SOME_EVALUATION = datetime(2026, 10, 6, 10, 20, tzinfo=UTC)
# As Grafana writes it: RFC 3339, in UTC.
SOME_EVALUATION_AS_SERVED = SOME_EVALUATION.isoformat().replace("+00:00", "Z")

DONT_CARE_PATH = "/some/path"
SOME_BASE_URL = "http://grafana.invalid"

SOME_QUERY = "avg(some_confident_ratio)"
SOME_DASHBOARD = "some-dashboard"
SOME_PANEL = 4
SOME_OTHER_QUERY = "avg(some_other_ratio)"

# A threshold as JSON may carry one and Python reads it back: ten to the four
# hundredth, a whole number no float holds.
A_WHOLE_NUMBER_PAST_ANY_FLOAT = 10 ** 400

# Grafana's other words for a rule's state in its Prometheus-compatible answer,
# which Argus never reads by name: anything but inactive is not normal. Its
# word for a firing rule is the framework's, which serves it to the port's
# suite too.
PENDING = "pending"

# And its other words for how the rule's last evaluation went, `nodata` among
# them, likewise the framework's.
ERRORED = "error"

# Grafana's words for an expression step and a threshold's evaluator that Argus
# does not follow, and so never names.
A_MATH_STEP = "math"
A_RANGE_EVALUATOR = "outside_range"


@pytest.mark.unit
def test_a_firing_rule_is_not_normal_as_of_its_last_evaluation() -> None:
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(state=FIRING))
        ) \
        .then(all_of(
            _it_reads_normal(expected=False),
            _it_was_evaluated_at(SOME_EVALUATION)
        ))


@pytest.mark.unit
def test_an_evaluation_said_with_no_zone_is_read_as_utc() -> None:
    # A caller compares it with the moment an action was made, which has a zone -
    # and a moment that has none cannot be compared with one that does.
    with_no_zone = SOME_EVALUATION_AS_SERVED.removesuffix("Z")

    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(evaluated=with_no_zone))
        ) \
        .then(_it_was_evaluated_at(SOME_EVALUATION))


@pytest.mark.unit
def test_an_inactive_rule_is_normal() -> None:
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(state=INACTIVE))
        ) \
        .then(_it_reads_normal(expected=True))


@pytest.mark.unit
def test_a_pending_rule_is_not_normal() -> None:
    # Its condition holds and has not held long enough to fire. That is not a
    # rule that has stopped firing, which is the only thing "normal" may mean.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(state=PENDING))
        ) \
        .then(_it_reads_normal(expected=False))


@pytest.mark.unit
def test_the_state_read_is_the_rules_own_among_the_others_grafana_lists() -> None:
    # The rules API answers in groups, and another rule listed first - firing,
    # while this one is not - is somebody else's incident.
    Scenario() \
        .when(
            lambda: the_evaluation_of(
                SOME_RULE,
                fetch=a_grafana_holding(state=INACTIVE, others_firing=(SOME_OTHER_RULE,))
            )
        ) \
        .then(_it_reads_normal(expected=True))


@pytest.mark.unit
def test_how_far_back_the_rule_looks_is_its_widest_query_range() -> None:
    # A rule built of several queries looks back as far as the widest of them,
    # and that is how long a recovery takes to show in it.
    narrow, wide = 120, 600

    Scenario() \
        .when(
            lambda: the_evaluation_of(
                SOME_RULE, fetch=a_grafana_holding(ranges_seconds=(narrow, wide))
            )
        ) \
        .then(_it_looks_back_seconds(wide))


@pytest.mark.unit
def test_a_rule_with_no_ranged_query_looks_back_nothing() -> None:
    # A step that names no range adds nothing to how far back the rule looks.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(ranges_seconds=()))
        ) \
        .then(_it_looks_back_seconds(0))


@pytest.mark.unit
def test_the_interval_is_the_groups() -> None:
    # Grafana evaluates every rule in a group on the group's interval; the rule
    # itself carries none.
    some_interval_seconds = 30

    Scenario() \
        .when(
            lambda: the_evaluation_of(
                SOME_RULE, fetch=a_grafana_holding(interval_seconds=some_interval_seconds)
            )
        ) \
        .then(_it_is_evaluated_every(some_interval_seconds))


@pytest.mark.unit
@pytest.mark.parametrize(("keep_firing_for", "expected"), [
    (None, timedelta()),
    ("", timedelta()),
    ("0", timedelta()),
    ("0s", timedelta()),
    ("45s", timedelta(seconds=45)),
    ("1m30s", timedelta(minutes=1, seconds=30)),
    ("1h", timedelta(hours=1)),
    ("1h30m", timedelta(hours=1, minutes=30)),
    ("1d", timedelta(days=1)),
    ("1d12h", timedelta(days=1, hours=12)),
    ("1w", timedelta(weeks=1)),
    # Prometheus counts a year as 365 days, whichever year it is.
    ("1y", timedelta(days=365)),
    # Whole seconds are all the standing holds, and a part of one is rounded up:
    # a wait said short is a rule judged before it could have stopped firing.
    ("500ms", timedelta(seconds=1)),
    ("1s500ms", timedelta(seconds=2))
])
def test_keep_firing_for_is_read_from_the_rules_duration(keep_firing_for: str | None,
                                                         expected: timedelta) -> None:
    Scenario() \
        .when(
            lambda: the_evaluation_of(
                SOME_RULE, fetch=a_grafana_holding(keep_firing_for=keep_firing_for)
            )
        ) \
        .then(_it_keeps_firing_for(expected))


@pytest.mark.unit
@pytest.mark.parametrize(("pending", "expected"), [
    (None, timedelta()),
    ("0s", timedelta()),
    ("5m", timedelta(minutes=5)),
    ("1m30s", timedelta(minutes=1, seconds=30))
])
def test_how_long_the_rule_waits_before_firing_is_read_from_its_for(pending: str | None,
                                                                    expected: timedelta) -> None:
    # Grafana's `for`: how long the condition has to hold before the rule fires.
    # It is part of the time from an onset to its alert, so a write-up calling
    # detection slow has to know it.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(pending=pending))
        ) \
        .then(_it_waits_before_firing(expected))


@pytest.mark.unit
@pytest.mark.parametrize("duration", [
    pytest.param("5", id="no unit"),
    pytest.param("1.5h", id="a fraction"),
    pytest.param("30m1h", id="units out of order"),
    pytest.param("1h1h", id="a unit twice"),
    pytest.param("1d 12h", id="a space inside"),
    pytest.param("-5m", id="a negative"),
    pytest.param("a day", id="words")
])
@pytest.mark.parametrize("field", [KEEP_FIRING_FOR, FOR])
def test_a_duration_that_cannot_be_read_whole_refuses_the_rule(field: str,
                                                               duration: str) -> None:
    # Read as the part of it that could be, a rule that keeps firing for a day
    # would be judged a day early, and a fix that worked put back.
    a_rule = (a_grafana_holding(keep_firing_for=duration)
              if field == KEEP_FIRING_FOR
              else a_grafana_holding(pending=duration))

    Scenario() \
        .when(attempting(lambda: the_evaluation_of(SOME_RULE, fetch=a_rule))) \
        .then(all_of(
            an_error_was_raised(AlertRuleUnreadable),
            the_error_mentioned(SOME_RULE),
            the_error_mentioned(f"[{field}] is [{duration}]")
        ))


@pytest.mark.unit
def test_the_rule_names_the_query_of_the_series_it_watches() -> None:
    # The postmortem names the series by it: the alert's words are the rule's
    # condition, and a series named by its condition is named by its threshold.
    # Followed as the metrics read follows it, so the query named is the one
    # the readings were read with.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(
                steps=(a_query("A", SOME_QUERY),
                       a_reduce("B", of="A"),
                       a_threshold("C", of="B", evaluator=LT)),
                condition="C"))
        ) \
        .then(_it_watches(SOME_QUERY))


@pytest.mark.unit
def test_a_rule_whose_series_argus_cannot_follow_names_no_query() -> None:
    # Two queries, so no one series is what paged - and none is named.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(
                steps=(a_query("A", SOME_QUERY),
                       a_query("B", SOME_OTHER_QUERY),
                       a_reduce("C", of="A"),
                       a_threshold("D", of="C", evaluator=GT)),
                condition="D"))
        ) \
        .then(_it_watches(None))


@pytest.mark.unit
@pytest.mark.parametrize(("grafanas_unit", "unit"), [
    (PERCENT_OF_ONE_UNIT, Unit.SHARE_OF_ONE),
    (PERCENT_UNIT, Unit.PERCENT),
    (MILLISECONDS_UNIT, Unit.MILLISECONDS),
    (SECONDS_UNIT, Unit.SECONDS),
    (BYTES_UNIT, Unit.BYTES)
], ids=["a-share-of-one", "a-percentage", "milliseconds", "seconds", "bytes"])
def test_the_series_unit_is_the_one_the_rule_s_linked_panel_shows(grafanas_unit: str,
                                                                  unit: Unit) -> None:
    # Grafana's own route from a rule to a unit: the rule names its panel, and
    # the panel says the unit its values are in - as Grafana's id, said here in
    # Argus's words.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(
                steps=_a_series_read_with(SOME_QUERY), condition="C",
                linked_to=(SOME_DASHBOARD, str(SOME_PANEL)),
                dashboard=a_dashboard(a_panel(SOME_PANEL, unit=grafanas_unit))))
        ) \
        .then(_its_series_is_in(unit))


@pytest.mark.unit
def test_a_linked_panel_inside_a_collapsed_row_is_found() -> None:
    # A collapsed row keeps its panels inside it rather than beside it.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(
                steps=_a_series_read_with(SOME_QUERY), condition="C",
                linked_to=(SOME_DASHBOARD, str(SOME_PANEL)),
                dashboard=a_dashboard(a_row(a_panel(SOME_PANEL, unit=MILLISECONDS_UNIT)))))
        ) \
        .then(_its_series_is_in(Unit.MILLISECONDS))


@pytest.mark.unit
def test_a_rule_linked_to_no_panel_shows_its_series_in_no_unit() -> None:
    # Which is not the series having none: the metrics source is asked next,
    # for the unit its metric's name carries.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(
                steps=_a_series_read_with(SOME_QUERY), condition="C"))
        ) \
        .then(_its_series_is_in(None))


@pytest.mark.unit
def test_a_linked_panel_that_names_no_unit_shows_its_series_in_none() -> None:
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(
                steps=_a_series_read_with(SOME_QUERY), condition="C",
                linked_to=(SOME_DASHBOARD, str(SOME_PANEL)),
                dashboard=a_dashboard(a_panel(SOME_PANEL, unit=None))))
        ) \
        .then(_its_series_is_in(None))


@pytest.mark.unit
def test_a_dashboard_grafana_will_not_serve_costs_the_unit_and_not_the_standing() -> None:
    # The unit is how a level is said, not whether the rule has stopped firing:
    # a dashboard out of reach is no reason to judge a mitigation by nothing.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(
                steps=_a_series_read_with(SOME_QUERY), condition="C",
                linked_to=(SOME_DASHBOARD, str(SOME_PANEL)),
                dashboard=None))
        ) \
        .then(all_of(_it_reads_normal(expected=True), _its_series_is_in(None)))


@pytest.mark.unit
@pytest.mark.parametrize("unit", ["none", "short", "reqps"],
                         ids=["a-plain-number", "a-short-number", "a-unit-argus-cannot-say"])
def test_a_panel_showing_no_unit_argus_can_say_shows_its_series_in_none(unit: str) -> None:
    # Grafana's two plain-number formats are formats, not units: "850 none" is
    # no way to say a level. And a unit Argus has no word for is one it cannot
    # say a level in. Either way the metrics source is asked next.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(
                steps=_a_series_read_with(SOME_QUERY), condition="C",
                linked_to=(SOME_DASHBOARD, str(SOME_PANEL)),
                dashboard=a_dashboard(a_panel(SOME_PANEL, unit=unit))))
        ) \
        .then(_its_series_is_in(None))


@pytest.mark.unit
@pytest.mark.parametrize("dashboard", [
    {DASHBOARD: {PANELS: [{ID: SOME_PANEL, FIELD_CONFIG: {DEFAULTS: None}}]}},
    {DASHBOARD: {PANELS: ["not a panel"]}},
    {DASHBOARD: None}
], ids=["defaults-null", "a-panel-that-is-not-an-object", "no-dashboard-in-the-answer"])
def test_a_dashboard_answered_in_a_shape_not_read_costs_the_unit_and_not_the_standing(
        dashboard: dict[str, Any]) -> None:
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(
                steps=_a_series_read_with(SOME_QUERY), condition="C",
                linked_to=(SOME_DASHBOARD, str(SOME_PANEL)),
                dashboard=dashboard))
        ) \
        .then(all_of(_it_reads_normal(expected=True), _its_series_is_in(None)))


@pytest.mark.unit
def test_a_rule_whose_series_argus_cannot_follow_shows_no_unit() -> None:
    # No one series, so no unit of one - whatever the panel it names shows.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(
                steps=(a_query("A", SOME_QUERY),
                       a_query("B", SOME_OTHER_QUERY),
                       a_reduce("C", of="A"),
                       a_threshold("D", of="C", evaluator=GT)),
                condition="D",
                linked_to=(SOME_DASHBOARD, str(SOME_PANEL)),
                dashboard=a_dashboard(a_panel(SOME_PANEL, unit=MILLISECONDS_UNIT))))
        ) \
        .then(_its_series_is_in(None))


@pytest.mark.unit
def test_a_rule_grafana_reports_no_state_for_is_unreadable() -> None:
    # Answered as normal, an absent rule would confirm whatever was just done.
    Scenario() \
        .when(
            attempting(lambda: the_evaluation_of(
                SOME_RULE, fetch=a_grafana_holding(state=None)
            ))
        ) \
        .then(an_error_was_raised(AlertRuleUnreadable))


@pytest.mark.unit
@pytest.mark.parametrize("health", [ERRORED, NO_DATA])
def test_a_rule_whose_evaluation_measured_nothing_is_unreadable(health: str) -> None:
    # Grafana reports a rule whose query failed, or found no data, as inactive,
    # and says why only in its health. Read as normal, an evaluation that
    # measured nothing would confirm whatever was just done.
    Scenario() \
        .when(
            attempting(lambda: the_evaluation_of(
                SOME_RULE, fetch=a_grafana_holding(state=INACTIVE, health=health)
            ))
        ) \
        .then(an_error_was_raised(AlertRuleUnreadable))


@pytest.mark.unit
@pytest.mark.parametrize(
    "missing", [FOLDER_UID, RULE_GROUP, INTERVAL, STATE, LAST_EVALUATION]
)
def test_an_answer_missing_a_field_it_is_read_by_is_unreadable(missing: str) -> None:
    # Whichever of the three reads it was, a shape Grafana did not answer in is
    # a standing nobody can vouch for - and not a reason to fail some other way.
    Scenario() \
        .when(
            attempting(lambda: the_evaluation_of(
                SOME_RULE, fetch=a_grafana_holding(state=INACTIVE, missing=missing)
            ))
        ) \
        .then(an_error_was_raised(AlertRuleUnreadable))


@pytest.mark.unit
def test_grafana_answering_with_an_error_is_unreadable() -> None:
    a_refusing_get = create_autospec(httpx2.get)
    a_refusing_get.return_value = httpx2.Response(500, request=a_request())

    Scenario() \
        .when(
            attempting(lambda: fetch_from_grafana(DONT_CARE_PATH, a_settings(), get=a_refusing_get))
        ) \
        .then(an_error_was_raised(AlertRuleUnreadable))


@pytest.mark.unit
def test_grafana_out_of_reach_is_unreadable() -> None:
    an_unreachable_get = create_autospec(httpx2.get)
    an_unreachable_get.side_effect = httpx2.ConnectError("connection refused")

    Scenario() \
        .when(
            attempting(lambda: fetch_from_grafana(
                DONT_CARE_PATH, a_settings(), get=an_unreachable_get
            ))
        ) \
        .then(an_error_was_raised(AlertRuleUnreadable))


@pytest.mark.unit
def test_an_answer_that_is_not_json_is_unreadable() -> None:
    # What a proxy in front of Grafana answers with when Grafana is not there to.
    a_get_answering_a_page = create_autospec(httpx2.get)
    a_get_answering_a_page.return_value = httpx2.Response(
        200, text="<html>Bad Gateway</html>", request=a_request()
    )

    Scenario() \
        .when(
            attempting(lambda: fetch_from_grafana(
                DONT_CARE_PATH, a_settings(), get=a_get_answering_a_page
            ))
        ) \
        .then(an_error_was_raised(AlertRuleUnreadable))


@pytest.mark.unit
def test_a_credential_is_sent_as_a_bearer_token() -> None:
    some_token = "some-grafana-token"
    a_get = an_answering_get()

    Scenario() \
        .when(lambda: fetch_from_grafana(DONT_CARE_PATH, a_settings(some_token), get=a_get)) \
        .then(_it_asked_with_the_credential(a_get, f"{BEARER_SCHEME} {some_token}"))


@pytest.mark.unit
def test_no_credential_is_sent_where_none_is_configured() -> None:
    a_get = an_answering_get()

    Scenario() \
        .when(lambda: fetch_from_grafana(DONT_CARE_PATH, a_settings(token=""), get=a_get)) \
        .then(_it_asked_with_the_credential(a_get, None))


@pytest.mark.unit
def test_the_platform_says_where_a_rule_stands_as_the_grafana_it_was_given_answers() -> None:
    # The port's question, put to the Grafana the deployment named, over HTTP.
    Scenario() \
        .given(
            a_get := _a_get_answering_as(a_grafana_holding(state=FIRING))
        ) \
        .when(
            lambda: Grafana(a_settings(), get=a_get).evaluation_of(SOME_RULE)
        ) \
        .then(_it_reads_normal(expected=False))


@pytest.mark.unit
def test_the_platform_follows_a_rule_to_its_series_as_the_grafana_it_was_given_answers() -> None:
    Scenario() \
        .given(
            a_get := _a_get_answering_as(a_grafana_defining(
                a_query("A", SOME_QUERY),
                a_reduce("B", of="A"),
                a_threshold("C", of="B", evaluator=LT),
                condition="C"
            ))
        ) \
        .when(
            lambda: Grafana(a_settings(), get=a_get).series_of(SOME_RULE)
        ) \
        .then(_the_series_is(SOME_QUERY, "below", RuleLine(at=0.8, fires_on_it=False)))


@pytest.mark.unit
@pytest.mark.parametrize(("evaluator", "worse_when", "fires_on_it"), [
    (GT, "above", False),
    (GTE, "above", True),
    (LT, "below", False),
    (LTE, "below", True)
])
def test_a_threshold_over_a_reduced_query_is_followed_to_its_query_and_direction(
        evaluator: str, worse_when: WorseWhen, *, fires_on_it: bool) -> None:
    # Grafana's own default shape for a rule: a query, a reduce over it, and a
    # threshold over the reduce - the condition naming the threshold. Followed
    # from the condition back to the one query it reads.
    Scenario() \
        .when(
            lambda: the_series_the_rule_watches(
                SOME_RULE, fetch=a_grafana_defining(
                    a_query("A", SOME_QUERY),
                    a_reduce("B", of="A"),
                    a_threshold("C", of="B", evaluator=evaluator),
                    condition="C"
                )
            )
        ) \
        .then(_the_series_is(SOME_QUERY, worse_when, RuleLine(at=0.8, fires_on_it=fires_on_it)))


@pytest.mark.unit
def test_a_classic_condition_is_followed_to_its_query_and_direction() -> None:
    # The older shape, still provisioned: one expression naming the query in
    # its own parameters and carrying the evaluator beside it.
    Scenario() \
        .when(
            lambda: the_series_the_rule_watches(
                SOME_RULE, fetch=a_grafana_defining(
                    a_query("A", SOME_QUERY),
                    a_classic_condition("B", of="A", evaluator=LT),
                    condition="B"
                )
            )
        ) \
        .then(_the_series_is(SOME_QUERY, "below", RuleLine(at=0.8, fires_on_it=False)))


@pytest.mark.unit
def test_a_classic_condition_joining_two_clauses_watches_no_series_argus_can_follow() -> None:
    # Two clauses joined by AND or OR fire on two comparisons at once, so no one
    # series is what paged. And a rule Argus cannot follow costs the window its
    # sixth series - never the window itself.
    some_clause = {EVALUATOR: {TYPE: LT, PARAMS: [0.8]}, QUERY: {PARAMS: ["A"]}}

    Scenario() \
        .when(
            lambda: the_series_the_rule_watches(
                SOME_RULE, fetch=a_grafana_defining(
                    a_query("A", SOME_QUERY),
                    an_expression(
                        "B", {TYPE: CLASSIC_CONDITIONS, CONDITIONS: [some_clause, some_clause]}
                    ),
                    condition="B"
                )
            )
        ) \
        .then(_no_series_is_followed())


@pytest.mark.unit
def test_a_rule_with_a_math_step_watches_no_series_argus_can_follow() -> None:
    # A math expression between the query and the threshold changes what is
    # compared. The query's own series is not what fires the rule, and judging
    # it as though it were would date the onset off the wrong numbers.
    Scenario() \
        .when(
            lambda: the_series_the_rule_watches(
                SOME_RULE, fetch=a_grafana_defining(
                    a_query("A", SOME_QUERY),
                    a_reduce("B", of="A"),
                    a_math("C", expression="$B * 100"),
                    a_threshold("D", of="C", evaluator=GT),
                    condition="D"
                )
            )
        ) \
        .then(_no_series_is_followed())


@pytest.mark.unit
def test_a_rule_reading_two_queries_watches_no_series_argus_can_follow() -> None:
    Scenario() \
        .when(
            lambda: the_series_the_rule_watches(
                SOME_RULE, fetch=a_grafana_defining(
                    a_query("A", SOME_QUERY),
                    a_query("B", SOME_OTHER_QUERY),
                    a_reduce("C", of="A"),
                    a_threshold("D", of="C", evaluator=GT),
                    condition="D"
                )
            )
        ) \
        .then(_no_series_is_followed())


@pytest.mark.unit
def test_a_step_with_no_model_watches_no_series_argus_can_follow() -> None:
    # A shape this does not follow, like any other: no series, and the window
    # read without it - never a raw error out of the metrics read, which would
    # cost the whole window.
    Scenario() \
        .when(
            lambda: the_series_the_rule_watches(
                SOME_RULE, fetch=a_grafana_defining(
                    a_query("A", SOME_QUERY),
                    a_reduce("B", of="A"),
                    {**a_threshold("C", of="B", evaluator=GT), MODEL: None},
                    condition="C"
                )
            )
        ) \
        .then(_no_series_is_followed())


@pytest.mark.unit
def test_a_rule_with_a_step_with_no_model_still_says_where_it_stands() -> None:
    # The series is what is lost, as for any shape this does not follow - not
    # the standing, which the rule's state answers whatever its steps say.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(
                state=FIRING,
                steps=(a_query("A", SOME_QUERY),
                       a_reduce("B", of="A"),
                       {**a_threshold("C", of="B", evaluator=GT), MODEL: None}),
                condition="C"))
        ) \
        .then(_it_reads_normal(expected=False))


@pytest.mark.unit
def test_a_threshold_no_float_holds_watches_no_series_argus_can_follow() -> None:
    # A whole number JSON may carry and no float holds: a shape this does not
    # follow, like a step with no model - no series, and the window read
    # without it.
    Scenario() \
        .when(
            lambda: the_series_the_rule_watches(
                SOME_RULE, fetch=a_grafana_defining(
                    a_query("A", SOME_QUERY),
                    a_reduce("B", of="A"),
                    a_threshold("C", of="B", evaluator=GT, at=A_WHOLE_NUMBER_PAST_ANY_FLOAT),
                    condition="C"
                )
            )
        ) \
        .then(_no_series_is_followed())


@pytest.mark.unit
def test_a_rule_with_a_threshold_no_float_holds_still_says_where_it_stands() -> None:
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(
                state=FIRING,
                steps=(a_query("A", SOME_QUERY),
                       a_reduce("B", of="A"),
                       a_threshold("C", of="B", evaluator=GT,
                                   at=A_WHOLE_NUMBER_PAST_ANY_FLOAT)),
                condition="C"))
        ) \
        .then(_it_reads_normal(expected=False))


@pytest.mark.unit
def test_a_rule_firing_inside_or_outside_a_range_has_no_one_direction() -> None:
    # Worse above and worse below at once. A series with two bad sides cannot
    # be turned so that higher is worse.
    Scenario() \
        .when(
            lambda: the_series_the_rule_watches(
                SOME_RULE, fetch=a_grafana_defining(
                    a_query("A", SOME_QUERY),
                    a_reduce("B", of="A"),
                    a_threshold("C", of="B", evaluator=A_RANGE_EVALUATOR),
                    condition="C"
                )
            )
        ) \
        .then(_no_series_is_followed())


@pytest.mark.unit
def test_a_query_with_no_expression_watches_no_series_argus_can_follow() -> None:
    # A query step with no expression has nothing to ask the metrics backend. One
    # in some other language than PromQL is followed, and refused there instead.
    Scenario() \
        .when(
            lambda: the_series_the_rule_watches(
                SOME_RULE, fetch=a_grafana_defining(
                    a_query("A", None),
                    a_reduce("B", of="A"),
                    a_threshold("C", of="B", evaluator=GT),
                    condition="C"
                )
            )
        ) \
        .then(_no_series_is_followed())


@pytest.mark.unit
def test_a_rule_whose_query_is_not_text_is_unreadable() -> None:
    # Not a shape Argus declines to follow, which is no series, but an answer
    # nobody can vouch for - so the standing is refused, as for any answer of
    # Grafana's that could not be read.
    some_query_that_is_no_text = 42

    Scenario() \
        .when(
            attempting(lambda: the_evaluation_of(SOME_RULE, fetch=a_grafana_holding(
                steps=_a_series_read_with_an_expression(some_query_that_is_no_text),
                condition="C")))
        ) \
        .then(an_error_was_raised(AlertRuleUnreadable))


@pytest.mark.unit
def test_a_rule_whose_query_is_not_text_watches_no_series() -> None:
    # The metrics read goes without it, as it does for a rule Grafana will not
    # define.
    some_query_that_is_no_text = 42

    Scenario() \
        .when(
            lambda: the_series_the_rule_watches(
                SOME_RULE, fetch=a_grafana_defining(
                    *_a_series_read_with_an_expression(some_query_that_is_no_text),
                    condition="C"
                )
            )
        ) \
        .then(_no_series_is_followed())


@pytest.mark.unit
def test_a_rule_grafana_will_not_define_watches_no_series() -> None:
    # The rule's series is a sixth signal a window can do without. Grafana out
    # of reach costs the window that signal, and is not a reason to serve no
    # window at all.
    an_unreachable_grafana = create_autospec(FetchFromGrafana)
    an_unreachable_grafana.side_effect = AlertRuleUnreadable("dont-care")

    Scenario() \
        .when(
            lambda: the_series_the_rule_watches(
                SOME_RULE, fetch=cast(FetchFromGrafana, an_unreachable_grafana)
            )
        ) \
        .then(_no_series_is_followed())


@pytest.mark.unit
def test_a_rule_whose_evaluation_measured_nothing_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A rule whose query is failing is the alerting stack's problem, not the
    # incident's - and this is the one place that sees its health.
    Scenario() \
        .when(
            attempting(lambda: the_evaluation_of(
                SOME_RULE, fetch=a_grafana_holding(state=INACTIVE, health=ERRORED)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, "alerting_platform.grafana", logging.WARNING,
                                  "alert rule unhealthy",
                                  values={"rule": SOME_RULE, "health": ERRORED})
        )


@pytest.mark.unit
def test_a_rule_grafana_will_not_define_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Answered as no series, which the window survives - and which loses why.
    an_unreachable_grafana = create_autospec(FetchFromGrafana)
    an_unreachable_grafana.side_effect = AlertRuleUnreadable("dont-care")

    Scenario() \
        .when(
            lambda: the_series_the_rule_watches(
                SOME_RULE, fetch=cast(FetchFromGrafana, an_unreachable_grafana)
            )
        ) \
        .then(
            one_record_was_logged(caplog, "alerting_platform.grafana", logging.WARNING,
                                  "alert rule definition could not be read",
                                  values={"rule": SOME_RULE},
                                  failure=AlertRuleUnreadable)
        )


@pytest.mark.unit
def test_an_answer_that_is_not_json_is_said_to_be_none() -> None:
    # Grafana was reached, or whatever stands before it was. The parser's words
    # alone say nothing of either.
    a_get_answering_a_page = create_autospec(httpx2.get)
    a_get_answering_a_page.return_value = httpx2.Response(
        200, text="<html>Bad Gateway</html>", request=a_request()
    )

    Scenario() \
        .when(
            attempting(lambda: fetch_from_grafana(
                DONT_CARE_PATH, a_settings(), get=a_get_answering_a_page
            ))
        ) \
        .then(the_error_mentioned(
            f"could not read [{SOME_BASE_URL}{DONT_CARE_PATH}]: "
            f"its answer is not JSON: JSONDecodeError: "
        ))


@pytest.mark.unit
def test_an_evaluation_at_no_moment_is_said_with_the_type_of_what_failed() -> None:
    Scenario() \
        .when(
            attempting(lambda: the_evaluation_of(
                SOME_RULE, fetch=a_grafana_holding(evaluated="the day before yesterday")
            ))
        ) \
        .then(all_of(
            an_error_was_raised(AlertRuleUnreadable),
            the_error_mentioned(
                f"Grafana's answers for rule [{SOME_RULE}] could not be read: ValueError: "
            )
        ))


@pytest.mark.unit
def test_an_answer_out_of_shape_is_logged_without_what_it_held() -> None:
    # A failure is logged with everything that caused it, the model's refusal
    # among it - and that quotes the whole answer a field was missing from.
    Scenario() \
        .when(
            attempting(lambda: the_evaluation_of(
                SOME_RULE, fetch=a_grafana_holding(missing=FOLDER_UID)
            ))
        ) \
        .then(all_of(
            an_error_was_raised(AlertRuleUnreadable),
            _its_logged_chain_left_out(SOME_GROUP)
        ))


def _its_logged_chain_left_out(held: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        logged = "".join(traceback.format_exception(error)) if error is not None else ""

        if held in logged:
            raise AssertionError(f"Expected the logged failure to leave out [{held}], got {logged}")

        return True

    return assertion


def a_settings(token: str = "") -> GrafanaSettings:
    return as_handed(GrafanaSettings)(grafana_base_url=SOME_BASE_URL, grafana_auth_token=token)


def a_request() -> httpx2.Request:
    return httpx2.Request("GET", "http://grafana.invalid/api")


def an_answering_get() -> Any:
    get = create_autospec(httpx2.get)
    get.return_value = httpx2.Response(200, json={}, request=a_request())

    return get


def _a_get_answering_as(grafana: FetchFromGrafana) -> Any:
    """An HTTP client answering each URL under `SOME_BASE_URL` as `grafana`
    answers its path - so the adapter is driven through the requests it makes."""
    def answer(url: str, **_: Any) -> httpx2.Response:
        return httpx2.Response(200, json=grafana(url.removeprefix(SOME_BASE_URL)),
                               request=a_request())

    get = create_autospec(httpx2.get)
    get.side_effect = answer

    return get


def a_grafana_holding(state: str | None = INACTIVE,
                      ranges_seconds: tuple[int, ...] = (60,),
                      interval_seconds: int = 60,
                      keep_firing_for: str | None = "0s",
                      pending: str | None = "0s",
                      health: str = HEALTHY,
                      evaluated: str = SOME_EVALUATION_AS_SERVED,
                      others_firing: tuple[str, ...] = (),
                      missing: str | None = None,
                      steps: tuple[dict[str, Any], ...] | None = None,
                      condition: str | None = None,
                      linked_to: tuple[str, str] | None = None,
                      dashboard: dict[str, Any] | None = None) -> FetchFromGrafana:
    """A Grafana answering the three reads for `SOME_RULE`, in its own shapes.

    Each answer is served at its own path alone, the group's at the folder and
    group the definition names - so a read asked anywhere else fails the test
    that made it rather than finding an answer meant for another.

    `evaluated` is when every rule listed was last evaluated, as Grafana says it.

    `others_firing` are rules listed, firing, in a group ahead of this one's;
    `missing` is a field dropped from whichever answer carries it. `steps` and
    `condition` are a definition's own, in place of the ranged steps, for a
    rule whose series is followed.

    `linked_to` is the dashboard and panel the rule's annotations name, and
    `dashboard` what Grafana answers for that dashboard - none, and asking for
    it is answered as Grafana out of reach answers.
    """
    definition: dict[str, Any] = {
        FOLDER_UID: SOME_FOLDER,
        RULE_GROUP: SOME_GROUP,
        DATA: list(steps) if steps is not None else [
            *(
                {"refId": f"Q{index}", RELATIVE_TIME_RANGE: {FROM: seconds, "to": 0}}
                for index, seconds in enumerate(ranges_seconds)
            ),
            # A step naming no range.
            {"refId": "THRESHOLD"}
        ]
    }
    if condition is not None:
        definition[CONDITION] = condition
    if keep_firing_for is not None:
        definition[KEEP_FIRING_FOR] = keep_firing_for
    if pending is not None:
        definition[FOR] = pending
    if linked_to is not None:
        definition[ANNOTATIONS] = {DASHBOARD_UID_ANNOTATION: linked_to[0],
                                   PANEL_ID_ANNOTATION: linked_to[1]}
    group: dict[str, Any] = {INTERVAL: interval_seconds}
    own: list[dict[str, Any]] = (
        []
        if state is None
        else [{
            UID: SOME_RULE,
            STATE: state,
            HEALTH: health,
            LAST_EVALUATION: evaluated
        }]
    )
    others = [{
        UID: other,
        STATE: FIRING,
        HEALTH: HEALTHY,
        LAST_EVALUATION: evaluated
    } for other in others_firing]
    rules = {DATA: {GROUPS: [{RULES: others}, {RULES: own}]}}

    if missing is not None:
        for body in (definition, group, *own):
            body.pop(missing, None)

    answers = {
        RULE_DEFINITION_PATH.format(rule=SOME_RULE): definition,
        RULE_GROUP_PATH.format(folder=SOME_FOLDER, group=SOME_GROUP): group,
        RULE_STATE_PATH.format(rule=SOME_RULE): rules
    }

    if linked_to is not None and dashboard is not None:
        answers[DASHBOARD_PATH.format(uid=linked_to[0])] = dashboard

    def answer(path: str) -> dict[str, Any]:
        if linked_to is not None and path == DASHBOARD_PATH.format(uid=linked_to[0]) \
                and dashboard is None:
            raise AlertRuleUnreadable(f"could not read [{path}]: 404")

        if path not in answers:
            raise AssertionError(f"Grafana was asked for [{path}], which it does not serve.")

        return answers[path]

    fetch = create_autospec(FetchFromGrafana)
    fetch.side_effect = answer

    return cast(FetchFromGrafana, fetch)


def a_dashboard(*panels: dict[str, Any]) -> dict[str, Any]:
    """A dashboard as Grafana's dashboards API answers one: wrapped."""
    return {DASHBOARD: {UID: SOME_DASHBOARD, PANELS: list(panels)}, "meta": {}}


def a_panel(panel_id: int, unit: str | None) -> dict[str, Any]:
    """A panel, its id a number as Grafana writes one, its unit in its
    field defaults where it has one."""
    defaults: dict[str, Any] = {UNIT: unit} if unit is not None else {}

    return {ID: panel_id, TYPE: "timeseries", FIELD_CONFIG: {DEFAULTS: defaults, "overrides": []}}


def a_row(*panels: dict[str, Any]) -> dict[str, Any]:
    """A collapsed row, holding its panels."""
    return {ID: 99, TYPE: "row", "collapsed": True, PANELS: list(panels)}


def _a_series_read_with(query: str) -> tuple[dict[str, Any], ...]:
    return (a_query("A", query), a_reduce("B", of="A"), a_threshold("C", of="B", evaluator=GT))


def _a_series_read_with_an_expression(expr: object) -> tuple[dict[str, Any], ...]:
    """The shape `_a_series_read_with` builds, its query step's expression
    whatever Grafana answered - text or not."""
    return (a_query("A", expr), a_reduce("B", of="A"), a_threshold("C", of="B", evaluator=GT))


def a_grafana_defining(*data: dict[str, Any], condition: str) -> FetchFromGrafana:
    """A Grafana answering `SOME_RULE`'s definition, with these steps and this
    condition, and nothing else."""
    definition = {CONDITION: condition, DATA: list(data)}

    def answer(path: str) -> dict[str, Any]:
        if path != RULE_DEFINITION_PATH.format(rule=SOME_RULE):
            raise AssertionError(f"Grafana was asked for [{path}], which it does not serve.")

        return definition

    fetch = create_autospec(FetchFromGrafana)
    fetch.side_effect = answer

    return cast(FetchFromGrafana, fetch)


def a_query(ref_id: str, expr: object) -> dict[str, Any]:
    """A data query against Prometheus, as a rule's definition carries one -
    its expression whatever Grafana answered, text or not, and none where
    `expr` is `None`."""
    model: dict[str, Any] = {REF_ID: ref_id}

    if expr is not None:
        model[EXPR] = expr

    return {REF_ID: ref_id, DATASOURCE_UID: "some-prometheus", MODEL: model}


def a_reduce(ref_id: str, of: str) -> dict[str, Any]:
    return an_expression(ref_id, {TYPE: REDUCE, EXPRESSION: of, "reducer": "mean"})


def a_math(ref_id: str, expression: str) -> dict[str, Any]:
    return an_expression(ref_id, {TYPE: A_MATH_STEP, EXPRESSION: expression})


def a_threshold(ref_id: str, of: str, evaluator: str, at: object = 0.8) -> dict[str, Any]:
    return an_expression(ref_id, {
        TYPE: THRESHOLD,
        EXPRESSION: of,
        CONDITIONS: [{EVALUATOR: {TYPE: evaluator, PARAMS: [at]}}]
    })


def a_classic_condition(ref_id: str, of: str, evaluator: str) -> dict[str, Any]:
    return an_expression(ref_id, {
        TYPE: CLASSIC_CONDITIONS,
        CONDITIONS: [{
            EVALUATOR: {TYPE: evaluator, PARAMS: [0.8]},
            QUERY: {PARAMS: [of]},
            "reducer": {TYPE: "avg"}
        }]
    })


def an_expression(ref_id: str, model: dict[str, Any]) -> dict[str, Any]:
    """A server-side expression step - the datasource Grafana names every
    expression by."""
    return {
        REF_ID: ref_id,
        DATASOURCE_UID: EXPRESSION_DATASOURCE,
        MODEL: {REF_ID: ref_id, **model}
    }


def _the_series_is(query: str,
                   worse_when: WorseWhen,
                   line: RuleLine) -> Assertion[RuleSeries | None]:
    def assertion(followed: RuleSeries | None) -> bool:
        if followed != RuleSeries(query=SeriesQuery(query), worse_when=worse_when, line=line):
            raise AssertionError(
                f"Expected the rule to be followed to [{query}], worse "
                f"[{worse_when}] of [{line}], and it was followed to [{followed}]."
            )

        return True

    return assertion


def _no_series_is_followed() -> Assertion[RuleSeries | None]:
    def assertion(followed: RuleSeries | None) -> bool:
        if followed is not None:
            raise AssertionError(
                f"Expected no series Argus could follow, and the rule was "
                f"followed to [{followed}]."
            )

        return True

    return assertion


def _it_reads_normal(*, expected: bool) -> Assertion[RuleEvaluation]:
    def assertion(standing: RuleEvaluation) -> bool:
        if standing.is_normal is not expected:
            raise AssertionError(
                f"Expected the rule to read normal [{expected}], got "
                f"[{standing.is_normal}]."
            )

        return True

    return assertion


def _it_was_evaluated_at(expected: datetime) -> Assertion[RuleEvaluation]:
    def assertion(standing: RuleEvaluation) -> bool:
        if standing.evaluated_at != expected:
            raise AssertionError(
                f"Expected the rule's last evaluation [{expected}], got "
                f"[{standing.evaluated_at}]."
            )

        return True

    return assertion


def _it_looks_back_seconds(expected: int) -> Assertion[RuleEvaluation]:
    def assertion(standing: RuleEvaluation) -> bool:
        if standing.range_seconds != expected:
            raise AssertionError(
                f"Expected the rule to look back [{expected}]s, got "
                f"[{standing.range_seconds}]s."
            )

        return True

    return assertion


def _it_is_evaluated_every(expected: int) -> Assertion[RuleEvaluation]:
    def assertion(standing: RuleEvaluation) -> bool:
        if standing.interval_seconds != expected:
            raise AssertionError(
                f"Expected the rule to be evaluated every [{expected}]s, got "
                f"[{standing.interval_seconds}]s."
            )

        return True

    return assertion


def _it_keeps_firing_for(expected: timedelta) -> Assertion[RuleEvaluation]:
    def assertion(standing: RuleEvaluation) -> bool:
        if standing.keep_firing_for_seconds != expected.total_seconds():
            raise AssertionError(
                f"Expected the rule to keep firing for [{expected.total_seconds():.0f}]s, "
                f"got [{standing.keep_firing_for_seconds}]s."
            )

        return True

    return assertion


def _it_waits_before_firing(expected: timedelta) -> Assertion[RuleEvaluation]:
    def assertion(standing: RuleEvaluation) -> bool:
        if standing.pending_seconds != expected.total_seconds():
            raise AssertionError(
                f"Expected the rule to wait [{expected.total_seconds():.0f}]s before "
                f"firing, got [{standing.pending_seconds}]s."
            )

        return True

    return assertion


def _it_watches(expected: str | None) -> Assertion[RuleEvaluation]:
    def assertion(standing: RuleEvaluation) -> bool:
        watched = standing.series.query if standing.series is not None else None

        if watched != expected:
            raise AssertionError(
                f"Expected the rule to watch the series [{expected}], got [{watched}]."
            )

        return True

    return assertion


def _its_series_is_in(expected: Unit | None) -> Assertion[RuleEvaluation]:
    def assertion(standing: RuleEvaluation) -> bool:
        if standing.series_unit != expected:
            raise AssertionError(
                f"Expected the rule's series to be in [{expected}], got "
                f"[{standing.series_unit}]."
            )

        return True

    return assertion


def _it_asked_with_the_credential(get: Any, expected: str | None) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        sent = get.call_args.kwargs.get("headers", {}).get(AUTHORIZATION_HEADER)

        if sent != expected:
            raise AssertionError(
                f"Expected the request to carry the credential [{expected}], got [{sent}]."
            )

        return True

    return assertion
