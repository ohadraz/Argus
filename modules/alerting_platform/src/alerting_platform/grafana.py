"""The alerting platform's one adapter: Grafana, and the only module that knows it.

Three of Grafana's reads meet here and none leaves the adapter: the rule's
definition (its queries' ranges, `keep_firing_for`, `for` and after how many
evaluations a missing series is dropped), its group (the interval every rule in it is
evaluated at), and its current state from the Prometheus-compatible rules API. What
comes out names no vendor.

A rule whose query answers a series for each service pages for each, and has an
instance for each: the rules API lists them under the rule, each with a state of
its own, beside the one state of the rule, which is firing while any of them is.
What is said of a service is its own instances' (`_the_service_under`), unless the
evaluation failed or found no data as a whole: that is one instance, naming none.
An instance whose series stopped arriving is listed as it last was until Grafana
drops it, and nothing listed says which it is, so for how long one can be is said
beside the state (`_held_over_for`).

The definition is also read for the series the rule watches - the query its
condition is evaluated over, and which side of the threshold is worse - so the
metrics read for an alert can carry the series that paged. That is followed only
where the rule's shape leaves no doubt what the series is; anywhere else the
answer is none, which costs a window its sixth series and never invents one.
The query is carried as the rule says it and never read: what it measures is
the metrics source's to say.

And for the unit Grafana shows that series in. Grafana's rule has no field for
one; its route to a unit is the panel the rule names in two annotations, whose
field defaults carry it, as one of Grafana's unit ids. Where the rule names no
panel, the panel no unit Argus can say - a unit set only in an override, or in
a library panel, is not in the defaults - or the dashboard cannot be read, the
answer is no unit, and the read tier asks the metrics source instead. A
dashboard out of reach costs the unit and nothing else: how a level is said is
no reason to judge a mitigation by nothing.

Nothing here judges. Whether an evaluation came late enough after an action to
say anything about it is the caller's question, and the caller holds the action.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Final, Protocol, Self
from urllib.parse import quote

import httpx2
from core import (
    AUTHORIZATION_HEADER,
    BEARER_SCHEME,
    AdapterSettings,
    AddressStr,
    parse_iso,
    refuse_two_credentials,
    said_in_its_words,
    said_with_its_type,
    where_out_of_shape,
    without_a_password,
)
from evidence_contract import (
    RuleLine,
    RuleSeries,
    SeriesQuery,
    ServiceUnderRule,
    Unit,
    WorseWhen,
)
from http_applying import open_client, raise_for_status, the_status_said
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, model_validator

from alerting_platform.failures import AlertRuleUnreadable
from alerting_platform.port import RuleEvaluation

logger = logging.getLogger(__name__)

# Where each of the three reads is asked, and the dashboard a rule's panel is on.
RULE_DEFINITION_PATH: Final = "/api/v1/provisioning/alert-rules/{rule}"
RULE_GROUP_PATH: Final = "/api/v1/provisioning/folder/{folder}/rule-groups/{group}"
RULE_STATE_PATH: Final = "/api/prometheus/grafana/api/v1/rules?rule_uid={rule}"
DASHBOARD_PATH: Final = "/api/dashboards/uid/{uid}"

# How a rule names its panel - two annotations, both strings - and the parts of
# a dashboard read for that panel's unit. A panel's `id` is a number, so the two
# are compared as text.
ANNOTATIONS: Final = "annotations"
DASHBOARD_UID_ANNOTATION: Final = "__dashboardUid__"
PANEL_ID_ANNOTATION: Final = "__panelId__"
DASHBOARD: Final = "dashboard"
PANELS: Final = "panels"
ID: Final = "id"
FIELD_CONFIG: Final = "fieldConfig"
DEFAULTS: Final = "defaults"
UNIT: Final = "unit"
# Grafana's unit ids for the units Argus can say, and what each is. Any other -
# its two plain-number formats, `none` and `short`, which are ways to show a
# number rather than units of one, among them - is no unit here, and the
# metric's name is asked instead.
PERCENT_OF_ONE_UNIT: Final = "percentunit"
PERCENT_UNIT: Final = "percent"
MILLISECONDS_UNIT: Final = "ms"
SECONDS_UNIT: Final = "s"
BYTES_UNIT: Final = "bytes"
UNITS: Final = {
    PERCENT_OF_ONE_UNIT: Unit.SHARE_OF_ONE,
    PERCENT_UNIT: Unit.PERCENT,
    MILLISECONDS_UNIT: Unit.MILLISECONDS,
    SECONDS_UNIT: Unit.SECONDS,
    BYTES_UNIT: Unit.BYTES
}

# Grafana's wire vocabulary for the parts of its answers read here, named once
# because a typo in one is a silent `None`.
FOLDER_UID: Final = "folderUID"
RULE_GROUP: Final = "ruleGroup"
# Snake case in the provisioning API's rule, where the export format and the
# rules API spell it `keepFiringFor`.
KEEP_FIRING_FOR: Final = "keep_firing_for"
# How long the condition has to hold before the rule fires - its pending period.
FOR: Final = "for"
# At which evaluation without it an instance whose series stopped arriving is dropped,
# where the rule says. Camel case in the provisioning API's rule, where the ruler API and
# the export format spell it `missing_series_evals_to_resolve`.
MISSING_SERIES_EVALS: Final = "missingSeriesEvalsToResolve"
# And where it does not say.
MISSING_SERIES_EVALS_UNSAID: Final = 2
DATA: Final = "data"
RELATIVE_TIME_RANGE: Final = "relativeTimeRange"
FROM: Final = "from"
INTERVAL: Final = "interval"
GROUPS: Final = "groups"
RULES: Final = "rules"
UID: Final = "uid"
STATE: Final = "state"
HEALTH: Final = "health"
LAST_EVALUATION: Final = "lastEvaluation"
ALERTS: Final = "alerts"
LABELS: Final = "labels"
# The label an instance names its service in: the one a notification of it names
# the incident's service in.
SERVICE_LABEL: Final = "service"
# What the rule does where its query finds nothing, and the two choices that say
# something of the service then: that it is normal, and that it is not.
NO_DATA_STATE: Final = "noDataState"
NO_DATA_IS_NORMAL: Final = "OK"
NO_DATA_IS_ALERTING: Final = "Alerting"

# The parts of a rule's definition that say what it evaluates: the step its
# condition names, each step's `refId`, model and datasource, and the fields of
# the expression steps between the query and the threshold. Spelled as
# Grafana's provisioning API spells them.
CONDITION: Final = "condition"
REF_ID: Final = "refId"
MODEL: Final = "model"
DATASOURCE_UID: Final = "datasourceUid"
# The datasource every server-side expression is addressed by. A query step names
# the real datasource it reads instead.
EXPRESSION_DATASOURCE: Final = "__expr__"
TYPE: Final = "type"
EXPRESSION: Final = "expression"
CONDITIONS: Final = "conditions"
EVALUATOR: Final = "evaluator"
QUERY: Final = "query"
PARAMS: Final = "params"
# A Prometheus query's PromQL, in the query step's model.
EXPR: Final = "expr"

# The expression types followed. A math step is not one: it changes what is
# compared, so the query behind it is not the series the rule fires on.
THRESHOLD: Final = "threshold"
REDUCE: Final = "reduce"
CLASSIC_CONDITIONS: Final = "classic_conditions"

# A threshold's evaluator types that have one bad side. The range evaluators
# (`within_range`, `outside_range` and their `_included` variants) have two, and
# a series bad on both sides cannot be turned so that higher is worse.
GT: Final = "gt"
GTE: Final = "gte"
LT: Final = "lt"
LTE: Final = "lte"
WORSE_WHEN: Final[dict[str, WorseWhen]] = {
    GT: "above",
    GTE: "above",
    LT: "below",
    LTE: "below"
}
# The evaluators a reading exactly on the threshold fires under.
FIRES_ON_THE_LINE: Final = frozenset({GTE, LTE})

# The state Grafana's rules API gives a rule that is not firing or pending.
INACTIVE: Final = "inactive"
# The health it gives a rule whose last evaluation measured something. A query
# that failed or found no data leaves the rule `inactive` and says so only here.
HEALTHY: Final = "ok"

# An instance's state, which is not in the rule's words: one of these, and after it,
# in brackets, why it is in that state where something other than a measurement put it
# there - more than one reason where a state is kept from before: `Alerting (Error,
# KeepLast)`. Grafana's schema says only that it is a string, so these are its source's
# (`FormatStateAndReason` and `ConcatReasons`, pkg/services/ngalert).
_NORMAL: Final = "Normal"
# `Recovering` is an instance whose condition cleared and which `keep_firing_for` still
# holds firing.
_NOT_NORMAL: Final = frozenset({"Alerting", "Pending", "Recovering"})
# Each a word where the rule has a state for it, and a reason where it is told to be in
# another state for it, or waits out its pending period.
_NO_DATA: Final = "NoData"
_ERROR: Final = "Error"
_BEFORE_A_REASON: Final = " ("
_BETWEEN_REASONS: Final = ", "
_AFTER_A_REASON: Final = ")"

# When Grafana says a rule was last evaluated where it was not since it was changed or
# paused: its language's zero time.
_NEVER_EVALUATED: Final = datetime.min.replace(tzinfo=UTC)

# A rule's duration as Grafana writes it, which is as Prometheus's own type does:
# whole numbers of these units, the largest first and each at most once - `90s`,
# `1h30m`, `1d` - or a bare zero. A year is 365 days, whichever year it is.
_NO_TIME: Final = "0"
_MILLISECONDS_IN: Final = {
    "y": 365 * 24 * 3_600_000,
    "w": 7 * 24 * 3_600_000,
    "d": 24 * 3_600_000,
    "h": 3_600_000,
    "m": 60_000,
    "s": 1_000,
    "ms": 1
}
_A_DURATION: Final = re.compile(
    "".join(f"(?:(?P<{unit}>[0-9]+){unit})?" for unit in _MILLISECONDS_IN)
)

REQUEST_TIMEOUT_SECONDS: Final = 10.0


class GrafanaSettings(AdapterSettings):
    """Where the rules are read from, and under what credential.

    Read by the read tier's root. Whether the rule that paged has stopped firing
    is what a mitigation on a series alert is judged by.
    """

    # A real Grafana is its root URL and nothing else; the demo Target Service
    # stands in for one under `/grafana`.
    grafana_base_url: AddressStr = Field(default=..., min_length=1)
    # Empty means no credential is sent - the stand-in needs none, and a real
    # Grafana issues a service-account token for this.
    grafana_auth_token: str = ""

    @model_validator(mode="after")
    def _one_credential_at_most(self) -> Self:
        refuse_two_credentials(self.grafana_base_url, self.grafana_auth_token,
                               address_in="GRAFANA_BASE_URL", token_in="GRAFANA_AUTH_TOKEN")

        return self


class FetchFromGrafana(Protocol):
    """How this module asks Grafana for one path's JSON.

    A `Protocol` rather than a `Callable` alias, so a test stands it in with
    `create_autospec`. Where Grafana is and under what credential was decided
    where the process started.
    """

    def __call__(self, path: str, /) -> dict[str, Any]: ...


class Grafana:
    """The alerting platform, answered by Grafana: the port's two questions,
    each one line naming the function below that answers it.

    Built where the read server is wired, and handed on typed as
    `AlertingPlatform`. `transport` is where a test puts Grafana; left out, requests go
    over the network.
    """

    def __init__(self,
                 settings: GrafanaSettings,
                 transport: httpx2.BaseTransport | None = None) -> None:
        self._settings = settings
        self._client = open_client(timeout=REQUEST_TIMEOUT_SECONDS, transport=transport)

    def close(self) -> None:
        """Closes the client Grafana is asked through."""
        self._client.close()

    def evaluation_of(self, rule: str, /, *, service: str) -> RuleEvaluation:
        return the_evaluation_of(rule, service=service, fetch=self._fetch)

    def series_of(self, rule: str, /) -> RuleSeries | None:
        return the_series_the_rule_watches(rule, fetch=self._fetch)

    def _fetch(self, path: str, /) -> dict[str, Any]:
        return fetch_from_grafana(path, self._settings, self._client)


def fetch_from_grafana(path: str,
                       settings: GrafanaSettings,
                       client: httpx2.Client) -> dict[str, Any]:
    """Asks Grafana for one path, through `client`. Any failure to get an answer - unreachable
    host, error status, unreadable body - becomes `AlertRuleUnreadable`."""
    url = f"{settings.grafana_base_url}{path}"
    at = without_a_password(settings.grafana_base_url, configured_in="GRAFANA_BASE_URL")
    said_of_it = f"could not read [{at}{path}]"
    headers = (
        {AUTHORIZATION_HEADER: f"{BEARER_SCHEME} {settings.grafana_auth_token}"}
        if settings.grafana_auth_token
        else {}
    )

    try:
        response = client.get(url, headers=headers)
        raise_for_status(response)
    except Exception as error:
        said = the_status_said(error, "Grafana") or said_in_its_words(error)

        raise AlertRuleUnreadable(f"{said_of_it}: {said}") from error

    try:
        body: dict[str, Any] = response.json()
    except Exception as error:
        raise AlertRuleUnreadable(
            f"{said_of_it}: its answer is not JSON: {said_with_its_type(error)}"
        ) from error

    return body


class _GrafanasShape(BaseModel):
    """A slice of one of Grafana's answers as its provisioning API documents
    it: the fields read here, by Grafana's own names, and nothing else.

    Out of shape, it says where and never what it held: a failure is logged with
    everything that caused it."""

    model_config = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)


# A rule's definition is read for two things that fail apart. Its standing
# reads the slice below, and a definition out of that shape is a standing
# nobody can vouch for. The series it watches reads the steps, and a step out
# of shape is a series not followed - never the standing lost with it.

class _Range(_GrafanasShape):
    """How far back a step's query looks, in seconds."""

    from_: int = Field(alias=FROM)


class _RangedStep(_GrafanasShape):
    """A step, for the range it looks back over - none for an expression."""

    relative_time_range: _Range | None = Field(default=None, alias=RELATIVE_TIME_RANGE)


class _RuleDefinition(_GrafanasShape):
    """The definition, for what the rule's standing reads of it: where its
    group is, how long it keeps firing and waits before it fires, how far back
    its queries look, what it calls a query that finds nothing, and at which
    evaluation without it a missing series is dropped."""

    folder_uid: str = Field(alias=FOLDER_UID)
    rule_group: str = Field(alias=RULE_GROUP)
    keep_firing_for: str | None = Field(default=None, alias=KEEP_FIRING_FOR)
    pending: str | None = Field(default=None, alias=FOR)
    data: list[_RangedStep] = Field(default_factory=list, alias=DATA)
    no_data_state: str | None = Field(default=None, alias=NO_DATA_STATE)
    missing_series_evals: int | None = Field(default=None, alias=MISSING_SERIES_EVALS)


class _Step(_GrafanasShape):
    """A step of the definition, for the series: what it is called, what it
    reads, and its model - read only as the series is followed through it, so
    a step off the series' path costs nothing whatever its model says."""

    ref_id: str = Field(alias=REF_ID)
    datasource_uid: str | None = Field(default=None, alias=DATASOURCE_UID)
    model: JsonValue = Field(default=None, alias=MODEL)


class _Steps(_GrafanasShape):
    """The definition, for the series: its steps, and the one its condition
    names."""

    condition: str | None = Field(default=None, alias=CONDITION)
    data: list[_Step] = Field(default_factory=list, alias=DATA)


class _Kind(_GrafanasShape):
    """A step's model, for which kind of step it is - read only off an
    object."""

    type: JsonValue = Field(default=None, alias=TYPE)


class _Reduce(_GrafanasShape):
    """A reduce step's model: the step it reduces."""

    expression: str = Field(alias=EXPRESSION)


class _Evaluator(_GrafanasShape):
    """What a comparison fires on: its type, and the numbers it compares with -
    none at all where it names none."""

    type: str = Field(alias=TYPE)
    params: list[JsonValue] | None = Field(default=None, alias=PARAMS)


class _Comparison(_GrafanasShape):
    """One clause of a threshold."""

    evaluator: _Evaluator = Field(alias=EVALUATOR)


class _ConditionQuery(_GrafanasShape):
    """The query a classic condition's clause compares: the step it reads
    named first, and anything after it not read."""

    params: list[JsonValue] = Field(alias=PARAMS, min_length=1)

    @property
    def ref_id(self) -> str | None:
        """The step the clause reads, or `None` where it names none."""
        first = self.params[0]

        return first if isinstance(first, str) else None


class _ClassicComparison(_Comparison):
    """One clause of a classic condition, which names its own query."""

    query: _ConditionQuery = Field(alias=QUERY)


class _Threshold(_GrafanasShape):
    """A threshold step's model: the step it compares, and its clauses."""

    expression: str = Field(alias=EXPRESSION)
    conditions: list[_Comparison] = Field(alias=CONDITIONS)


class _ClassicConditions(_GrafanasShape):
    """A classic condition step's model: its clauses, each naming its query."""

    conditions: list[_ClassicComparison] = Field(alias=CONDITIONS)


class _QueryModel(_GrafanasShape):
    """A query step's model, for its query - checked for text where it is
    followed to, rather than here."""

    expr: JsonValue = Field(default=None, alias=EXPR)


class _Annotations(_GrafanasShape):
    """The two annotations a rule names its panel by."""

    dashboard_uid: str | None = Field(default=None, alias=DASHBOARD_UID_ANNOTATION)
    panel_id: str | None = Field(default=None, alias=PANEL_ID_ANNOTATION)


class _Linked(_GrafanasShape):
    """The definition, for the panel it names."""

    annotations: _Annotations = Field(default_factory=_Annotations, alias=ANNOTATIONS)


class _RuleGroup(_GrafanasShape):
    """The rule's group, for how often its rules are evaluated, in seconds."""

    interval: int = Field(alias=INTERVAL)


class _ListedGroup(_GrafanasShape):
    """A group in the rules API's answer: its rules' entries, each read only
    once it is found to be the rule's own."""

    rules: list[dict[str, JsonValue]] = Field(default_factory=list, alias=RULES)


class _ListedData(_GrafanasShape):
    """The rules API's answer's groups."""

    groups: list[_ListedGroup] = Field(default_factory=list, alias=GROUPS)


class _RulesListing(_GrafanasShape):
    """The rules API's answer, for the entries in it."""

    data: _ListedData = Field(default_factory=_ListedData, alias=DATA)


class _Instance(_GrafanasShape):
    """One of the rule's instances: what it is about, and the state it is in."""

    labels: dict[str, str] = Field(default_factory=dict, alias=LABELS)
    state: str = Field(alias=STATE)

    @property
    def service(self) -> str | None:
        """The service it is about, or `None` where it names none."""
        return self.labels.get(SERVICE_LABEL)


class _RuleState(_GrafanasShape):
    """The rule's own entry in the rules API's answer: whether its last
    evaluation measured anything, what it found, of the rule and of each of its
    instances, and when. The time stays text, parsed where it is read."""

    health: str | None = Field(default=None, alias=HEALTH)
    state: str = Field(alias=STATE)
    last_evaluation: str = Field(alias=LAST_EVALUATION)
    alerts: list[_Instance] | None = Field(default=None, alias=ALERTS)


def _read_as[S: _GrafanasShape](shape: type[S], answer: object, rule: str, what: str) -> S:
    """One of Grafana's answers about `rule`, read in `shape`, or
    `AlertRuleUnreadable` naming where it was out of it - `what` is the answer,
    in the words the failure says it in."""
    try:
        return shape.model_validate(answer)
    except ValidationError as error:
        raise AlertRuleUnreadable(
            f"rule [{rule}]'s {what} is not in the shape Grafana documents at "
            f"{where_out_of_shape(error, what)}"
        ) from error


def the_evaluation_of(rule: str, *, service: str, fetch: FetchFromGrafana) -> RuleEvaluation:
    """What `rule` says of `service` now, and how it reads it - the series it
    watches among it, followed as the metrics read follows it, and the unit its
    panel shows that series in.

    Where it measured nothing of the service the rest is said all the same: Grafana
    drops an instance just when its incident is over, and how the rule reads is
    asked for then.

    The group's name is quoted whole, since whoever made the group chose it: a `#`,
    `?` or `/` left in it would ask for another group, or for none. Grafana matches
    a route before it decodes the parts of it, so an encoded `/` stays in the name."""
    definition = fetch(RULE_DEFINITION_PATH.format(rule=rule))
    read = _read_as(_RuleDefinition, definition, rule, "definition")

    try:
        group = _read_as(
            _RuleGroup,
            fetch(RULE_GROUP_PATH.format(folder=read.folder_uid,
                                         group=quote(read.rule_group, safe=""))),
            rule,
            "group"
        )
        state = _the_state_of(rule, fetch(RULE_STATE_PATH.format(rule=rule)))

        evaluated_at = parse_iso(state.last_evaluation)
        service_is, unmeasured_because = _the_service_under(
            rule, state, service,
            evaluated_at=evaluated_at,
            no_data_state=read.no_data_state
        )

        if service_is is ServiceUnderRule.NOT_MEASURED and state.health != HEALTHY:
            logger.warning("alert rule unhealthy", extra={"rule": rule, "health": state.health})

        series = _the_series_followed_in(definition)

        return RuleEvaluation(
            rule=rule,
            service_is=service_is,
            unmeasured_because=unmeasured_because,
            evaluated_at=evaluated_at,
            range_seconds=max(
                (
                    step.relative_time_range.from_
                    for step in read.data
                    if step.relative_time_range is not None
                ),
                default=0
            ),
            interval_seconds=group.interval,
            keep_firing_for_seconds=_seconds_in(read.keep_firing_for, rule, KEEP_FIRING_FOR),
            pending_seconds=_seconds_in(read.pending, rule, FOR),
            held_over_for_seconds=_held_over_for(read.missing_series_evals, group.interval),
            series=series,
            series_unit=(_the_panels_unit(rule, definition, fetch)
                         if series is not None
                         else None)
        )
    except AlertRuleUnreadable:
        raise
    except _QueryNotText as error:
        raise AlertRuleUnreadable(
            f"Grafana's answers for rule [{rule}] could not be read: {error}"
        ) from error
    except Exception as error:
        raise AlertRuleUnreadable(
            f"Grafana's answers for rule [{rule}] could not be read: "
            f"{said_with_its_type(error)}"
        ) from error


def _the_service_under(rule: str,
                       state: _RuleState,
                       service: str,
                       *,
                       evaluated_at: datetime,
                       no_data_state: str | None) -> tuple[ServiceUnderRule, str]:
    """What the rule says of `service` by its last evaluation, and why nothing where
    it says nothing.

    An instance that names no service and that failed or found no data is the answer
    of the whole evaluation, so it is read first: Grafana leaves the services'
    instances as they last were. Then the service's own instances say it. Where only
    others are listed, naming another service or none, a rule that calls no data normal
    says this one is, since Grafana drops the instance of a series that stopped arriving.

    The rule's own state and its health say it only where no instance is listed. Both
    are worked out from every instance, so another service would be answering.
    """
    if evaluated_at == _NEVER_EVALUATED:
        return ServiceUnderRule.NOT_MEASURED, (
            f"rule [{rule}] was not evaluated since it was last changed or paused"
        )

    instances = state.alerts or []

    if not instances:
        if state.health != HEALTHY:
            # An evaluation that measured nothing says nothing about the
            # service, and Grafana reports it as `inactive` - which, taken for a
            # rule that stopped firing, would confirm whatever was just done.
            return ServiceUnderRule.NOT_MEASURED, (
                f"rule [{rule}]'s last evaluation measured nothing: its health is "
                f"[{state.health}]"
            )

        return (ServiceUnderRule.NORMAL if state.state == INACTIVE
                else ServiceUnderRule.NOT_NORMAL), ""

    of_the_whole_evaluation = [
        instance.state for instance in instances
        if instance.service is None and _failed_or_found_no_data(instance.state)
    ]

    if of_the_whole_evaluation:
        return _what_they_say(
            of_the_whole_evaluation, no_data_state,
            said_of=f"rule [{rule}]'s last evaluation as a whole"
        )

    its_own = [instance.state for instance in instances if instance.service == service]

    if its_own:
        return _what_they_say(
            its_own, no_data_state,
            said_of=f"rule [{rule}]'s instance for service [{service}]"
        )

    if no_data_state == NO_DATA_IS_NORMAL:
        return ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA, ""

    return ServiceUnderRule.NOT_MEASURED, (
        f"rule [{rule}] has no instance for service [{service}] among those it lists"
    )


def _what_they_say(states: Sequence[str],
                   no_data_state: str | None,
                   *,
                   said_of: str) -> tuple[ServiceUnderRule, str]:
    """What instances in `states` say together, and why nothing where they say
    nothing, in words that open with `said_of`: not normal where any of them is not,
    and otherwise no more than the least measured of them says."""
    said = {state: _what_a_state_says(state, no_data_state) for state in states}

    if ServiceUnderRule.NOT_NORMAL in said.values():
        return ServiceUnderRule.NOT_NORMAL, ""

    for state, says in said.items():
        if says is ServiceUnderRule.NOT_MEASURED:
            return says, (
                f"{said_of} is [{state}], which is not a state it is in by being measured"
            )

    if ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA in said.values():
        return ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA, ""

    return ServiceUnderRule.NORMAL, ""


def _what_a_state_says(state: str, no_data_state: str | None) -> ServiceUnderRule:
    """What an instance in `state` says of what it is about.

    With no reason in brackets it was measured, and the word says it. With one it was
    not: finding no data means what the rule's `no_data_state` calls it, and any other
    reason - an evaluation that failed, or a state kept from before one - means
    nothing. Where no data is called normal the word has to be too: `Recovering` is still
    held firing.
    """
    word, reason = _word_and_reason_in(state)

    if not reason:
        if word == _NORMAL:
            return ServiceUnderRule.NORMAL

        return (ServiceUnderRule.NOT_NORMAL if word in _NOT_NORMAL
                else ServiceUnderRule.NOT_MEASURED)

    if reason != _NO_DATA:
        return ServiceUnderRule.NOT_MEASURED

    if no_data_state == NO_DATA_IS_ALERTING:
        return ServiceUnderRule.NOT_NORMAL

    if no_data_state == NO_DATA_IS_NORMAL:
        return (ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA if word == _NORMAL
                else ServiceUnderRule.NOT_NORMAL)

    return ServiceUnderRule.NOT_MEASURED


def _failed_or_found_no_data(state: str) -> bool:
    """Whether an instance is in `state` for an evaluation that failed or found no
    data, by its word or by any of its reasons."""
    word, reason = _word_and_reason_in(state)

    return not {word, *reason.split(_BETWEEN_REASONS)}.isdisjoint({_NO_DATA, _ERROR})


def _word_and_reason_in(state: str) -> tuple[str, str]:
    """An instance's state apart from the reason it carries in brackets, which is
    empty where it carries none."""
    word, _, reason = state.partition(_BEFORE_A_REASON)

    return word, reason.removesuffix(_AFTER_A_REASON)


def the_series_the_rule_watches(rule: str, *,
                                fetch: FetchFromGrafana) -> RuleSeries | None:
    """The query `rule` is evaluated over and which way it is worse, or `None`
    where that cannot be said for certain.

    Followed from the step the rule's condition names back to the one query it
    reads: through a threshold, which says the direction, and a reduce, which
    says nothing about it - or through a classic condition, which says both in
    one step. Anything else between them, a second query, an evaluator with two
    bad sides, or a query step with no expression, and the answer is `None`. A
    query in some other language than the metrics source's is followed like any
    other, and refused by the metrics source, which answers it with no reading.

    `None` too where Grafana will not answer, or answers with a query that is
    not text. The series is a sixth signal a window can do without, and an
    unreadable rule is a reason to read the window without it rather than to
    serve no window.
    """
    try:
        definition = fetch(RULE_DEFINITION_PATH.format(rule=rule))

        return _the_series_followed_in(definition)
    except (AlertRuleUnreadable, _QueryNotText):
        logger.warning("alert rule definition could not be read", exc_info=True,
                       extra={"rule": rule})

        return None


class _QueryNotText(Exception):
    """A rule whose series' query Grafana answered as something other than text.

    Not a shape this declines to follow, which is no series: an answer nobody
    can vouch for. The standing is refused for it, as for any answer of
    Grafana's that could not be read, and the metrics read goes without it.
    """


def _the_series_followed_in(definition: dict[str, Any]) -> RuleSeries | None:
    """The series a definition's condition reads, or `None` where its shape is
    not one this follows - the one rule for which series a rule watches, for
    the metrics read and the standing alike. Raises `_QueryNotText` where the
    query it is followed to is not text."""
    try:
        return _the_series_in(_Steps.model_validate(definition))
    # `ArithmeticError` too: a threshold written as a whole number past what a
    # float holds is refused by `float` with an `OverflowError`.
    except (ValidationError, ArithmeticError):
        return None


def _the_series_in(definition: _Steps) -> RuleSeries | None:
    """The series a definition's condition reads, followed step by step - each
    step's model read in its kind's shape only as it is reached."""
    steps = {step.ref_id: step for step in definition.data}
    queries = [
        step for step in steps.values()
        if step.datasource_uid != EXPRESSION_DATASOURCE
    ]

    if len(queries) != 1:
        return None

    worse_when: WorseWhen | None = None
    line: RuleLine | None = None
    reference = definition.condition

    # At most one step each, so a definition whose steps name each other in a
    # circle ends rather than following itself for ever.
    for _ in steps:
        step = steps.get(reference) if reference is not None else None

        if step is None or step.datasource_uid != EXPRESSION_DATASOURCE:
            break

        kind = _Kind.model_validate(step.model).type

        if kind == REDUCE:
            reference = _Reduce.model_validate(step.model).expression
        elif kind == THRESHOLD and worse_when is None:
            threshold = _Threshold.model_validate(step.model)
            compared = _the_one_comparison_in(threshold.conditions)

            if compared is None:
                return None

            worse_when, line = compared
            reference = threshold.expression
        elif kind == CLASSIC_CONDITIONS and worse_when is None:
            classic = _ClassicConditions.model_validate(step.model)
            compared = _the_one_comparison_in(classic.conditions)

            if compared is None:
                return None

            worse_when, line = compared
            reference = classic.conditions[0].query.ref_id
        else:
            return None

    query = steps.get(reference) if reference is not None else None

    if worse_when is None or query is None or query is not queries[0]:
        return None

    expr = _QueryModel.model_validate(query.model).expr

    if expr is not None and not isinstance(expr, str):
        raise _QueryNotText(f"the query of its series is a {type(expr).__name__}, not text")

    return RuleSeries(query=SeriesQuery(expr), worse_when=worse_when, line=line) if expr else None


def _the_one_comparison_in(
    conditions: Sequence[_Comparison]
) -> tuple[WorseWhen, RuleLine | None] | None:
    """Which way the one clause of a threshold or classic condition is worse,
    and the line it compares with - or `None` where there is not exactly one
    clause, or its evaluator has no one bad side."""
    # One comparison or none followed: clauses joined by AND or OR fire on
    # several at once, and no one series is what paged.
    if len(conditions) != 1:
        return None

    [condition] = conditions
    worse_when = WORSE_WHEN.get(condition.evaluator.type)

    if worse_when is None:
        return None

    return worse_when, _the_line_of(condition.evaluator)


def _the_panels_unit(rule: str,
                     definition: dict[str, Any],
                     fetch: FetchFromGrafana) -> Unit | None:
    """The unit the panel the rule names shows its values in, or `None` where
    the rule names no panel, the panel names no unit Argus can say - a
    plain-number format among them - or the dashboard could not be read.

    Every step of the dashboard is checked for its shape rather than trusted:
    an answer in a shape this does not read costs the unit, and an exception
    out of here would cost the rule's whole standing."""
    try:
        linked = _Linked.model_validate(definition).annotations
    except ValidationError:
        return None

    dashboard_uid = linked.dashboard_uid
    panel_id = linked.panel_id

    if not dashboard_uid or not panel_id:
        return None

    try:
        dashboard = _an_object(_an_object(fetch(DASHBOARD_PATH.format(uid=dashboard_uid)))
                               .get(DASHBOARD))
    except AlertRuleUnreadable:
        logger.warning("the rule's dashboard could not be read", exc_info=True,
                       extra={"rule": rule, "dashboard": dashboard_uid})

        return None

    # A collapsed row keeps its panels inside it; an expanded one beside it.
    tops = [top for top in _a_list(dashboard.get(PANELS)) if isinstance(top, dict)]
    panels = [
        panel
        for top in tops
        for panel in (top, *_a_list(top.get(PANELS)))
        if isinstance(panel, dict)
    ]
    found = next((panel for panel in panels if str(panel.get(ID)) == panel_id), {})
    unit = _an_object(_an_object(found.get(FIELD_CONFIG)).get(DEFAULTS)).get(UNIT)

    return UNITS.get(unit) if isinstance(unit, str) else None


def _an_object(value: Any) -> dict[str, Any]:
    """`value` where it is a JSON object, and an empty one where it is not."""
    return value if isinstance(value, dict) else {}


def _a_list(value: Any) -> list[Any]:
    """`value` where it is a JSON array, and an empty one where it is not."""
    return value if isinstance(value, list) else []


def _the_line_of(evaluator: _Evaluator) -> RuleLine | None:
    """The threshold an evaluator compares with, or `None` where it names no
    number - a series is still followed without one, and judged by its
    direction alone."""
    params = evaluator.params or []
    at = params[0] if params else None

    if isinstance(at, bool) or not isinstance(at, int | float):
        return None

    return RuleLine(at=float(at), fires_on_it=evaluator.type in FIRES_ON_THE_LINE)


def _the_state_of(rule: str, answer: dict[str, Any]) -> _RuleState:
    """The rule's own entry in the rules API's answer, refused where absent -
    and only that entry read for its shape: another rule's is none of this
    one's business."""
    listing = _read_as(_RulesListing, answer, rule, "state")

    for group in listing.data.groups:
        for entry in group.rules:
            if entry.get(UID) == rule:
                return _read_as(_RuleState, entry, rule, "state")

    raise AlertRuleUnreadable(f"Grafana reports no state for rule [{rule}].")


def _held_over_for(missing_series_evals: int | None, interval_seconds: int) -> int:
    """How long, in seconds, an instance whose series stopped arriving may be listed as it
    last was. It is dropped at the `missing_series_evals`th evaluation after the last that
    saw it, so the last to list it is one interval short of that. `None` or nought is a
    rule that does not say."""
    dropped_at = missing_series_evals or MISSING_SERIES_EVALS_UNSAID

    return (dropped_at - 1) * interval_seconds


def _seconds_in(duration: str | None, rule: str, field: str) -> int:
    """`rule`'s `field`, a Grafana duration, in whole seconds: a part of a second
    rounded up, and absent or empty no time at all.

    Raises `AlertRuleUnreadable` for one it cannot read the whole of. Read as the
    part it can, a rule that keeps firing for a day would be judged a day early,
    and a fix that worked put back.
    """
    if not duration or duration == _NO_TIME:
        return 0

    read = _A_DURATION.fullmatch(duration)

    if read is None:
        raise AlertRuleUnreadable(
            f"rule [{rule}]'s [{field}] is [{duration}], which is not a duration as "
            f"Grafana writes one"
        )

    seconds, part_of_one = divmod(
        sum(
            int(amount) * _MILLISECONDS_IN[unit]
            for unit, amount in read.groupdict(default="0").items()
        ),
        _MILLISECONDS_IN["s"]
    )

    return seconds + 1 if part_of_one else seconds
