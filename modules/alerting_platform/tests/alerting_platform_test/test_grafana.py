"""What an alert rule says of a service, as Grafana answers it.

What Mitigation judges an action on a series alert by: whether the rule that
paged has stopped firing for the service, as of an evaluation it can date, and
how long the rule looks back - which is what says how long a recovery takes to
show in it.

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
from http import HTTPMethod
from typing import Any, cast
from unittest.mock import Mock, create_autospec

import httpx2
import pytest
from alerting_platform import AlertRuleUnreadable, RuleEvaluation
from alerting_platform.grafana import (
    ALERTS,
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
    LABELS,
    LAST_EVALUATION,
    LT,
    LTE,
    MILLISECONDS_UNIT,
    MISSING_SERIES_EVALS,
    MODEL,
    NO_DATA_IS_ALERTING,
    NO_DATA_IS_NORMAL,
    NO_DATA_STATE,
    PANEL_ID_ANNOTATION,
    PANELS,
    PARAMS,
    PERCENT_OF_ONE_UNIT,
    PERCENT_UNIT,
    QUERY,
    REDUCE,
    REF_ID,
    RELATIVE_TIME_RANGE,
    REQUEST_TIMEOUT_SECONDS,
    RULE_DEFINITION_PATH,
    RULE_GROUP,
    RULE_GROUP_PATH,
    RULE_STATE_PATH,
    RULES,
    SECONDS_UNIT,
    SERVICE_LABEL,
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
    the_error_left_out,
    the_error_mentioned,
    the_logged_error_left_out,
)
from argus_testkit.logs import one_record_was_logged
from argus_testkit.scenario import Scenario, attempting
from core import AUTHORIZATION_HEADER, BEARER_SCHEME
from evidence_contract import (
    RuleLine,
    RuleSeries,
    SeriesQuery,
    ServiceUnderRule,
    Unit,
    WorseWhen,
)
from http_applying import open_client
from pydantic import ValidationError

from alerting_platform_test.framework import (
    FIRING,
    NO_DATA,
    Answers,
    a_grafana_answering,
    a_grafana_nothing_reaches,
)

SOME_RULE = "some-rule"
SOME_OTHER_RULE = "some-other-rule"
SOME_SERVICE = "some-service"
SOME_OTHER_SERVICE = "some-other-service"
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

# When Grafana says a rule was evaluated where it was not since it was changed or
# paused, and the health it gives it.
NEVER = "0001-01-01T00:00:00Z"
NOT_KNOWN = "unknown"

# Grafana's words for an instance's state, spelled here and not taken from the
# adapter: the schema says only that it is a string, so what the adapter spells is
# held by nothing else. Those with a reason in brackets were put there by something
# other than a measurement, and a state kept from before one carries two.
NORMAL_INSTANCE = "Normal"
ALERTING_INSTANCE = "Alerting"
NORMAL_FOR_WANT_OF_DATA = "Normal (NoData)"
ALERTING_FOR_WANT_OF_DATA = "Alerting (NoData)"
PENDING_FOR_WANT_OF_DATA = "Pending (NoData)"
RECOVERING_FOR_WANT_OF_DATA = "Recovering (NoData)"
NOT_NORMAL_INSTANCES = ("Alerting", "Pending", "Recovering")
INSTANCES_THAT_MEASURED_NOTHING = ("Normal (Error)", "Normal (MissingSeries)", "Normal (Paused)",
                                   "Normal (NoData, KeepLast)", "Normal (Error, KeepLast)",
                                   "Alerting (Error)", "Alerting (NoData, KeepLast)",
                                   "Alerting (Error, KeepLast)", "Pending (Error)",
                                   "Pending (NoData, KeepLast)", "Pending (Error, KeepLast)",
                                   "Recovering (Error)", "Recovering (Error, KeepLast)",
                                   "NoData", "Error", "a word Grafana may add")

# And for what a rule does where its query finds nothing: the two choices that say
# nothing of the service then, where the adapter names the two that do.
NO_DATA_IS_NO_DATA = "NoData"
NO_DATA_KEEPS_THE_LAST = "KeepLast"

HOWEVER_NO_DATA_IS_READ = pytest.mark.parametrize("no_data_state", [
    pytest.param(NO_DATA_IS_NO_DATA, id="no data is no data"),
    pytest.param(NO_DATA_KEEPS_THE_LAST, id="no data keeps the last"),
    pytest.param(NO_DATA_IS_NORMAL, id="no data is normal"),
    pytest.param(NO_DATA_IS_ALERTING, id="no data is alerting")
])

# Grafana's words for an expression step and a threshold's evaluator that Argus
# does not follow, and so never names.
A_MATH_STEP = "math"
A_RANGE_EVALUATOR = "outside_range"

# What a proxy in front of Grafana serves where Grafana is not there to.
A_PAGE = "<html>Bad Gateway</html>"


@pytest.mark.unit
def test_a_firing_rule_is_not_normal_as_of_its_last_evaluation() -> None:
    Scenario() \
        .when(
            lambda: the_evaluation_of(
                SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(state=FIRING)
            )
        ) \
        .then(all_of(
            _the_service_is(ServiceUnderRule.NOT_NORMAL),
            _it_was_evaluated_at(SOME_EVALUATION)
        ))


@pytest.mark.unit
def test_an_evaluation_said_with_no_zone_is_read_as_utc() -> None:
    # A caller compares it with the moment an action was made, which has a zone -
    # and a moment that has none cannot be compared with one that does.
    with_no_zone = SOME_EVALUATION_AS_SERVED.removesuffix("Z")

    Scenario() \
        .when(
            lambda: the_evaluation_of(
                SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(evaluated=with_no_zone)
            )
        ) \
        .then(_it_was_evaluated_at(SOME_EVALUATION))


@pytest.mark.unit
def test_an_inactive_rule_is_normal() -> None:
    Scenario() \
        .when(
            lambda: the_evaluation_of(
                SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(state=INACTIVE)
            )
        ) \
        .then(_the_service_is(ServiceUnderRule.NORMAL))


@pytest.mark.unit
def test_a_pending_rule_is_not_normal() -> None:
    # Its condition holds and has not held long enough to fire. That is not a
    # rule that has stopped firing, which is the only thing "normal" may mean.
    Scenario() \
        .when(
            lambda: the_evaluation_of(
                SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(state=PENDING)
            )
        ) \
        .then(_the_service_is(ServiceUnderRule.NOT_NORMAL))


@pytest.mark.unit
@HOWEVER_NO_DATA_IS_READ
@pytest.mark.parametrize(("other_state", "state"), [
    pytest.param(ALERTING_INSTANCE, FIRING, id="another-firing"),
    pytest.param(NORMAL_INSTANCE, INACTIVE, id="another-normal")
])
def test_a_service_whose_own_instance_is_normal_is_normal_whatever_another_s_is(
    other_state: str, state: str, no_data_state: str
) -> None:
    # One rule can watch several services, and is firing while any of them is. Read
    # as the rule's state, a change that brought this one back would be put back.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                state=state, no_data_state=no_data_state,
                instances=(an_instance(SOME_OTHER_SERVICE, other_state),
                           an_instance(SOME_SERVICE, NORMAL_INSTANCE))))
        ) \
        .then(_the_service_is(ServiceUnderRule.NORMAL))


@pytest.mark.unit
@HOWEVER_NO_DATA_IS_READ
@pytest.mark.parametrize("instance_state", NOT_NORMAL_INSTANCES)
def test_a_service_whose_instance_still_fires_or_waits_to_is_not_normal(
    instance_state: str, no_data_state: str
) -> None:
    # As it was measured: what the rule calls no data is not asked.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                state=FIRING, no_data_state=no_data_state,
                instances=(an_instance(SOME_OTHER_SERVICE, NORMAL_INSTANCE),
                           an_instance(SOME_SERVICE, instance_state))))
        ) \
        .then(_the_service_is(ServiceUnderRule.NOT_NORMAL))


@pytest.mark.unit
@HOWEVER_NO_DATA_IS_READ
@pytest.mark.parametrize("instance_state", INSTANCES_THAT_MEASURED_NOTHING)
def test_a_service_whose_instance_was_not_measured_is_neither_normal_nor_not(
    instance_state: str, no_data_state: str
) -> None:
    # A state with a reason of its own is Grafana's word for what it did, not for
    # what it found. Read as normal it would confirm whatever was just done, and one
    # kept firing through an evaluation that failed would put back what worked.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                no_data_state=no_data_state,
                instances=(an_instance(SOME_SERVICE, instance_state),)))
        ) \
        .then(all_of(
            _nothing_was_measured_because(f"[{SOME_SERVICE}] is [{instance_state}]"),
            _it_was_evaluated_at(SOME_EVALUATION)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("no_data_state", "instance_state", "service_is"), [
    pytest.param(NO_DATA_IS_NORMAL, NORMAL_FOR_WANT_OF_DATA,
                 ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA, id="normal"),
    pytest.param(NO_DATA_IS_NORMAL, RECOVERING_FOR_WANT_OF_DATA, ServiceUnderRule.NOT_NORMAL,
                 id="normal-and-still-held-firing"),
    pytest.param(NO_DATA_IS_NORMAL, ALERTING_FOR_WANT_OF_DATA, ServiceUnderRule.NOT_NORMAL,
                 id="normal-and-firing-all-the-same"),
    pytest.param(NO_DATA_IS_ALERTING, ALERTING_FOR_WANT_OF_DATA, ServiceUnderRule.NOT_NORMAL,
                 id="alerting"),
    pytest.param(NO_DATA_IS_ALERTING, PENDING_FOR_WANT_OF_DATA, ServiceUnderRule.NOT_NORMAL,
                 id="alerting-and-not-yet-firing"),
    pytest.param(NO_DATA_IS_NO_DATA, PENDING_FOR_WANT_OF_DATA, ServiceUnderRule.NOT_MEASURED,
                 id="no-data"),
    pytest.param(NO_DATA_IS_NO_DATA, NORMAL_FOR_WANT_OF_DATA, ServiceUnderRule.NOT_MEASURED,
                 id="no-data-in-a-normal-state"),
    pytest.param(NO_DATA_KEEPS_THE_LAST, ALERTING_FOR_WANT_OF_DATA,
                 ServiceUnderRule.NOT_MEASURED, id="the-last-state"),
    pytest.param(None, NORMAL_FOR_WANT_OF_DATA, ServiceUnderRule.NOT_MEASURED,
                 id="nothing-the-definition-says")
])
def test_an_instance_that_found_no_data_says_what_the_rule_calls_no_data(
    no_data_state: str | None, instance_state: str, service_is: ServiceUnderRule
) -> None:
    # Whoever wrote the rule said what finding nothing means: one that counts errors
    # finds none once they stop, and one that watches a heartbeat fires for want of it.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                no_data_state=no_data_state,
                instances=(an_instance(SOME_SERVICE, instance_state),)))
        ) \
        .then(_the_service_is(service_is))


@pytest.mark.unit
@pytest.mark.parametrize(("no_data_state", "service_is"), [
    pytest.param(NO_DATA_IS_NORMAL, ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                 id="no data is normal"),
    pytest.param(NO_DATA_IS_ALERTING, ServiceUnderRule.NOT_MEASURED, id="no data is alerting"),
    pytest.param(NO_DATA_IS_NO_DATA, ServiceUnderRule.NOT_MEASURED, id="no data is no data"),
    pytest.param(NO_DATA_KEEPS_THE_LAST, ServiceUnderRule.NOT_MEASURED,
                 id="no data keeps the last"),
    pytest.param(None, ServiceUnderRule.NOT_MEASURED, id="the definition does not say")
])
@pytest.mark.parametrize("instances", [
    pytest.param(((SOME_OTHER_SERVICE, NORMAL_INSTANCE),), id="only-another-normal"),
    pytest.param(((SOME_OTHER_SERVICE, ALERTING_INSTANCE),), id="only-another-firing"),
    pytest.param(((SOME_OTHER_SERVICE, NORMAL_INSTANCE), (None, NORMAL_INSTANCE)),
                 id="another-and-one-naming-none"),
    pytest.param(((None, NORMAL_INSTANCE),), id="only-one-naming-none-normal"),
    pytest.param(((None, ALERTING_INSTANCE),), id="only-one-naming-none-firing")
])
def test_a_service_with_no_instance_among_others_is_normal_only_where_the_rule_calls_that_normal(
    instances: tuple[tuple[str | None, str], ...], no_data_state: str | None,
    service_is: ServiceUnderRule
) -> None:
    # Grafana drops the instance of a series that stopped arriving, so its absence is
    # that rule finding no data for it. A rule told to fire then has not: it would have
    # an instance firing.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                no_data_state=no_data_state,
                instances=tuple(an_instance(service, state) for service, state in instances)))
        ) \
        .then(_the_service_is(service_is))


@pytest.mark.unit
@pytest.mark.parametrize("its_own", [
    pytest.param(NORMAL_INSTANCE, id="ours-left-normal"),
    pytest.param(ALERTING_INSTANCE, id="ours-left-firing"),
    pytest.param(None, id="ours-gone")
])
@pytest.mark.parametrize(("no_data_state", "of_the_whole", "service_is"), [
    pytest.param(NO_DATA_IS_NO_DATA, PENDING_FOR_WANT_OF_DATA, ServiceUnderRule.NOT_MEASURED,
                 id="no-data-waiting-to-be-said"),
    pytest.param(NO_DATA_IS_NO_DATA, "NoData", ServiceUnderRule.NOT_MEASURED, id="no-data"),
    pytest.param(NO_DATA_IS_NORMAL, NORMAL_FOR_WANT_OF_DATA,
                 ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA, id="no-data-called-normal"),
    pytest.param(NO_DATA_IS_ALERTING, ALERTING_FOR_WANT_OF_DATA, ServiceUnderRule.NOT_NORMAL,
                 id="no-data-called-alerting"),
    pytest.param(NO_DATA_KEEPS_THE_LAST, "Normal (NoData, KeepLast)",
                 ServiceUnderRule.NOT_MEASURED, id="no-data-keeping-the-last"),
    pytest.param(NO_DATA_IS_NORMAL, "Error", ServiceUnderRule.NOT_MEASURED, id="failed"),
    pytest.param(NO_DATA_IS_NORMAL, "Alerting (Error)", ServiceUnderRule.NOT_MEASURED,
                 id="failed-and-told-to-fire"),
    pytest.param(NO_DATA_IS_NORMAL, "Normal (Error, KeepLast)", ServiceUnderRule.NOT_MEASURED,
                 id="failed-keeping-the-last")
])
def test_an_evaluation_that_failed_or_found_no_data_as_a_whole_answers_for_every_service(
    its_own: str | None, no_data_state: str, of_the_whole: str, service_is: ServiceUnderRule
) -> None:
    # Grafana says it as one instance that names no service, and leaves the services'
    # own as they were: read first, they would answer from before.
    its_own_still_listed = () if its_own is None else (an_instance(SOME_SERVICE, its_own),)

    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                no_data_state=no_data_state,
                instances=(*its_own_still_listed, an_instance(None, of_the_whole))))
        ) \
        .then(_the_service_is(service_is))


@pytest.mark.unit
def test_an_evaluation_that_failed_as_a_whole_is_said_to_be_why() -> None:
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                health=ERRORED,
                instances=(an_instance(SOME_SERVICE, ALERTING_INSTANCE),
                           an_instance(None, "Error"))))
        ) \
        .then(_nothing_was_measured_because("last evaluation as a whole is [Error]"))


@pytest.mark.unit
@HOWEVER_NO_DATA_IS_READ
@pytest.mark.parametrize(("its_own", "service_is"), [
    pytest.param(NORMAL_INSTANCE, ServiceUnderRule.NORMAL, id="normal"),
    pytest.param(ALERTING_INSTANCE, ServiceUnderRule.NOT_NORMAL, id="firing")
])
@pytest.mark.parametrize(("others", "health"), [
    pytest.param(((SOME_OTHER_SERVICE, "NoData"),), NO_DATA, id="another-with-no-data"),
    pytest.param(((SOME_OTHER_SERVICE, "Error"),), ERRORED, id="another-that-failed"),
    pytest.param(((None, ALERTING_INSTANCE),), HEALTHY, id="one-naming-none-firing"),
    pytest.param(((SOME_OTHER_SERVICE, ALERTING_INSTANCE), (None, NORMAL_INSTANCE)), HEALTHY,
                 id="another-firing-and-one-naming-none")
])
def test_a_service_s_own_instance_answers_beside_what_is_not_the_whole_evaluation_s(
    others: tuple[tuple[str | None, str], ...], health: str, its_own: str,
    service_is: ServiceUnderRule, no_data_state: str
) -> None:
    # The rule's health is worked out from every instance: another service's missing
    # data would make this one's measurement no measurement.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                state=FIRING, health=health, no_data_state=no_data_state,
                instances=(*(an_instance(service, its_state) for service, its_state in others),
                           an_instance(SOME_SERVICE, its_own))))
        ) \
        .then(_the_service_is(service_is))


@pytest.mark.unit
@HOWEVER_NO_DATA_IS_READ
@pytest.mark.parametrize("health", [HEALTHY, NOT_KNOWN])
def test_a_rule_not_evaluated_since_it_was_changed_was_not_measured(
    health: str, no_data_state: str
) -> None:
    # Grafana lists it inactive, with no instance and its language's zero time. Read by
    # its own state it would be a rule that stopped firing.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                state=INACTIVE, health=health, evaluated=NEVER, no_data_state=no_data_state))
        ) \
        .then(_nothing_was_measured_because("not evaluated since it was last changed or paused"))


@pytest.mark.unit
def test_a_service_with_no_instance_among_others_is_said_to_have_none() -> None:
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                instances=(an_instance(SOME_OTHER_SERVICE, NORMAL_INSTANCE),)))
        ) \
        .then(_nothing_was_measured_because(f"no instance for service [{SOME_SERVICE}]"))


@pytest.mark.unit
@pytest.mark.parametrize(("another_state", "service_is"), [
    pytest.param(NORMAL_INSTANCE, ServiceUnderRule.NORMAL, id="normal"),
    pytest.param(NORMAL_FOR_WANT_OF_DATA, ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                 id="normal-for-want-of-data"),
    pytest.param("NoData", ServiceUnderRule.NOT_MEASURED, id="not-measured"),
    pytest.param(ALERTING_INSTANCE, ServiceUnderRule.NOT_NORMAL, id="firing")
])
def test_a_service_of_several_instances_is_normal_only_where_every_one_is(
    another_state: str, service_is: ServiceUnderRule
) -> None:
    # A rule grouped by route has an instance for each route of the service. One
    # firing says so whatever another could not be measured as.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                no_data_state=NO_DATA_IS_NORMAL,
                instances=(an_instance(SOME_SERVICE, NORMAL_INSTANCE),
                           an_instance(SOME_SERVICE, another_state))))
        ) \
        .then(_the_service_is(service_is))


@pytest.mark.unit
@pytest.mark.parametrize(("another_state", "service_is"), [
    pytest.param(ALERTING_INSTANCE, ServiceUnderRule.NOT_NORMAL, id="a-firing-one"),
    pytest.param(NORMAL_FOR_WANT_OF_DATA, ServiceUnderRule.NOT_MEASURED,
                 id="not-one-with-no-data")
])
def test_what_outweighs_an_instance_that_was_not_measured(
    another_state: str, service_is: ServiceUnderRule
) -> None:
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                state=FIRING, no_data_state=NO_DATA_IS_NORMAL,
                instances=(an_instance(SOME_SERVICE, "Error"),
                           an_instance(SOME_SERVICE, another_state))))
        ) \
        .then(_the_service_is(service_is))


@pytest.mark.unit
@HOWEVER_NO_DATA_IS_READ
@pytest.mark.parametrize(("state", "service_is"), [
    pytest.param(INACTIVE, ServiceUnderRule.NORMAL, id="inactive"),
    pytest.param(FIRING, ServiceUnderRule.NOT_NORMAL, id="firing")
])
@pytest.mark.parametrize("instances", [
    pytest.param(None, id="alerts-null"),
    pytest.param((), id="no-instances")
])
def test_a_rule_that_lists_no_instance_is_read_by_its_own_state(
    instances: tuple[object, ...] | None, state: str, service_is: ServiceUnderRule,
    no_data_state: str
) -> None:
    # What answers for one rule and one service lists none, and says the rule's alone.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                state=state, no_data_state=no_data_state, instances=instances))
        ) \
        .then(_the_service_is(service_is))


@pytest.mark.unit
def test_the_state_read_is_the_rules_own_among_the_others_grafana_lists() -> None:
    # The rules API answers in groups, and another rule listed first - firing,
    # while this one is not - is somebody else's incident.
    Scenario() \
        .when(
            lambda: the_evaluation_of(
                SOME_RULE, service=SOME_SERVICE,
                fetch=a_grafana_holding(state=INACTIVE, others_firing=(SOME_OTHER_RULE,))
            )
        ) \
        .then(_the_service_is(ServiceUnderRule.NORMAL))


@pytest.mark.unit
def test_how_far_back_the_rule_looks_is_its_widest_query_range() -> None:
    # A rule built of several queries looks back as far as the widest of them,
    # and that is how long a recovery takes to show in it.
    narrow, wide = 120, 600

    Scenario() \
        .when(
            lambda: the_evaluation_of(
                SOME_RULE, service=SOME_SERVICE,
                fetch=a_grafana_holding(ranges_seconds=(narrow, wide))
            )
        ) \
        .then(_it_looks_back_seconds(wide))


@pytest.mark.unit
def test_a_rule_with_no_ranged_query_looks_back_nothing() -> None:
    # A step that names no range adds nothing to how far back the rule looks.
    Scenario() \
        .when(
            lambda: the_evaluation_of(
                SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(ranges_seconds=())
            )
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
                SOME_RULE, service=SOME_SERVICE,
                fetch=a_grafana_holding(interval_seconds=some_interval_seconds)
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
                SOME_RULE, service=SOME_SERVICE,
                fetch=a_grafana_holding(keep_firing_for=keep_firing_for)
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
            lambda: the_evaluation_of(
                SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(pending=pending)
            )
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
        .when(attempting(lambda: the_evaluation_of(
            SOME_RULE, service=SOME_SERVICE, fetch=a_rule
        ))) \
        .then(all_of(
            an_error_was_raised(AlertRuleUnreadable),
            the_error_mentioned(SOME_RULE),
            the_error_mentioned(f"[{field}] is [{duration}]")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("defining", "evaluations"), [
    pytest.param({}, 1, id="not said"),
    pytest.param({MISSING_SERIES_EVALS: None}, 1, id="null"),
    pytest.param({MISSING_SERIES_EVALS: 0}, 1, id="nought"),
    pytest.param({MISSING_SERIES_EVALS: 1}, 0, id="dropped at the first without it"),
    pytest.param({MISSING_SERIES_EVALS: 5}, 4, id="dropped at the fifth without it")
])
@pytest.mark.parametrize("interval_seconds", [60, 30])
def test_a_service_gone_from_the_rule_s_query_is_held_over_until_grafana_drops_it(
    defining: dict[str, object], evaluations: int, interval_seconds: int
) -> None:
    # Grafana drops it at the second evaluation without it unless the rule says which,
    # and until then lists it exactly as it lists one just measured.
    Scenario() \
        .when(
            lambda: the_evaluation_of(
                SOME_RULE, service=SOME_SERVICE,
                fetch=a_grafana_holding(defining=defining, interval_seconds=interval_seconds)
            )
        ) \
        .then(_it_holds_over_for_seconds(evaluations * interval_seconds))


@pytest.mark.unit
def test_when_a_missing_service_is_dropped_said_as_no_number_refuses_the_rule() -> None:
    # Taken for a rule that does not say, a fix that worked could be put back early.
    no_number = "five"

    Scenario() \
        .when(attempting(lambda: the_evaluation_of(
            SOME_RULE, service=SOME_SERVICE,
            fetch=a_grafana_holding(defining={MISSING_SERIES_EVALS: no_number})
        ))) \
        .then(all_of(
            an_error_was_raised(AlertRuleUnreadable),
            the_error_mentioned(SOME_RULE),
            the_error_mentioned(MISSING_SERIES_EVALS)
        ))


@pytest.mark.unit
def test_the_rule_names_the_query_of_the_series_it_watches() -> None:
    # The postmortem names the series by it: the alert's words are the rule's
    # condition, and a series named by its condition is named by its threshold.
    # Followed as the metrics read follows it, so the query named is the one
    # the readings were read with.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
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
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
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
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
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
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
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
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                steps=_a_series_read_with(SOME_QUERY), condition="C"))
        ) \
        .then(_its_series_is_in(None))


@pytest.mark.unit
def test_a_linked_panel_that_names_no_unit_shows_its_series_in_none() -> None:
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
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
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                steps=_a_series_read_with(SOME_QUERY), condition="C",
                linked_to=(SOME_DASHBOARD, str(SOME_PANEL)),
                dashboard=None))
        ) \
        .then(all_of(_the_service_is(ServiceUnderRule.NORMAL), _its_series_is_in(None)))


@pytest.mark.unit
@pytest.mark.parametrize("unit", ["none", "short", "reqps"],
                         ids=["a-plain-number", "a-short-number", "a-unit-argus-cannot-say"])
def test_a_panel_showing_no_unit_argus_can_say_shows_its_series_in_none(unit: str) -> None:
    # Grafana's two plain-number formats are formats, not units: "850 none" is
    # no way to say a level. And a unit Argus has no word for is one it cannot
    # say a level in. Either way the metrics source is asked next.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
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
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                steps=_a_series_read_with(SOME_QUERY), condition="C",
                linked_to=(SOME_DASHBOARD, str(SOME_PANEL)),
                dashboard=dashboard))
        ) \
        .then(all_of(_the_service_is(ServiceUnderRule.NORMAL), _its_series_is_in(None)))


@pytest.mark.unit
def test_a_rule_whose_series_argus_cannot_follow_shows_no_unit() -> None:
    # No one series, so no unit of one - whatever the panel it names shows.
    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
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
                SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(state=None)
            ))
        ) \
        .then(an_error_was_raised(AlertRuleUnreadable))


@pytest.mark.unit
@pytest.mark.parametrize("health", [ERRORED, NO_DATA])
def test_a_rule_whose_evaluation_measured_nothing_says_that_and_how_it_reads(
    health: str
) -> None:
    # Grafana reports a rule whose query failed, or found no data, as inactive,
    # and says why only in its health. Read as normal, an evaluation that
    # measured nothing would confirm whatever was just done. The rule was read all
    # the same, and how it reads is asked for once its incident is over.
    some_pending = timedelta(minutes=5)
    some_interval_seconds = 60
    some_evaluation_it_is_dropped_at = 5

    Scenario() \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                state=INACTIVE, health=health, pending="5m",
                interval_seconds=some_interval_seconds,
                steps=_a_series_read_with(SOME_QUERY), condition="C",
                defining={MISSING_SERIES_EVALS: some_evaluation_it_is_dropped_at}))
        ) \
        .then(all_of(
            _nothing_was_measured_because(f"its health is [{health}]"),
            _it_waits_before_firing(some_pending),
            _it_holds_over_for_seconds(
                (some_evaluation_it_is_dropped_at - 1) * some_interval_seconds
            ),
            _it_watches(SOME_QUERY)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("instance", [
    pytest.param({LABELS: {SERVICE_LABEL: SOME_SERVICE}}, id="no state"),
    pytest.param("not an instance", id="not an object")
])
def test_an_instance_in_a_shape_not_read_is_unreadable(instance: object) -> None:
    # As any other part of the rule's state is: passed over, it might be the one
    # still firing.
    Scenario() \
        .when(
            attempting(lambda: the_evaluation_of(
                SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(instances=(instance,))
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
                SOME_RULE, service=SOME_SERVICE,
                fetch=a_grafana_holding(state=INACTIVE, missing=missing)
            ))
        ) \
        .then(an_error_was_raised(AlertRuleUnreadable))


@pytest.mark.unit
def test_grafana_answering_with_an_error_is_unreadable() -> None:
    Scenario() \
        .given(a_client := a_client_reaching(a_grafana_answering(500))) \
        .when(attempting(lambda: fetch_from_grafana(DONT_CARE_PATH, a_settings(), a_client))) \
        .then(all_of(
            an_error_was_raised(AlertRuleUnreadable),
            # And not in the HTTP library's sentence, which says the address again.
            the_error_mentioned(f"could not read [{SOME_BASE_URL}{DONT_CARE_PATH}]: "
                                f"Grafana answered 500 Internal Server Error"),
            the_error_left_out("for url")
        ))


@pytest.mark.unit
def test_grafana_out_of_reach_is_unreadable() -> None:
    Scenario() \
        .given(a_client := a_client_reaching(a_grafana_nothing_reaches())) \
        .when(attempting(lambda: fetch_from_grafana(DONT_CARE_PATH, a_settings(), a_client))) \
        .then(all_of(
            an_error_was_raised(AlertRuleUnreadable),
            the_error_mentioned(f"could not read [{SOME_BASE_URL}{DONT_CARE_PATH}]: "
                                f"connection refused")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("grafana", [
    pytest.param(a_grafana_nothing_reaches(), id="nobody-answers"),
    pytest.param(a_grafana_answering(200, A_PAGE), id="a-page"),
    pytest.param(a_grafana_answering(401), id="an-error-status")
])
def test_no_failure_says_the_password_in_grafana_s_address(grafana: Answers) -> None:
    some_password = "kuki-password"
    settings = as_handed(GrafanaSettings)(
        grafana_base_url=f"http://bobi:{some_password}@grafana.invalid", grafana_auth_token=""
    )

    Scenario() \
        .given(a_client := a_client_reaching(grafana)) \
        .when(attempting(lambda: fetch_from_grafana(DONT_CARE_PATH, settings, a_client))) \
        .then(all_of(
            an_error_was_raised(AlertRuleUnreadable),
            the_error_mentioned(f"[http://grafana.invalid{DONT_CARE_PATH}]"),
            the_error_left_out(some_password),
            the_logged_error_left_out(some_password)
        ))


@pytest.mark.unit
def test_an_answer_that_is_not_json_is_unreadable() -> None:
    # What a proxy in front of Grafana answers with when Grafana is not there to.
    Scenario() \
        .given(a_client := a_client_reaching(a_grafana_answering(200, A_PAGE))) \
        .when(attempting(lambda: fetch_from_grafana(DONT_CARE_PATH, a_settings(), a_client))) \
        .then(an_error_was_raised(AlertRuleUnreadable))


@pytest.mark.unit
def test_a_credential_is_sent_as_a_bearer_token() -> None:
    some_token = "some-grafana-token"

    Scenario() \
        .given(
            grafana := Mock(wraps=a_grafana_answering(200)),
            a_client := a_client_reaching(grafana)
        ) \
        .when(lambda: fetch_from_grafana(DONT_CARE_PATH, a_settings(some_token), a_client)) \
        .then(_it_was_asked_with_the_credential(grafana, f"{BEARER_SCHEME} {some_token}"))


@pytest.mark.unit
def test_no_credential_is_sent_where_none_is_configured() -> None:
    Scenario() \
        .given(
            grafana := Mock(wraps=a_grafana_answering(200)),
            a_client := a_client_reaching(grafana)
        ) \
        .when(lambda: fetch_from_grafana(DONT_CARE_PATH, a_settings(token=""), a_client)) \
        .then(_it_was_asked_with_the_credential(grafana, None))


@pytest.mark.unit
def test_every_request_to_grafana_is_a_read_under_its_own_address_and_bounded() -> None:
    # An incident waits on these answers, so none is waited for without end.
    Scenario() \
        .given(
            grafana := Mock(wraps=a_grafana_served_as(a_grafana_holding(state=FIRING))),
            alerting := Grafana(a_settings(), transport=httpx2.MockTransport(grafana))
        ) \
        .when(lambda: alerting.evaluation_of(SOME_RULE, service=SOME_SERVICE)) \
        .then(_every_request_was_a_bounded_read(grafana, within=REQUEST_TIMEOUT_SECONDS))


@pytest.mark.unit
def test_a_source_that_was_closed_asks_nothing_more() -> None:
    # Closed as the process that opened it ends, and its connections with it.
    grafana = Mock(wraps=a_grafana_served_as(a_grafana_holding(state=FIRING)))
    alerting = Grafana(a_settings(), transport=httpx2.MockTransport(grafana))
    alerting.close()

    Scenario() \
        .given(alerting) \
        .when(attempting(lambda: alerting.evaluation_of(SOME_RULE, service=SOME_SERVICE))) \
        .then(lambda dont_care: _nothing_was_asked(grafana))


@pytest.mark.unit
@pytest.mark.parametrize(("group", "in_the_address"), [
    pytest.param("sev #1", "sev%20%231", id="a-hash"),
    pytest.param("some / group", "some%20%2F%20group", id="a-slash"),
    pytest.param("some?group", "some%3Fgroup", id="a-question-mark"),
    pytest.param("100%25", "100%2525", id="what-looks-encoded-already")
])
def test_a_rule_s_group_is_asked_for_by_its_whole_name(group: str, in_the_address: str) -> None:
    # A group is named by whoever made it. Put in the address as it is, all after
    # a `#` is dropped and a `/` is another route, and the rule cannot be read.
    Scenario() \
        .given(
            fetch := a_grafana_holding(state=FIRING, group=group,
                                       group_in_the_address=in_the_address)
        ) \
        .when(
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=fetch)
        ) \
        .then(_the_service_is(ServiceUnderRule.NOT_NORMAL))


@pytest.mark.unit
def test_the_platform_says_where_a_rule_stands_as_the_grafana_it_was_given_answers() -> None:
    # The port's question, put to the Grafana the deployment named, over HTTP.
    Scenario() \
        .given(
            alerting := Grafana(a_settings(), transport=httpx2.MockTransport(
                a_grafana_served_as(a_grafana_holding(state=FIRING))
            ))
        ) \
        .when(lambda: alerting.evaluation_of(SOME_RULE, service=SOME_SERVICE)) \
        .then(_the_service_is(ServiceUnderRule.NOT_NORMAL))


@pytest.mark.unit
def test_the_platform_follows_a_rule_to_its_series_as_the_grafana_it_was_given_answers() -> None:
    Scenario() \
        .given(
            alerting := Grafana(a_settings(), transport=httpx2.MockTransport(
                a_grafana_served_as(a_grafana_defining(
                    a_query("A", SOME_QUERY),
                    a_reduce("B", of="A"),
                    a_threshold("C", of="B", evaluator=LT),
                    condition="C"
                ))
            ))
        ) \
        .when(lambda: alerting.series_of(SOME_RULE)) \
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
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                state=FIRING,
                steps=(a_query("A", SOME_QUERY),
                       a_reduce("B", of="A"),
                       {**a_threshold("C", of="B", evaluator=GT), MODEL: None}),
                condition="C"))
        ) \
        .then(_the_service_is(ServiceUnderRule.NOT_NORMAL))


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
            lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(
                state=FIRING,
                steps=(a_query("A", SOME_QUERY),
                       a_reduce("B", of="A"),
                       a_threshold("C", of="B", evaluator=GT,
                                   at=A_WHOLE_NUMBER_PAST_ANY_FLOAT)),
                condition="C"))
        ) \
        .then(_the_service_is(ServiceUnderRule.NOT_NORMAL))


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
            attempting(lambda: the_evaluation_of(SOME_RULE, service=SOME_SERVICE,
                                                     fetch=a_grafana_holding(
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
            lambda: the_evaluation_of(
                SOME_RULE, service=SOME_SERVICE,
                fetch=a_grafana_holding(state=INACTIVE, health=ERRORED)
            )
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
    Scenario() \
        .given(a_client := a_client_reaching(a_grafana_answering(200, A_PAGE))) \
        .when(attempting(lambda: fetch_from_grafana(DONT_CARE_PATH, a_settings(), a_client))) \
        .then(the_error_mentioned(
            f"could not read [{SOME_BASE_URL}{DONT_CARE_PATH}]: "
            f"its answer is not JSON: JSONDecodeError: "
        ))


@pytest.mark.unit
def test_an_evaluation_at_no_moment_is_said_with_the_type_of_what_failed() -> None:
    Scenario() \
        .when(
            attempting(lambda: the_evaluation_of(
                SOME_RULE, service=SOME_SERVICE,
                fetch=a_grafana_holding(evaluated="the day before yesterday")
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
                SOME_RULE, service=SOME_SERVICE, fetch=a_grafana_holding(missing=FOLDER_UID)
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


@pytest.mark.unit
@pytest.mark.parametrize("handed", [
    pytest.param({}, id="left-out"),
    pytest.param({"grafana_base_url": ""}, id="left-empty")
])
def test_a_grafana_nobody_said_the_address_of_is_refused(handed: dict[str, str]) -> None:
    # Taken for the demo's, the process would start, and the first incident would
    # be what found out.
    Scenario() \
        .given(handed) \
        .when(attempting(lambda: as_handed(GrafanaSettings).model_validate(handed))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("grafana_base_url")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("signed_in_as", ["bobi:kuki-password", "kuki-password"],
                         ids=["a-user-and-a-password", "a-user-alone"])
def test_a_password_in_grafana_s_address_beside_a_token_is_refused(signed_in_as: str) -> None:
    # The password would be sent and the token never, and Grafana's refusal reads as a
    # token that is wrong. Said by the two settings, and by nothing they hold.
    some_token = "kuki-token"

    Scenario() \
        .given(signed_in_as) \
        .when(attempting(lambda: as_handed(GrafanaSettings)(
            grafana_base_url=f"http://{signed_in_as}@grafana.invalid",
            grafana_auth_token=some_token
        ))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("GRAFANA_BASE_URL"),
            the_error_mentioned("GRAFANA_AUTH_TOKEN"),
            the_logged_error_left_out("kuki-password"),
            the_logged_error_left_out(some_token)
        ))


def a_settings(token: str = "") -> GrafanaSettings:
    return as_handed(GrafanaSettings)(grafana_base_url=SOME_BASE_URL, grafana_auth_token=token)


def a_client_reaching(grafana: Answers) -> httpx2.Client:
    """The adapter's client, with `grafana` at the other end of it."""
    return open_client(timeout=REQUEST_TIMEOUT_SECONDS, transport=httpx2.MockTransport(grafana))


def a_grafana_served_as(paths: FetchFromGrafana) -> Answers:
    """A Grafana answering each address under `SOME_BASE_URL` as `paths` answers its
    path - so the adapter is driven through the requests it makes."""
    def answer(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json=paths(str(request.url).removeprefix(SOME_BASE_URL)))

    return answer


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
                      dashboard: dict[str, Any] | None = None,
                      instances: tuple[object, ...] | None = (),
                      no_data_state: str | None = NO_DATA_IS_NO_DATA,
                      defining: dict[str, object] | None = None,
                      group: str = SOME_GROUP,
                      group_in_the_address: str = SOME_GROUP) -> FetchFromGrafana:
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

    `instances` are listed under the rule, left out where there are none and null
    for `None`; `no_data_state` is what the definition says the rule does where its
    query finds nothing, or `None` where it does not say. `defining` is anything more
    the definition says, by Grafana's own names. `group` is the group the definition
    names, and `group_in_the_address` that name as the address of the group spells it.
    """
    definition: dict[str, Any] = {
        FOLDER_UID: SOME_FOLDER,
        RULE_GROUP: group,
        DATA: list(steps) if steps is not None else [
            *(
                {"refId": f"Q{index}", RELATIVE_TIME_RANGE: {FROM: seconds, "to": 0}}
                for index, seconds in enumerate(ranges_seconds)
            ),
            # A step naming no range.
            {"refId": "THRESHOLD"}
        ],
        **(defining or {})
    }
    if no_data_state is not None:
        definition[NO_DATA_STATE] = no_data_state
    if condition is not None:
        definition[CONDITION] = condition
    if keep_firing_for is not None:
        definition[KEEP_FIRING_FOR] = keep_firing_for
    if pending is not None:
        definition[FOR] = pending
    if linked_to is not None:
        definition[ANNOTATIONS] = {DASHBOARD_UID_ANNOTATION: linked_to[0],
                                   PANEL_ID_ANNOTATION: linked_to[1]}
    group_as_answered: dict[str, Any] = {INTERVAL: interval_seconds}
    own: list[dict[str, Any]] = (
        []
        if state is None
        else [{
            UID: SOME_RULE,
            STATE: state,
            HEALTH: health,
            LAST_EVALUATION: evaluated,
            **({} if instances == () else {ALERTS: instances and list(instances)})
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
        for body in (definition, group_as_answered, *own):
            body.pop(missing, None)

    answers = {
        RULE_DEFINITION_PATH.format(rule=SOME_RULE): definition,
        RULE_GROUP_PATH.format(folder=SOME_FOLDER,
                               group=group_in_the_address): group_as_answered,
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


def an_instance(service: str | None, state: str) -> dict[str, Any]:
    """One of the rule's instances as the rules API lists it, naming the service
    it is about where there is one."""
    names_its_service = {} if service is None else {SERVICE_LABEL: service}

    return {LABELS: {"alertname": SOME_RULE, **names_its_service}, STATE: state}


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


def _the_service_is(expected: ServiceUnderRule) -> Assertion[RuleEvaluation]:
    def assertion(standing: RuleEvaluation) -> bool:
        if standing.service_is is not expected:
            raise AssertionError(
                f"Expected the service to be [{expected}] under the rule, got "
                f"[{standing.service_is}] because [{standing.unmeasured_because}]."
            )

        return True

    return assertion


def _nothing_was_measured_because(why: str) -> Assertion[RuleEvaluation]:
    def assertion(standing: RuleEvaluation) -> bool:
        if (standing.service_is is not ServiceUnderRule.NOT_MEASURED
                or why not in standing.unmeasured_because):
            raise AssertionError(
                f"Expected nothing to have been measured of the service because [{why}], got "
                f"[{standing.service_is}] because [{standing.unmeasured_because}]."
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


def _it_holds_over_for_seconds(expected: int) -> Assertion[RuleEvaluation]:
    def assertion(standing: RuleEvaluation) -> bool:
        if standing.held_over_for_seconds != expected:
            raise AssertionError(
                f"Expected the rule to say what it last measured of a service gone for "
                f"[{expected}]s, got [{standing.held_over_for_seconds}]s."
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


def _nothing_was_asked(grafana: Mock) -> bool:
    if grafana.called:
        raise AssertionError(f"Expected Grafana not to be asked, got [{grafana.call_args}].")

    return True


def _every_request_was_a_bounded_read(grafana: Mock, *, within: float) -> Assertion[Any]:
    """Each a GET under the address the deployment named, and given up on where any part of
    it - the connection, the sending or the answer - takes longer than `within` seconds."""
    def assertion(dont_care: Any) -> bool:
        asked = [each.args[0] for each in grafana.call_args_list]
        amiss = [
            f"{request.method} {request.url} {request.extensions.get('timeout')}"
            for request in asked
            if request.method != HTTPMethod.GET
            or not str(request.url).startswith(f"{SOME_BASE_URL}/")
            or set(request.extensions.get("timeout", {None: None}).values()) != {within}
        ]

        if amiss or not asked:
            raise AssertionError(
                f"Expected Grafana to be asked, and each time by a GET under [{SOME_BASE_URL}] "
                f"given {within} seconds, got {amiss or 'no request'}."
            )

        return True

    return assertion


def _it_was_asked_with_the_credential(grafana: Mock, expected: str | None) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        sent = grafana.call_args.args[0].headers.get(AUTHORIZATION_HEADER)

        if sent != expected:
            raise AssertionError(
                f"Expected the request to carry the credential [{expected}], got [{sent}]."
            )

        return True

    return assertion
