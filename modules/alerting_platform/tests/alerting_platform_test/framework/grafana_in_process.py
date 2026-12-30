"""Grafana as the port's suite reaches it: `grafana_double`, served in-process.

A seed of the port's (`AlertingState`) said as the rules Grafana would hold, and
the app that answers for them asked through Starlette's `TestClient`, each answer
handed to the adapter as the `httpx2.Response` it reads, through its `transport` seam.
The double spells Grafana's routes and fields itself, so an adapter that spelled
one another way finds nothing here.

How a held rule is said:
- With a series, a threshold over its query: the evaluator says the direction and
  whether a reading on the line fires, and its parameters the line - none where
  the series has no line, and then `gt` for above and `lt` for below, since
  either of each pair says the direction alone. With none, no threshold and no
  query, which the adapter follows to no series.
- With a unit, that unit's panel - whether or not the rule has a series, so the
  adapter's "no unit without a series" is what is held.
- `inactive` for a normal rule and `firing` for one that is not, healthy for an
  evaluation that measured something and with no data for one that did not.
- With an instance for each service it holds, `Normal`, `Alerting`, or `Normal
  (NoData)` under a definition that calls no data normal, and then `firing` while
  any of them is, as Grafana says a rule of several. Where the evaluation measured
  nothing, the services' stay as they were and one naming none says so.
- How long it may hold over what it last said of a service gone, as the evaluation
  that drops the service: the one after the last of those that still list it.
"""

from __future__ import annotations

from typing import Final

import httpx2
from alerting_platform.grafana import GrafanaSettings
from alerting_platform_double import AlertingState, HeldRule, HeldService
from argus_testkit import as_handed
from evidence_contract import RuleSeries, ServiceUnderRule, Unit
from fastapi.testclient import TestClient
from grafana_double import (
    FIRING,
    GT,
    GTE,
    HEALTHY,
    INACTIVE,
    LT,
    LTE,
    NO_DATA,
    Instance,
    Rule,
    Threshold,
    serving,
)

# Where the stand-in is addressed. Nothing listens there: the transport answers.
_BASE_URL: Final = "http://grafana.invalid"

# Each unit Argus can say, as the id Grafana shows it by.
_UNIT_IDS: Final = {
    Unit.SHARE_OF_ONE: "percentunit",
    Unit.PERCENT: "percent",
    Unit.MILLISECONDS: "ms",
    Unit.SECONDS: "s",
    Unit.BYTES: "bytes"
}

# The evaluator that says which side is worse and whether a reading on the line
# fires.
_EVALUATORS: Final = {
    ("above", False): GT,
    ("above", True): GTE,
    ("below", False): LT,
    ("below", True): LTE
}

# What each service's instance is in, for what the rule found of it. A service it
# measured nothing of has none.
_INSTANCE_STATES: Final = {
    ServiceUnderRule.NORMAL: "Normal",
    ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA: "Normal (NoData)",
    ServiceUnderRule.NOT_NORMAL: "Alerting"
}

# The instance an evaluation that found no data at all leaves, beside those the rule's
# services had: it is of the whole evaluation, and names none.
_FOUND_NOTHING_AT_ALL: Final = Instance(None, "NoData")


def grafana_settings() -> GrafanaSettings:
    """The adapter's settings, addressed at the stand-in."""
    return as_handed(GrafanaSettings)(grafana_base_url=_BASE_URL)


def grafana_holding(state: AlertingState, *, unreachable: bool = False) -> httpx2.BaseTransport:
    """Where every request is answered by a Grafana of its own holding the seed.

    `unreachable` is one nothing reaches: every request fails as a refused
    connection, before a byte of it was sent.
    """
    app = TestClient(serving([_as_grafana_holds(held) for held in state.rules]),
                     base_url=_BASE_URL)

    def answer(request: httpx2.Request) -> httpx2.Response:
        if unreachable:
            raise httpx2.ConnectError("connection refused", request=request)

        answered = app.request(request.method, str(request.url), headers=dict(request.headers))

        return httpx2.Response(answered.status_code, content=answered.content)

    return httpx2.MockTransport(answer)


def _as_grafana_holds(held: HeldRule) -> Rule:
    evaluation = held.evaluation
    series = evaluation.series
    fires = ServiceUnderRule.NOT_NORMAL in (
        [each.service_is for each in held.services] or [evaluation.service_is]
    )

    return Rule(
        uid=evaluation.rule,
        expr=None if series is None else series.query,
        threshold=None if series is None else _the_threshold_of(series),
        range_seconds=evaluation.range_seconds,
        interval_seconds=evaluation.interval_seconds,
        for_seconds=evaluation.pending_seconds,
        keep_firing_for_seconds=evaluation.keep_firing_for_seconds,
        state=FIRING if fires else INACTIVE,
        health=HEALTHY if held.measured else NO_DATA,
        last_evaluation=evaluation.evaluated_at,
        active_at=evaluation.evaluated_at if fires else None,
        unit=None if evaluation.series_unit is None else _UNIT_IDS[evaluation.series_unit],
        instances=_the_instances_of(held),
        no_data_state="OK" if _calls_no_data_normal(held) else "NoData",
        missing_series_evals_to_resolve=(
            evaluation.held_over_for_seconds // evaluation.interval_seconds + 1
        )
    )


def _calls_no_data_normal(held: HeldRule) -> bool:
    return any(each.service_is is ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA
               for each in held.services)


def _the_instances_of(held: HeldRule) -> tuple[Instance, ...]:
    of_its_services = tuple(_its_instance(each) for each in held.services)

    return of_its_services if held.measured or not of_its_services else (
        *of_its_services, _FOUND_NOTHING_AT_ALL
    )


def _its_instance(held: HeldService) -> Instance:
    return Instance(held.service, _INSTANCE_STATES[held.service_is])


def _the_threshold_of(series: RuleSeries) -> Threshold:
    """With no line, the evaluator a reading on a line would not fire under:
    either of each pair says the direction alone."""
    if series.line is None:
        return Threshold(_EVALUATORS[(series.worse_when, False)], params=())

    return Threshold(_EVALUATORS[(series.worse_when, series.line.fires_on_it)],
                     params=(series.line.at,))
