"""One alert rule as Grafana holds it, and the four ways Grafana says it.

Grafana's provisioning API says what the rule is and which group it is in, its
Prometheus-compatible rules API where it stands, and its dashboards API the
panel it is drawn on. Each spells its own words: `keep_firing_for` in the first
is `keepFiringFor` in the second, and `folderUID` is `folderUid`.

How a rule is said, each rule in a group and on a dashboard of its own:
- Its query is step `A`, on a real datasource. A threshold over it, where the
  rule has one, is step `C` and the rule's condition; with none the condition is
  the query itself.
- A rule shown in a unit names its panel in two annotations, and the dashboard
  has that panel; a rule in none names no panel.

Behaviours of Grafana's, where its source says so
(pkg/services/ngalert/api, read on `main`):
- The rules API leaves out what it has nothing to say of: a rule's `activeAt`
  while it is not firing, its annotations where it has none, and a duration of
  nothing (`omitempty` and `omitzero` on `AlertingRule`,
  tooling/definitions/prom.go) - the first two though its schema requires them.
- It lists a rule's instances under the rule, one for each set of labels its query
  answered, and none for a rule that has none. Each is in a state of its own, in
  words the rule's state is not in (`Alerting`, not `firing`), with why in brackets
  where something other than a measurement put it there (`FormatStateAndReason`,
  pkg/services/ngalert/state). Its value is said only while it is alerting, pending
  or recovering, and is empty otherwise (`computeAlertStates`,
  prometheus/api_prometheus.go).
- `query` there is the queries' own text, or every step as JSON where no step
  has any (`ruleToQuery`, prometheus/api_prometheus.go).
- The provisioning API writes a duration as Prometheus does, the largest unit
  first: a minute and a half is `1m30s` (`model.Duration`).
- It says after how many evaluations without it a missing series is dropped only
  where the rule sets that (`missingSeriesEvalsToResolve`, `omitempty` on
  `ProvisionedAlertRule`, tooling/definitions/provisioning_alert_rules.go), and the
  rules API never does.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

# Where a rule stands, in the rules API's words.
FIRING: Final = "firing"
INACTIVE: Final = "inactive"

# What its last evaluation came to: a measurement, or a query that found nothing.
HEALTHY: Final = "ok"
NO_DATA: Final = "nodata"

# A threshold's evaluators that have one bad side.
GT: Final = "gt"
GTE: Final = "gte"
LT: Final = "lt"
LTE: Final = "lte"

# The names given what a rule is only filed or drawn under.
_FOLDER: Final = "some-folder"
_A_DATASOURCE: Final = "some-prometheus"
_PANEL: Final = 4
_ORGANISATION: Final = 1

# The datasource every server-side expression is addressed by.
_EXPRESSIONS: Final = "__expr__"

# The units Prometheus writes a duration in, in seconds, the largest first - and
# those it uses only where they leave nothing over.
_UNITS: Final = {"y": 31_536_000, "w": 604_800, "d": 86_400, "h": 3_600, "m": 60, "s": 1}
_ONLY_WHOLE: Final = frozenset({"y", "w", "d"})

_QUERY_STEP: Final = "A"
_THRESHOLD_STEP: Final = "C"


@dataclass(frozen=True)
class Threshold:
    """What a rule compares its query with: the evaluator, and the numbers it
    compares against - none, where nobody entered one."""

    evaluator: str
    params: tuple[float, ...]


@dataclass(frozen=True)
class Instance:
    """One of a rule's instances: the service its labels name, or `None` where
    they name none, and the state it is in, in Grafana's words."""

    service: str | None
    state: str


@dataclass(frozen=True)
class Rule:
    """One rule, its durations in seconds and its unit one of Grafana's unit ids.

    `expr` is its query's PromQL, and `None` for a query with none written.
    `active_at` is since when it has been firing, and `None` while it is not.
    `no_data_state` is what it does where its query finds nothing.
    `missing_series_evals_to_resolve` is at which evaluation without it a series that
    stopped arriving is dropped, and `None` where the rule does not set it."""

    uid: str
    expr: str | None
    threshold: Threshold | None
    range_seconds: int
    interval_seconds: int
    for_seconds: int
    keep_firing_for_seconds: int
    state: str
    health: str
    last_evaluation: datetime
    active_at: datetime | None = None
    unit: str | None = None
    instances: tuple[Instance, ...] = ()
    no_data_state: str = "NoData"
    missing_series_evals_to_resolve: int | None = None

    @property
    def folder(self) -> str:
        return _FOLDER

    @property
    def group(self) -> str:
        return f"{self.uid}-group"

    @property
    def dashboard(self) -> str:
        return f"{self.uid}-dashboard"


def its_definition(rule: Rule) -> dict[str, Any]:
    """The rule as the provisioning API says it."""
    return {
        "uid": rule.uid,
        "orgID": _ORGANISATION,
        "folderUID": rule.folder,
        "ruleGroup": rule.group,
        "title": rule.uid,
        "condition": _QUERY_STEP if rule.threshold is None else _THRESHOLD_STEP,
        "data": _the_steps_of(rule),
        "noDataState": rule.no_data_state,
        "execErrState": "Error",
        "for": _as_prometheus_writes(rule.for_seconds),
        "keep_firing_for": _as_prometheus_writes(rule.keep_firing_for_seconds),
        **_where_there_is_any(
            annotations=_the_annotations_of(rule),
            missingSeriesEvalsToResolve=rule.missing_series_evals_to_resolve
        )
    }


def its_group(rule: Rule) -> dict[str, Any]:
    """The rule's group as the provisioning API says it."""
    return {
        "title": rule.group,
        "folderUid": rule.folder,
        "interval": rule.interval_seconds,
        "rules": [its_definition(rule)]
    }


def its_standing(rule: Rule) -> dict[str, Any]:
    """The rule's group as the rules API lists it, the rule's own entry in it."""
    evaluated_at = rule.last_evaluation.isoformat()

    return {
        "name": rule.group,
        "file": rule.folder,
        "folderUid": rule.folder,
        "interval": rule.interval_seconds,
        "lastEvaluation": evaluated_at,
        "rules": [{
            "uid": rule.uid,
            "name": rule.uid,
            "folderUid": rule.folder,
            "type": "alerting",
            "query": rule.expr or json.dumps(_the_steps_of(rule)),
            "state": rule.state,
            "health": rule.health,
            "lastEvaluation": evaluated_at,
            **_where_there_is_any(
                activeAt=None if rule.active_at is None else rule.active_at.isoformat(),
                duration=rule.for_seconds,
                keepFiringFor=rule.keep_firing_for_seconds,
                annotations=_the_annotations_of(rule),
                alerts=[_as_listed(instance, rule) for instance in rule.instances]
            )
        }]
    }


def its_dashboard(rule: Rule) -> dict[str, Any]:
    """The dashboard the rule's panel is on, that panel showing the rule's unit."""
    return {
        "meta": {},
        "dashboard": {
            "uid": rule.dashboard,
            "title": rule.dashboard,
            "panels": [{
                "id": _PANEL,
                "title": rule.uid,
                "fieldConfig": {"defaults": {"unit": rule.unit}}
            }]
        }
    }


def _as_listed(instance: Instance, rule: Rule) -> dict[str, Any]:
    """An instance as the rules API lists it: its labels name the rule too."""
    names_its_service = {} if instance.service is None else {"service": instance.service}

    return {
        "labels": {"alertname": rule.uid, **names_its_service},
        "annotations": _the_annotations_of(rule),
        "state": instance.state,
        "activeAt": rule.last_evaluation.isoformat(),
        "value": ""
    }


def _where_there_is_any(**fields: Any) -> dict[str, Any]:
    """The fields that hold something, as Go's `omitempty` writes them."""
    return {name: value for name, value in fields.items() if value}


def _as_prometheus_writes(seconds: int) -> str:
    """A duration as Prometheus's own type says it: `1m30s`, `2m`, `1d`, `0s`."""
    written = ""

    for unit, long in _UNITS.items():
        if unit in _ONLY_WHOLE and seconds % long:
            continue

        many, seconds = divmod(seconds, long)
        written += f"{many}{unit}" if many else ""

    return written or "0s"


def _the_annotations_of(rule: Rule) -> dict[str, str]:
    if rule.unit is None:
        return {}

    return {"__dashboardUid__": rule.dashboard, "__panelId__": str(_PANEL)}


def _the_steps_of(rule: Rule) -> list[dict[str, Any]]:
    """The rule's query, and the threshold over it where it has one."""
    query = {
        "refId": _QUERY_STEP,
        "datasourceUid": _A_DATASOURCE,
        "relativeTimeRange": {"from": rule.range_seconds, "to": 0},
        "model": {} if rule.expr is None else {"expr": rule.expr}
    }

    if rule.threshold is None:
        return [query]

    return [query, {
        "refId": _THRESHOLD_STEP,
        "datasourceUid": _EXPRESSIONS,
        "model": {
            "type": "threshold",
            "expression": _QUERY_STEP,
            "conditions": [{"evaluator": {"type": rule.threshold.evaluator,
                                          "params": list(rule.threshold.params)}}]
        }
    }]
