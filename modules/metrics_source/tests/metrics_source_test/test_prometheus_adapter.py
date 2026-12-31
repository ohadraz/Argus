"""Reading Prometheus - what is asked of it, and what its answer means.

What is injected is the transport, so the request is built by the real adapter
and only Prometheus's answer is written. Whether that request reaches a real
Prometheus and parses there is the contract suite's business; what this pins is
the shape of the question and the reading of the answer.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextvars import ContextVar, copy_context
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    nothing_was_collected,
    on_a_small_stack,
    one_record_was_logged,
    the_answer_was,
    the_error_mentioned,
    the_logged_error_left_out,
)
from core import to_iso
from evidence_contract import (
    MAY_GO_UNREPORTED,
    Measure,
    MetricBucket,
    RuleLine,
    RuleReading,
    RuleSeries,
    SeriesQuery,
    Unit,
)
from metrics_source.port import MetricsSourceUnavailable, SeriesKind
from metrics_source.prometheus_adapter import (
    A_MINUTE_STEP,
    DATA,
    END,
    ERROR,
    ERROR_TYPE,
    QUERY,
    RANGE_QUERY_PATH,
    RESULT,
    START,
    STEP,
    VALUES,
    Prometheus,
)
from metrics_source.prometheus_settings import PrometheusSettings

from metrics_source_test.framework import (
    AN_ERROR,
    BAD_DATA,
    MATRIX,
    METRIC,
    RESULT_TYPE,
    STATUS,
    SUCCESS,
    Answers,
)

# What Argus asks for each field of a bucket, written out in full rather than
# imported from the adapter: these are also the expressions the demo app's
# stand-in answers, in a second repository nothing here can see, so a change
# to the adapter's is a change to a contract with that repository - and this
# is what says so.
QUERY_FOR = {
    "error_rate": (
        'sum(rate(http_requests_total{code=~"5.."}[1m]))'
        " / sum(rate(http_requests_total[1m]))"
    ),
    "p50_ms": 'max(http_request_duration_seconds{quantile="0.5"}) * 1000',
    "p95_ms": 'max(http_request_duration_seconds{quantile="0.95"}) * 1000',
    "p99_ms": 'max(http_request_duration_seconds{quantile="0.99"}) * 1000',
    "request_volume": "sum(increase(http_requests_total[1m]))",
    "memory_used_bytes": "max(max_over_time(process_resident_memory_bytes[1m]))",
    "memory_limit_bytes": "max(container_spec_memory_limit_bytes)",
    "process_start_time_seconds": "max(process_start_time_seconds)",
    "cpu_used_cores": "sum(rate(container_cpu_usage_seconds_total[1m]))",
    "cpu_limit_cores": 'sum(kube_pod_container_resource_limits{resource="cpu"})',
    "cache_hit_ratio": "avg(cache_hit_ratio)"
}

# What is asked beside them, only for a window with a minute that served requests
# and has no error rate: the requests answered without failing.
WHAT_WAS_ANSWERED_WITHOUT_FAILING = 'sum(increase(http_requests_total{code=~"[1-4].."}[1m]))'

SOME_BASE_URL = "http://some-host:8080/prometheus"

SOME_SERVICE = "kukibuki-service"
SOME_OTHER_SERVICE = "shuki-service"

# A Prometheus that watches one service, so that every series is that one's and no
# query says whose it asks for.
WATCHING_ONE_SERVICE = as_handed(PrometheusSettings)(prometheus_base_url=SOME_BASE_URL)

# One that watches several, each told apart by the label every exporter carries.
SOME_SERVICE_LABEL = "namespace"
WATCHING_SEVERAL_SERVICES = as_handed(PrometheusSettings)(
    prometheus_base_url=SOME_BASE_URL, prometheus_service_label=SOME_SERVICE_LABEL
)

# What is asked of such a one for `SOME_SERVICE`, written out for the reason
# `QUERY_FOR` is: a matcher left off any one of them adds another service's figures
# to this one's, and nothing in the answer says so.
QUERY_FOR_SOME_SERVICE = {
    "error_rate": (
        'sum(rate(http_requests_total{code=~"5..",namespace="kukibuki-service"}[1m]))'
        ' / sum(rate(http_requests_total{namespace="kukibuki-service"}[1m]))'
    ),
    "p50_ms": ('max(http_request_duration_seconds'
               '{quantile="0.5",namespace="kukibuki-service"}) * 1000'),
    "p95_ms": ('max(http_request_duration_seconds'
               '{quantile="0.95",namespace="kukibuki-service"}) * 1000'),
    "p99_ms": ('max(http_request_duration_seconds'
               '{quantile="0.99",namespace="kukibuki-service"}) * 1000'),
    "request_volume": 'sum(increase(http_requests_total{namespace="kukibuki-service"}[1m]))',
    "memory_used_bytes": ('max(max_over_time(process_resident_memory_bytes'
                          '{namespace="kukibuki-service"}[1m]))'),
    "memory_limit_bytes": ('max(container_spec_memory_limit_bytes'
                           '{namespace="kukibuki-service"})'),
    "process_start_time_seconds": ('max(process_start_time_seconds'
                                   '{namespace="kukibuki-service"})'),
    "cpu_used_cores": ('sum(rate(container_cpu_usage_seconds_total'
                       '{namespace="kukibuki-service"}[1m]))'),
    "cpu_limit_cores": ('sum(kube_pod_container_resource_limits'
                        '{resource="cpu",namespace="kukibuki-service"})'),
    "cache_hit_ratio": 'avg(cache_hit_ratio{namespace="kukibuki-service"})'
}
WHAT_SOME_SERVICE_ANSWERED_WITHOUT_FAILING = (
    'sum(increase(http_requests_total{code=~"[1-4]..",namespace="kukibuki-service"}[1m]))'
)

# The share of requests failing once a service has begun to, as a sample says it.
SOME_ERROR_RATE = "0.3"

# How far back a figure the window has no reading of is looked for.
A_DAY = timedelta(days=1)

# The figures looked for so, being those every service has had at some time: a limit
# or a cache it may lack, and one that never failed has no error rate.
EVERY_SERVICE_HAS_HAD = [
    field for field in QUERY_FOR
    if field not in ("error_rate", "memory_limit_bytes", "cpu_limit_cores", "cache_hit_ratio")
]

# How long a question waits for those asked beside it before the test is said to have
# failed: only where they are asked one after another is it ever waited out.
LONG_ENOUGH_TO_FAIL = 5.0

# What a caller's context holds, for a question asked on another thread to be told by.
WHOSE_LOOK: ContextVar[str] = ContextVar("whose_look", default="nobody's")

# What is logged of a service no figure is answered for.
NO_METRICS_OF_THE_SERVICE = (
    "no metrics of the service, which is down, new or asked for by the wrong names"
)

# What is logged of a figure nothing answers for, on a service heard from.
A_FIGURE_NOBODY_REPORTS = (
    "a figure of the service, which nothing reports, is asked for by the wrong "
    "name or is scraped too seldom for its query's range"
)

# A host of numbers that is no IPv4 address: what the client refuses as no URL at all.
A_HOST_THE_CLIENT_CANNOT_READ = "999.1.1.1"
# A host with an empty label, which no name can be spelled as: the client takes the
# URL, and fails to encode the host only as it dials.
A_BASE_URL_WHOSE_HOST_CANNOT_BE_SPELLED = "http://prometheus..invalid"

# A password a base URL carries.
SOME_PASSWORD = "shuki-password"

# A sample's time as Prometheus writes it: seconds since the epoch.
SOME_SAMPLE_AT = datetime(2026, 10, 4, 12, 1, tzinfo=UTC).timestamp()

# What a proxy in front of Prometheus answers in its place: a page, not JSON.
A_PAGE = "<html>login</html>"
AS_A_PAGE = {"text": A_PAGE}

# Sample times past what a float or a date holds, as JSON may carry them:
# `1e999` reads as infinity, ten to the four hundredth as a whole number no
# float holds, and `1e17` seconds is past the C library's calendar.
PAST_ANY_FLOAT = "1e999"
A_WHOLE_NUMBER_PAST_ANY_FLOAT = str(10 ** 400)
PAST_ANY_CALENDAR = "1e17"

# Where a sample's time is written into an answer's text.
_THE_TIME = "the-time"


def _one_sample_at(at: str) -> dict[str, str]:
    """An answer of one sample, at `at` written into the JSON as it stands - as
    `text=`, since the client's JSON writer refuses an infinity."""
    body = json.dumps({STATUS: SUCCESS,
                       DATA: {RESULT_TYPE: MATRIX,
                              RESULT: [{METRIC: {}, VALUES: [[_THE_TIME, "1"]]}]}})

    return {"text": body.replace(json.dumps(_THE_TIME), at)}


# Answers in shapes the adapter cannot read, each as the body a response is
# built with - `text=` or `json=`.
SHAPES_THIS_CANNOT_READ = [
    pytest.param(AS_A_PAGE, id="not json"),
    # Lists inside lists, past what the parser follows, which it says by no `ValueError`.
    pytest.param({"text": "[" * 100_000}, id="nested too deep to parse"),
    pytest.param({"json": {STATUS: SUCCESS}}, id="no data"),
    pytest.param({"json": {STATUS: SUCCESS,
                           DATA: {RESULT_TYPE: MATRIX, RESULT: [{METRIC: {}, VALUES: ["1"]}]}}},
                 id="a sample that is no pair"),
    pytest.param({"json": {STATUS: SUCCESS,
                           DATA: {RESULT_TYPE: MATRIX,
                                  RESULT: [{METRIC: {}, VALUES: [[SOME_SAMPLE_AT, "fast"]]}]}}},
                 id="a reading that is no number"),
    pytest.param(_one_sample_at(PAST_ANY_FLOAT), id="a time no float holds"),
    pytest.param(_one_sample_at(A_WHOLE_NUMBER_PAST_ANY_FLOAT),
                 id="a whole-number time no float holds"),
    pytest.param(_one_sample_at(PAST_ANY_CALENDAR), id="a time past any calendar")
]


@pytest.mark.unit
def test_every_question_is_put_to_prometheus_range_query_api() -> None:
    # The base URL is the setting's and the path after it is Prometheus's own,
    # which is what lets the same adapter be aimed at a real Prometheus or at a
    # stand-in mounted under a prefix. A minute step, because a minute is what a
    # bucket is.
    some_window_start = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_window_end = some_window_start + timedelta(minutes=30)
    asked: Kept[httpx2.Request] = Kept()

    Scenario() \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(
                    _a_prometheus_answering_whatever_it_is_asked(some_window_start, asked=asked)
                ),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_window_start, some_window_end, rule_series=None)
        ) \
        .then(
            _every_request_went_to(f"{SOME_BASE_URL}{RANGE_QUERY_PATH}", asked),
            _every_request_asked(step=A_MINUTE_STEP, of=asked),
            _every_request_named([QUERY, START, END], of=asked)
        )


@pytest.mark.unit
def test_a_prometheus_watching_several_services_is_asked_for_one_alone() -> None:
    # Every query, and the one asked only where a minute lacks its error rate -
    # which here is every minute with requests.
    dont_care_reading = "1"
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    asked: Kept[httpx2.Request] = Kept()

    Scenario() \
        .when(
            lambda: Prometheus(
                WATCHING_SEVERAL_SERVICES,
                transport=httpx2.MockTransport(_a_prometheus_answering({
                    query: [(_the_end_of(some_minute), dont_care_reading)]
                    for query in [WHAT_SOME_SERVICE_ANSWERED_WITHOUT_FAILING,
                                  *(query for field, query in QUERY_FOR_SOME_SERVICE.items()
                                    if field != "error_rate")]
                }, asked=asked)),
                reported_by=None
            )(SOME_SERVICE, some_minute, some_minute, rule_series=None)
        ) \
        .then(
            _the_queries_asked_were([*QUERY_FOR_SOME_SERVICE.values(),
                                     WHAT_SOME_SERVICE_ANSWERED_WITHOUT_FAILING], asked)
        )


@pytest.mark.unit
def test_a_services_name_is_quoted_as_promql_reads_it() -> None:
    # A name is whatever the deployment calls it. Written in raw, a quote in one
    # ends the matcher early, and the rest of the name is read as PromQL.
    a_service_whose_name_needs_quoting = 'the "old" \\ שירות'
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    asked: Kept[httpx2.Request] = Kept()

    Scenario() \
        .when(
            lambda: Prometheus(
                WATCHING_SEVERAL_SERVICES,
                transport=httpx2.MockTransport(
                    _a_prometheus_answering_whatever_it_is_asked(some_minute, asked=asked)
                ),
                reported_by=None
            )(a_service_whose_name_needs_quoting, some_minute, some_minute, rule_series=None)
        ) \
        .then(
            _one_of_the_queries_asked_was(
                r'avg(cache_hit_ratio{namespace="the \"old\" \\ שירות"})', asked
            )
        )


@pytest.mark.unit
def test_metrics_nothing_tells_apart_are_never_read_as_an_undeclared_services() -> None:
    # Prometheus watches the one service declared, and no label says whose a
    # series is - so asked about another, what would come back is the declared
    # one's. What reads this is a person working out why an incident has no
    # metrics, so it says which variable to correct, and nothing is asked.
    the_variable_a_deployment_declares_services_in = "TARGET_REPOSITORIES"
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    asked: Kept[httpx2.Request] = Kept()

    Scenario() \
        .when(
            attempting(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(_a_prometheus_answering({}, asked=asked)),
                reported_by=SOME_SERVICE
            )(SOME_OTHER_SERVICE, some_minute, some_minute, rule_series=None))
        ) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            the_error_mentioned(f"are [{SOME_SERVICE}]'s"),
            the_error_mentioned(f"[{SOME_OTHER_SERVICE}] is not in "
                                f"{the_variable_a_deployment_declares_services_in}"),
            lambda dont_care: nothing_was_collected(asked)(None)
        ))


@pytest.mark.unit
def test_the_address_of_anothers_metrics_is_said_without_its_password() -> None:
    dont_care_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_address = "prometheus.invalid:9090/prometheus"

    Scenario() \
        .given(
            settings := as_handed(PrometheusSettings)(
                prometheus_base_url=f"http://bobi:{SOME_PASSWORD}@{some_address}"
            )
        ) \
        .when(
            attempting(lambda: Prometheus(
                settings,
                reported_by=SOME_SERVICE
            )(SOME_OTHER_SERVICE, dont_care_minute, dont_care_minute, rule_series=None))
        ) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            the_error_mentioned(f"[http://{some_address}]"),
            the_logged_error_left_out(SOME_PASSWORD)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("settings", "reported_by"), [
    pytest.param(WATCHING_SEVERAL_SERVICES, SOME_SERVICE, id="a-label-tells-them-apart"),
    pytest.param(WATCHING_ONE_SERVICE, None, id="nobody-said-whose-they-are")
])
def test_a_service_is_read_where_nothing_says_the_metrics_are_anothers(
    settings: PrometheusSettings, reported_by: str | None
) -> None:
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)

    Scenario() \
        .when(
            lambda: Prometheus(
                settings,
                transport=httpx2.MockTransport(
                    _a_prometheus_answering_whatever_it_is_asked(some_minute)
                ),
                reported_by=reported_by
            )(SOME_OTHER_SERVICE, some_minute, some_minute, rule_series=None)
        ) \
        .then(_the_buckets_were_for([to_iso(some_minute)]))


@pytest.mark.unit
def test_a_minutes_samples_become_that_minutes_bucket() -> None:
    # A sample at `t` describes the minute that ended at `t` - Prometheus's own
    # convention for a `[1m]` range - so the bucket it fills is the one that
    # began a minute earlier. Each field comes from its own query; the
    # whole-number fields are rounded, because `* 1000` on a float answers
    # 119.99999999999999 for a latency the service measured as 120.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    its_end = (some_minute + timedelta(minutes=1)).timestamp()

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                QUERY_FOR["error_rate"]: [(its_end, "0.015")],
                QUERY_FOR["p50_ms"]: [(its_end, "120.00000000000001")],
                QUERY_FOR["p95_ms"]: [(its_end, "339.99999999999994")],
                QUERY_FOR["p99_ms"]: [(its_end, "610")],
                QUERY_FOR["request_volume"]: [(its_end, "1200")],
                QUERY_FOR["memory_used_bytes"]: [(its_end, "300000000")],
                QUERY_FOR["memory_limit_bytes"]: [(its_end, "512000000")],
                QUERY_FOR["process_start_time_seconds"]: [(its_end, "1759570000.25")],
                QUERY_FOR["cpu_used_cores"]: [(its_end, "0.75")],
                QUERY_FOR["cpu_limit_cores"]: [(its_end, "3")],
                QUERY_FOR["cache_hit_ratio"]: [(its_end, "0.9")]
            })
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute, rule_series=None)
        ) \
        .then(
            the_answer_was([
                MetricBucket(
                    bucket_id=some_minute,
                    error_rate=0.015,
                    p50_ms=120,
                    p95_ms=340,
                    p99_ms=610,
                    request_volume=1200,
                    memory_used_bytes=300_000_000,
                    memory_limit_bytes=512_000_000,
                    process_start_time_seconds=1759570000.25,
                    cpu_used_cores=0.75,
                    cpu_limit_cores=3.0,
                    cache_hit_ratio=0.9
                )
            ])
        )


@pytest.mark.unit
def test_a_minute_missing_a_reading_every_bucket_needs_is_not_reported() -> None:
    # Not reported, rather than reported as zero: a bucket of zeros describes a
    # shop serving nothing, and a reader who could not tell that from a minute
    # nobody heard about would diagnose the second as the first.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    the_next_minute = some_minute + timedelta(minutes=1)
    dont_care_reading = "1"

    Scenario() \
        .given(
            samples := {
                **{
                    query: [(_the_end_of(some_minute), dont_care_reading),
                            (_the_end_of(the_next_minute), dont_care_reading)]
                    for query in QUERY_FOR.values()
                },
                QUERY_FOR["error_rate"]: [(_the_end_of(some_minute), dont_care_reading)]
            }
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(_a_prometheus_answering(samples)),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, the_next_minute, rule_series=None)
        ) \
        .then(
            _the_buckets_were_for([to_iso(some_minute)])
        )


@pytest.mark.unit
def test_a_minute_before_a_services_first_failure_failed_nothing() -> None:
    # A counter labelled with a status is not exported before its first count, so
    # until a service fails, its error rate is answered with nothing. Every calm
    # minute was dropped with it, and the incident was judged on its own minutes.
    a_calm_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    the_first_to_fail = a_calm_minute + timedelta(minutes=1)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                _no_error_rate_in(a_calm_minute, then_failing_in=the_first_to_fail)
                | {WHAT_WAS_ANSWERED_WITHOUT_FAILING: [(_the_end_of(a_calm_minute), "200"),
                                                       (_the_end_of(the_first_to_fail), "140")]}
            )
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_calm_minute, the_first_to_fail, rule_series=None)
        ) \
        .then(
            _the_error_rates_were({to_iso(a_calm_minute): 0.0,
                                   to_iso(the_first_to_fail): float(SOME_ERROR_RATE)})
        )


@pytest.mark.unit
@pytest.mark.parametrize(("volume", "answered_without_failing"), [
    pytest.param("200", None, id="requests counted by another label"),
    pytest.param("200", "0", id="requests that minute counted by another label"),
    pytest.param("0", "0", id="no requests")
])
def test_a_minute_nothing_says_failed_nothing_is_not_reported(
    volume: str, answered_without_failing: str | None
) -> None:
    # A service counting its failures under another label is out of this query's
    # sight, and a minute that served nobody failed nobody: neither is a minute
    # that went well.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    the_next_minute = a_minute + timedelta(minutes=1)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                _no_error_rate_in(a_minute, then_failing_in=the_next_minute)
                | {QUERY_FOR["request_volume"]: [(_the_end_of(a_minute), volume),
                                                 (_the_end_of(the_next_minute), "200")],
                   WHAT_WAS_ANSWERED_WITHOUT_FAILING: (
                       [] if answered_without_failing is None
                       else [(_the_end_of(a_minute), answered_without_failing)]
                   )}
            )
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, the_next_minute, rule_series=None)
        ) \
        .then(
            _the_buckets_were_for([to_iso(the_next_minute)])
        )


@pytest.mark.unit
def test_where_the_requests_cannot_be_read_nothing_else_is_asked() -> None:
    # A minute that has requests and no error rate failed nothing, which holds only
    # where its requests were read first. Asked beside them, a minute that ended between
    # the two answers would be read as one that failed nothing.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    asked: Kept[httpx2.Request] = Kept()

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                _every_fixed_query_answering_for(some_minute), asked=asked,
                refusing=QUERY_FOR["request_volume"]
            )
        ) \
        .when(attempting(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute, rule_series=None)
        )) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            _the_queries_asked_were([QUERY_FOR["request_volume"]], asked)
        ))


@pytest.mark.unit
def test_every_other_figure_and_the_rules_series_are_asked_for_at_once() -> None:
    # One after another, a Prometheus that is slow is waited for once for each.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_rule_query = SeriesQuery("avg(categoriser_confident_ratio)")
    everything_but_the_requests = {*QUERY_FOR.values(), some_rule_query} - {
        QUERY_FOR["request_volume"]
    }

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering_none_before_all_are_asked(
                {
                    **_every_fixed_query_answering_for(some_minute),
                    some_rule_query: [(_the_end_of(some_minute), "0.4")]
                },
                waiting_for=len(everything_but_the_requests),
                these=lambda request: request.url.params[QUERY] in everything_but_the_requests
            )
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute, rule_series=RuleSeries(
                query=some_rule_query, worse_when="below"
            ))
        ) \
        .then(all_of(
            _the_buckets_were_for([to_iso(some_minute)]),
            _every_bucket_carried(RuleReading(value=0.4, worse_when="below"))
        ))


@pytest.mark.unit
def test_the_figures_a_window_lacks_are_looked_for_at_once() -> None:
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    the_windows_first_end = _the_end_of(some_minute)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering_none_before_all_are_asked(
                {QUERY_FOR[field]: [(_the_end_of(some_minute - timedelta(hours=1)), "1")]
                 for field in EVERY_SERVICE_HAS_HAD},
                waiting_for=len(EVERY_SERVICE_HAS_HAD),
                these=lambda request: float(request.url.params[START]) < the_windows_first_end
            )
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute, rule_series=None)
        ) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_of_several_figures_that_cannot_be_read_it_is_the_first_that_is_said() -> None:
    # Said by the order the answers came in, one outage would be told differently at
    # every look.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)

    Scenario() \
        .given(
            prometheus := _a_prometheus_refusing(
                QUERY_FOR["p50_ms"], only_after=QUERY_FOR["p95_ms"],
                answering=_every_fixed_query_answering_for(some_minute)
            )
        ) \
        .when(attempting(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute, rule_series=None)
        )) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            the_error_mentioned(QUERY_FOR["p50_ms"]),
            _the_error_never_mentioned(QUERY_FOR["p95_ms"])
        ))


@pytest.mark.unit
def test_every_question_is_asked_within_its_callers_context() -> None:
    # What is traced or logged of one belongs to the look that asked it.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_look = "kuki's"
    asked_within: Kept[str] = Kept()
    answering = _a_prometheus_answering(_every_fixed_query_answering_for(some_minute))

    def prometheus(request: httpx2.Request) -> httpx2.Response:
        asked_within.take(WHOSE_LOOK.get())

        return answering(request)

    def a_look() -> list[MetricBucket]:
        WHOSE_LOOK.set(some_look)

        return Prometheus(
            WATCHING_ONE_SERVICE,
            transport=httpx2.MockTransport(prometheus),
            reported_by=SOME_SERVICE
        )(SOME_SERVICE, some_minute, some_minute, rule_series=None)

    Scenario() \
        .given(prometheus) \
        .when(lambda: copy_context().run(a_look)) \
        .then(_every_question_was_asked_within(some_look, asked_within))


@pytest.mark.unit
@pytest.mark.parametrize("others_before_it", range(len(QUERY_FOR) - 1))
def test_a_minute_that_can_be_read_only_partway_through_is_not_said_to_have_failed_nothing(
    others_before_it: int
) -> None:
    # A field is a question of its own, so a minute Prometheus can first answer
    # for between two of them has some fields and not others. Its error rate missing
    # for that reason says nothing about its failures. The requests are answered
    # before any other, and so are always among those that lack it.
    the_requests = QUERY_FOR["request_volume"]
    the_others = [query for query in QUERY_FOR.values() if query != the_requests]
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    a_failing_minute = a_minute + timedelta(minutes=1)
    dont_care_reading = "1"

    Scenario() \
        .given(
            prometheus := _a_prometheus_that_can_read(
                a_failing_minute,
                but_not_by={the_requests, *the_others[:others_before_it]},
                samples={query: [(_the_end_of(minute), dont_care_reading)
                                 for minute in (a_minute, a_failing_minute)]
                         for query in (*QUERY_FOR.values(), WHAT_WAS_ANSWERED_WITHOUT_FAILING)}
            )
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_failing_minute, rule_series=None)
        ) \
        .then(
            _the_buckets_were_for([to_iso(a_minute)])
        )


@pytest.mark.unit
def test_a_minute_before_the_first_failure_is_the_rules_reading_too() -> None:
    # A rule on the error rate itself is given that field's own readings, so it
    # would lose the same calm minutes.
    a_calm_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(a_calm_minute),
                QUERY_FOR["error_rate"]: [],
                WHAT_WAS_ANSWERED_WITHOUT_FAILING: [(_the_end_of(a_calm_minute), "200")]
            })
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_calm_minute, a_calm_minute,
              rule_series=RuleSeries(query=SeriesQuery(QUERY_FOR["error_rate"]),
                                     worse_when="above"))
        ) \
        .then(
            _every_bucket_carried(RuleReading(value=0.0, worse_when="above"))
        )


@pytest.mark.unit
def test_a_window_with_an_error_rate_in_every_minute_is_asked_nothing_more() -> None:
    # A stand-in for Prometheus refuses an expression it does not know, so the
    # question is put only where a minute with requests lacks the reading.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    a_minute_with_no_requests = a_minute + timedelta(minutes=1)
    asked: Kept[httpx2.Request] = Kept()

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(a_minute),
                QUERY_FOR["request_volume"]: [(_the_end_of(a_minute), "200"),
                                              (_the_end_of(a_minute_with_no_requests), "0")]
            }, asked=asked)
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute_with_no_requests, rule_series=None)
        ) \
        .then(
            _the_queries_asked_were(QUERY_FOR.values(), asked)
        )


@pytest.mark.unit
@pytest.mark.parametrize("field", [
    field for field in EVERY_SERVICE_HAS_HAD if field not in MAY_GO_UNREPORTED
])
def test_a_figure_that_never_existed_is_an_error_naming_it_and_its_query(field: str) -> None:
    # A service that counts its requests under another name is up and well, and
    # every minute of it lacks this figure. Dropped in silence, it would be read
    # as a service nobody heard from.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(a_minute),
                QUERY_FOR[field]: []
            })
        ) \
        .when(
            attempting(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None))
        ) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            the_error_mentioned(SOME_SERVICE),
            the_error_mentioned(field),
            the_error_mentioned(QUERY_FOR[field]),
            # Prometheus's own interval is a minute, which leaves a rate over one a
            # single sample: named right, reported, and answered with nothing.
            the_error_mentioned("scraped too seldom")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("figure", sorted(MAY_GO_UNREPORTED))
def test_a_service_with_a_figure_nobody_reports_is_read_by_everything_else(
    caplog: pytest.LogCaptureFixture, figure: str
) -> None:
    # The platform's exporter reports it and not the service, so a platform that runs
    # none is no reason to know nothing of the service's errors and its latencies. One
    # asked for by the wrong name looks the same, and the log alone tells whoever set it.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(a_minute),
                QUERY_FOR[figure]: []
            })
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None)
        ) \
        .then(all_of(
            _the_only_bucket_left_absent([figure]),
            one_record_was_logged(
                caplog, "metrics_source.prometheus_adapter", logging.WARNING,
                A_FIGURE_NOBODY_REPORTS,
                values={
                    "service": SOME_SERVICE,
                    "figure": figure,
                    "query": QUERY_FOR[figure],
                    "looked_in_the_days_to": [to_iso(a_minute + timedelta(minutes=1))],
                    "names_are_set_in": ["PROMETHEUS_QUERIES", "PROMETHEUS_SERVICE_LABEL"]
                }
            )
        ))


@pytest.mark.unit
def test_a_minute_whose_cpu_went_unreported_is_reported_beside_one_whose_did_not(
    caplog: pytest.LogCaptureFixture
) -> None:
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    a_minute_without_it = a_minute + timedelta(minutes=1)
    dont_care_reading = "1"

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **{query: [(_the_end_of(a_minute), dont_care_reading),
                           (_the_end_of(a_minute_without_it), dont_care_reading)]
                   for query in QUERY_FOR.values()},
                QUERY_FOR["cpu_used_cores"]: [(_the_end_of(a_minute), dont_care_reading)]
            })
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute_without_it, rule_series=None)
        ) \
        .then(all_of(
            _the_buckets_were_for([to_iso(a_minute), to_iso(a_minute_without_it)]),
            _the_cpu_uses_were([float(dont_care_reading), None]),
            _nothing_was_logged(caplog)
        ))


@pytest.mark.unit
def test_an_old_window_is_empty_and_warned_of_where_today_lacks_the_cpu_alone(
    caplog: pytest.LogCaptureFixture
) -> None:
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    months_later = a_minute + timedelta(days=90)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(months_later - timedelta(hours=1)),
                QUERY_FOR["cpu_used_cores"]: []
            })
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE,
                now=lambda: months_later
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None)
        ) \
        .then(all_of(
            the_answer_was([]),
            one_record_was_logged(
                caplog, "metrics_source.prometheus_adapter", logging.WARNING,
                A_FIGURE_NOBODY_REPORTS,
                values={"looked_in_the_days_to": [to_iso(a_minute + timedelta(minutes=1)),
                                                  to_iso(months_later)]}
            )
        ))


@pytest.mark.unit
def test_a_service_only_whose_cpu_is_reported_is_an_error_naming_everything_else() -> None:
    # The platform heard from it, so it is up, and every name of its own is wrong.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    everything_else = [field for field in EVERY_SERVICE_HAS_HAD if field != "cpu_used_cores"]

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                QUERY_FOR["cpu_used_cores"]: [(_the_end_of(a_minute), "0.75")]
            })
        ) \
        .when(
            attempting(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None))
        ) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            *(the_error_mentioned(QUERY_FOR[field]) for field in everything_else),
            _the_error_never_mentioned(QUERY_FOR["cpu_used_cores"])
        ))


@pytest.mark.unit
def test_every_figure_that_never_existed_is_named_at_once() -> None:
    # Named one at a time, each would be learned of only once the one before it
    # was put right.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(a_minute),
                QUERY_FOR["p95_ms"]: [],
                QUERY_FOR["cpu_used_cores"]: []
            })
        ) \
        .when(
            attempting(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None))
        ) \
        .then(all_of(
            the_error_mentioned(QUERY_FOR["p95_ms"]),
            the_error_mentioned(QUERY_FOR["cpu_used_cores"])
        ))


@pytest.mark.unit
def test_an_idle_service_is_one_no_minute_of_which_can_be_read() -> None:
    # Nothing was asked of it, so its quantiles and its error rate are `NaN`
    # all along. Its series are there, and named right.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    no_number_for = ("error_rate", "p50_ms", "p95_ms", "p99_ms")

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(a_minute),
                QUERY_FOR["request_volume"]: [(_the_end_of(a_minute), "0")],
                **{QUERY_FOR[field]: [(_the_end_of(a_minute), "NaN")] for field in no_number_for}
            })
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None)
        ) \
        .then(
            the_answer_was([])
        )


@pytest.mark.unit
@pytest.mark.parametrize("gone", [
    pytest.param(tuple(QUERY_FOR), id="a-service-that-is-down"),
    pytest.param(("p50_ms", "p95_ms", "p99_ms"), id="metrics-a-deploy-renamed")
])
def test_figures_that_were_there_and_are_gone_are_an_incident_and_not_an_error(
    gone: Sequence[str]
) -> None:
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    an_hour_before = a_minute - timedelta(hours=1)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(a_minute),
                **{QUERY_FOR[field]: [(_the_end_of(an_hour_before), "1")] for field in gone}
            })
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None)
        ) \
        .then(
            the_answer_was([])
        )


@pytest.mark.unit
def test_a_figure_the_window_lacks_is_looked_for_over_the_day_the_window_ends() -> None:
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    the_window_ends_in = a_minute + timedelta(minutes=30)
    asked: Kept[httpx2.Request] = Kept()

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(a_minute),
                QUERY_FOR["p95_ms"]: [(_the_end_of(a_minute - timedelta(hours=1)), "1")]
            }, asked=asked)
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, the_window_ends_in, rule_series=None)
        ) \
        .then(
            _one_question_was(QUERY_FOR["p95_ms"],
                              start=_the_end_of(the_window_ends_in - A_DAY),
                              end=_the_end_of(the_window_ends_in),
                              of=asked)
        )


@pytest.mark.unit
def test_a_window_nothing_is_left_of_is_empty_where_every_figure_is_answered_today(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Its samples aged out, or were never taken: every query is named right, and
    # nobody has anything to put right.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    months_later = a_minute + timedelta(days=90)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                _every_fixed_query_answering_for(months_later - timedelta(hours=1))
            )
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE,
                now=lambda: months_later
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None)
        ) \
        .then(all_of(
            the_answer_was([]),
            _nothing_was_logged(caplog)
        ))


@pytest.mark.unit
def test_figures_no_day_near_the_window_has_are_looked_for_over_the_day_up_to_now() -> None:
    # A range of its own: one that ran from the window to now would hold more points
    # than Prometheus answers with.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    months_later = a_minute + timedelta(days=90)
    some_seconds = timedelta(seconds=40)
    asked: Kept[httpx2.Request] = Kept()

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                _every_fixed_query_answering_for(months_later - timedelta(hours=1)), asked=asked
            )
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE,
                now=lambda: months_later + some_seconds
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None)
        ) \
        .then(
            _one_question_was(QUERY_FOR["cpu_used_cores"],
                              start=(months_later - A_DAY).timestamp(),
                              end=months_later.timestamp(),
                              of=asked)
        )


@pytest.mark.unit
def test_a_window_no_figure_is_answered_for_then_or_today_is_empty_and_warned_of(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Nobody heard from the service, which is what an empty window says. One whose
    # names are all wrong looks the same, and the log alone can tell whoever set them.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    months_later = a_minute + timedelta(days=90)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({})
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE,
                now=lambda: months_later
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None)
        ) \
        .then(all_of(
            the_answer_was([]),
            _the_service_was_warned_of(
                caplog, looked_in_the_days_to=[a_minute + timedelta(minutes=1), months_later]
            )
        ))


@pytest.mark.unit
def test_the_address_a_silent_service_is_warned_of_at_carries_no_password(
    caplog: pytest.LogCaptureFixture
) -> None:
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_address = "prometheus.invalid:9090/prometheus"

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({}),
            settings := as_handed(PrometheusSettings)(
                prometheus_base_url=f"http://bobi:some-password@{some_address}"
            )
        ) \
        .when(
            lambda: Prometheus(
                settings,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None)
        ) \
        .then(
            one_record_was_logged(caplog, "metrics_source.prometheus_adapter", logging.WARNING,
                                  NO_METRICS_OF_THE_SERVICE,
                                  values={"address": f"http://{some_address}"})
        )


@pytest.mark.unit
def test_a_service_scraped_once_a_minute_is_an_error_naming_its_rates() -> None:
    # A rate over a minute needs two samples in it and finds one, so every rate is
    # empty beside gauges that answer.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    rates = ["request_volume", "cpu_used_cores"]
    gauges = [field for field in EVERY_SERVICE_HAS_HAD if field not in rates]

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(a_minute),
                **{QUERY_FOR[field]: [] for field in [*rates, "error_rate"]}
            })
        ) \
        .when(
            attempting(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None))
        ) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            *(the_error_mentioned(QUERY_FOR[field]) for field in rates),
            *(_the_error_never_mentioned(QUERY_FOR[field]) for field in gauges)
        ))


@pytest.mark.unit
def test_of_a_window_nothing_is_left_of_only_the_figure_today_lacks_is_named() -> None:
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    months_later = a_minute + timedelta(days=90)
    answered_today = [field for field in EVERY_SERVICE_HAS_HAD if field != "p99_ms"]

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(months_later - timedelta(hours=1)),
                QUERY_FOR["p99_ms"]: []
            })
        ) \
        .when(
            attempting(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE,
                now=lambda: months_later
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None))
        ) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            the_error_mentioned(QUERY_FOR["p99_ms"]),
            *(_the_error_never_mentioned(QUERY_FOR[field]) for field in answered_today)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("before_the_window", [
    pytest.param(timedelta(0), id="in-the-window"),
    pytest.param(timedelta(hours=1), id="in-the-day-before-it")
])
def test_a_figure_missing_beside_one_that_was_there_is_an_error_whatever_today_answers(
    before_the_window: timedelta
) -> None:
    # The samples of that day are held, so the one missing among them did not age
    # out: it was not reported, or was under another name.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    months_later = a_minute + timedelta(days=90)
    dont_care_reading = "1"
    today = (_the_end_of(months_later - timedelta(hours=1)), dont_care_reading)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **{query: [today] for query in QUERY_FOR.values()},
                QUERY_FOR["request_volume"]: [
                    (_the_end_of(a_minute - before_the_window), dont_care_reading), today
                ]
            })
        ) \
        .when(
            attempting(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE,
                now=lambda: months_later
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None))
        ) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            the_error_mentioned(QUERY_FOR["cpu_used_cores"]),
            _the_error_never_mentioned(QUERY_FOR["request_volume"])
        ))


@pytest.mark.unit
def test_requests_counted_under_no_code_are_an_error_though_today_s_are_counted_under_one(
) -> None:
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    months_later = a_minute + timedelta(days=90)
    today = _the_end_of(months_later - timedelta(hours=1))

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                _every_fixed_query_answering_for(a_minute)
                | {QUERY_FOR["error_rate"]: [(today, SOME_ERROR_RATE)],
                   WHAT_WAS_ANSWERED_WITHOUT_FAILING: [(today, "200")]}
            )
        ) \
        .when(
            attempting(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE,
                now=lambda: months_later
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None))
        ) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            the_error_mentioned(QUERY_FOR["error_rate"]),
            the_error_mentioned(WHAT_WAS_ANSWERED_WITHOUT_FAILING)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("into_the_minute", [
    pytest.param(timedelta(0), id="as-its-last-minute-begins"),
    pytest.param(timedelta(seconds=30), id="within-its-last-minute"),
    pytest.param(timedelta(seconds=60), id="as-its-last-minute-ends"),
    pytest.param(timedelta(seconds=90), id="within-the-minute-after")
])
def test_a_window_that_ends_now_is_looked_for_over_one_day_and_no_other(
    into_the_minute: timedelta, caplog: pytest.LogCaptureFixture
) -> None:
    # The day it ends is the day up to now, and has just been asked for.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    asked: Kept[httpx2.Request] = Kept()

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({}, asked=asked)
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE,
                now=lambda: a_minute + into_the_minute
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None)
        ) \
        .then(all_of(
            the_answer_was([]),
            _the_service_was_warned_of(
                caplog, looked_in_the_days_to=[a_minute + timedelta(minutes=1)]
            ),
            _the_queries_asked_were(
                [*QUERY_FOR.values(), *(QUERY_FOR[field] for field in EVERY_SERVICE_HAS_HAD)],
                asked
            )
        ))


@pytest.mark.unit
def test_requests_counted_under_no_code_at_all_are_an_error_naming_both_queries() -> None:
    # Served, and neither failed nor answered without failing: the service counts
    # its answers by another label. Every minute of it lacks an error rate, so in
    # silence it would be one nobody heard from.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                _every_fixed_query_answering_for(a_minute) | {QUERY_FOR["error_rate"]: []}
            )
        ) \
        .when(
            attempting(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None))
        ) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            the_error_mentioned(QUERY_FOR["error_rate"]),
            the_error_mentioned(WHAT_WAS_ANSWERED_WITHOUT_FAILING)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("query", "answered"), [
    pytest.param(QUERY_FOR["error_rate"], "0.1", id="an-error-rate"),
    pytest.param(QUERY_FOR["error_rate"], "NaN", id="an-error-rate-that-is-no-number"),
    pytest.param(WHAT_WAS_ANSWERED_WITHOUT_FAILING, "200", id="requests-that-did-not-fail")
])
def test_requests_counted_under_a_code_within_the_day_are_no_error(
    query: str, answered: str
) -> None:
    # A deploy renamed the label, or it was idle: named right, and left unread.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    an_hour_before = a_minute - timedelta(hours=1)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                _every_fixed_query_answering_for(a_minute)
                | {QUERY_FOR["error_rate"]: []}
                | {query: [(_the_end_of(an_hour_before), answered)]}
            )
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None)
        ) \
        .then(
            the_answer_was([])
        )


@pytest.mark.unit
def test_a_window_that_read_an_error_rate_before_its_last_day_is_no_error() -> None:
    # Longer than the day a figure is looked for over, and it was in the window.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    two_days_before = a_minute - timedelta(days=2)
    dont_care_reading = "1"

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                {query: [(_the_end_of(two_days_before), dont_care_reading),
                         (_the_end_of(a_minute), dont_care_reading)]
                 for query in QUERY_FOR.values()}
                | {QUERY_FOR["error_rate"]: [(_the_end_of(two_days_before), SOME_ERROR_RATE)]}
            )
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, two_days_before, a_minute, rule_series=None)
        ) \
        .then(
            _the_buckets_were_for([to_iso(two_days_before)])
        )


@pytest.mark.unit
def test_a_declared_query_is_asked_in_place_of_its_figures_own() -> None:
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    asked: Kept[httpx2.Request] = Kept()

    Scenario() \
        .given(
            settings := _declaring({"p95_ms": "max(kuki_latency_ms{quantile='0.95',<service>})"})
        ) \
        .when(
            lambda: Prometheus(
                settings,
                transport=httpx2.MockTransport(
                    _a_prometheus_answering_whatever_it_is_asked(a_minute, asked=asked)
                ),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None)
        ) \
        .then(
            _the_queries_asked_were(
                (QUERY_FOR | {"p95_ms": "max(kuki_latency_ms{quantile='0.95'})"}).values(), asked
            )
        )


# A declared query by where the mark is in it, as it is asked where no label tells
# the services apart, and for `SOME_SERVICE` where one does.
EVERY_PLACE_OF_THE_MARK = [
    pytest.param("max(kuki{<service>})", "max(kuki)",
                 'max(kuki{namespace="kukibuki-service"})', id="alone"),
    pytest.param("max(kuki{<service>,q='1'})", "max(kuki{q='1'})",
                 "max(kuki{namespace=\"kukibuki-service\",q='1'})", id="first"),
    pytest.param("max(kuki{q='1',<service>})", "max(kuki{q='1'})",
                 "max(kuki{q='1',namespace=\"kukibuki-service\"})", id="last"),
    pytest.param("max(kuki{q='1' , <service>, r='2'})", "max(kuki{q='1', r='2'})",
                 "max(kuki{q='1' , namespace=\"kukibuki-service\", r='2'})",
                 id="between-with-spaces"),
    pytest.param("max(kuki{ <service> })", "max(kuki)",
                 'max(kuki{ namespace="kukibuki-service" })', id="alone-with-spaces"),
    pytest.param("sum(kuki{<service>}) / sum(buki{q='1',<service>})",
                 "sum(kuki) / sum(buki{q='1'})",
                 "sum(kuki{namespace=\"kukibuki-service\"})"
                 " / sum(buki{q='1',namespace=\"kukibuki-service\"})", id="twice")
]


@pytest.mark.unit
@pytest.mark.parametrize(("declared", "for_every_series", "for_one_service"),
                         EVERY_PLACE_OF_THE_MARK)
@pytest.mark.parametrize("label", ["", SOME_SERVICE_LABEL])
def test_the_mark_is_where_the_services_matcher_goes(
    declared: str, for_every_series: str, for_one_service: str, label: str
) -> None:
    # With no label there is nothing to put there, and a comma left behind is a
    # query Prometheus refuses.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    asked: Kept[httpx2.Request] = Kept()

    Scenario() \
        .given(settings := _declaring({"p95_ms": declared}, label=label)) \
        .when(
            lambda: Prometheus(
                settings,
                transport=httpx2.MockTransport(
                    _a_prometheus_answering_whatever_it_is_asked(a_minute, asked=asked)
                ),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None)
        ) \
        .then(
            _one_of_the_queries_asked_was(for_one_service if label else for_every_series, asked)
        )


@pytest.mark.unit
def test_a_services_name_goes_into_a_declared_query_as_promql_reads_it() -> None:
    a_service_whose_name_needs_quoting = 'the "old" \\ one'
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    asked: Kept[httpx2.Request] = Kept()

    Scenario() \
        .given(
            settings := _declaring({"p95_ms": "max(kuki{<service>})"}, label=SOME_SERVICE_LABEL)
        ) \
        .when(
            lambda: Prometheus(
                settings,
                transport=httpx2.MockTransport(
                    _a_prometheus_answering_whatever_it_is_asked(a_minute, asked=asked)
                ),
                reported_by=None
            )(a_service_whose_name_needs_quoting, a_minute, a_minute, rule_series=None)
        ) \
        .then(
            _one_of_the_queries_asked_was(
                r'max(kuki{namespace="the \"old\" \\ one"})', asked
            )
        )


@pytest.mark.unit
def test_a_declared_query_that_never_answered_is_the_one_the_error_names() -> None:
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)

    Scenario() \
        .given(
            settings := _declaring({"p95_ms": "max(kuki{<service>})"}),
            prometheus := _a_prometheus_answering(_every_fixed_query_answering_for(a_minute))
        ) \
        .when(
            attempting(lambda: Prometheus(
                settings,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute, rule_series=None))
        ) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            the_error_mentioned("p95_ms, asked for by [max(kuki)]")
        ))


@pytest.mark.unit
def test_a_declared_query_that_marks_no_service_is_never_read_as_an_undeclared_services() -> None:
    # A label is named, and this query does not carry it: asked about another
    # service, it would answer with the declared one's figure.
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    asked: Kept[httpx2.Request] = Kept()

    Scenario() \
        .given(
            settings := _declaring({"cpu_used_cores": "sum(kuki_cpu)"}, label=SOME_SERVICE_LABEL)
        ) \
        .when(
            attempting(lambda: Prometheus(
                settings,
                transport=httpx2.MockTransport(
                    _a_prometheus_answering_whatever_it_is_asked(a_minute, asked=asked)
                ),
                reported_by=SOME_SERVICE
            )(SOME_OTHER_SERVICE, a_minute, a_minute, rule_series=None))
        ) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            the_error_mentioned(f"[{SOME_OTHER_SERVICE}]"),
            the_error_mentioned("cpu_used_cores"),
            lambda dont_care: nothing_was_collected(asked)(None)
        ))


@pytest.mark.unit
def test_a_rule_over_a_declared_query_is_given_that_figures_reading() -> None:
    a_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_latency = 240
    asked: Kept[httpx2.Request] = Kept()

    Scenario() \
        .given(
            settings := _declaring({"p95_ms": "max(kuki{<service>})"}),
            prometheus := _a_prometheus_answering(
                _every_fixed_query_answering_for(a_minute)
                | {"max(kuki)": [(_the_end_of(a_minute), str(some_latency))]}, asked=asked)
        ) \
        .when(
            lambda: Prometheus(
                settings,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, a_minute, a_minute,
              rule_series=RuleSeries(SeriesQuery("max( kuki )"), worse_when="above"))
        ) \
        .then(
            _every_bucket_carried(RuleReading(value=some_latency, worse_when="above")),
            _the_queries_asked_were((QUERY_FOR | {"p95_ms": "max(kuki)"}).values(), asked)
        )


@pytest.mark.unit
def test_a_rule_over_a_declared_query_measures_what_that_figure_does() -> None:
    Scenario() \
        .given(settings := _declaring({"p95_ms": "max(kuki{<service>})"})) \
        .when(lambda: Prometheus(settings, reported_by=None).classify(
            SOME_SERVICE,
            SeriesQuery("max(kuki)")
        )) \
        .then(_it_measures(Measure.LATENCY))


@pytest.mark.unit
def test_a_series_a_service_does_not_expose_is_reported_as_absent() -> None:
    # A service that sets no limit and keeps no cache exposes no series for
    # either, and Prometheus answers an empty result. Absent is what `None`
    # says; a zero would be a limit of nothing, or a cache that never hits.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    dont_care_reading = "1"
    not_exposed = ("memory_limit_bytes", "cpu_limit_cores", "cache_hit_ratio")

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                query: [(_the_end_of(some_minute), dont_care_reading)]
                for field, query in QUERY_FOR.items()
                if field not in not_exposed
            })
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute, rule_series=None)
        ) \
        .then(
            _the_only_bucket_left_absent(not_exposed)
        )


@pytest.mark.unit
def test_a_memory_limit_of_nought_is_no_limit() -> None:
    # What cAdvisor reports of a container with no limit set. Kept, the page said a
    # service was using 190 MB of 0 MB, and a model was told it was over its limit.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(some_minute),
                QUERY_FOR["memory_limit_bytes"]: [(_the_end_of(some_minute), "0")]
            })
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute, rule_series=None)
        ) \
        .then(
            _the_only_bucket_left_absent(["memory_limit_bytes"])
        )


@pytest.mark.unit
def test_a_cache_that_only_misses_is_not_read_as_no_cache() -> None:
    # Nought is a reading here, where a memory limit's is none: a cache that stopped
    # answering is what an incident may be about.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(some_minute),
                QUERY_FOR["cache_hit_ratio"]: [(_the_end_of(some_minute), "0")]
            })
        ) \
        .when(
            lambda: [bucket.cache_hit_ratio for bucket in Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute, rule_series=None)]
        ) \
        .then(
            the_answer_was([0.0])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("field", "answered"), [
    ("p95_ms", "NaN"),
    ("p95_ms", "+Inf"),
    ("error_rate", "NaN")
], ids=["a-quantile-nothing-was-observed-by", "a-latency-of-infinity",
        "a-ratio-over-no-requests"])
def test_a_minute_a_needed_reading_of_which_is_no_number_is_not_reported(field: str,
                                                                         answered: str) -> None:
    # Prometheus's arithmetic is IEEE 754's: a summary nothing was observed by
    # exports NaN for every quantile, and a ratio over a minute with no requests
    # answers NaN. A latency of that failed the whole window's read, rounded to
    # a whole number; an error rate of it was judged, and NaN compares false
    # with every line. No number is no reading, and the minute is one missing it.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    the_next_minute = some_minute + timedelta(minutes=1)

    Scenario() \
        .given(
            samples := {
                **{query: [(_the_end_of(some_minute), "1"), (_the_end_of(the_next_minute), "1")]
                   for query in QUERY_FOR.values()},
                QUERY_FOR[field]: [(_the_end_of(some_minute), "1"),
                                   (_the_end_of(the_next_minute), answered)]
            }
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(_a_prometheus_answering(samples)),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, the_next_minute, rule_series=None)
        ) \
        .then(
            _the_buckets_were_for([to_iso(some_minute)])
        )


@pytest.mark.unit
def test_a_reading_that_is_no_number_where_a_series_may_be_absent_is_absent() -> None:
    # A cache that served nothing in a minute has no hit ratio for it, and
    # absent is what `None` says - not a ratio nobody can compare.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(some_minute),
                QUERY_FOR["cache_hit_ratio"]: [(_the_end_of(some_minute), "NaN")]
            })
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute, rule_series=None)
        ) \
        .then(
            _the_only_bucket_left_absent(["cache_hit_ratio"])
        )


def _the_cpu_uses_were(expected: list[float | None]) -> Assertion[list[MetricBucket]]:
    def assertion(buckets: list[MetricBucket]) -> bool:
        read = [bucket.cpu_used_cores for bucket in buckets]

        if read != expected:
            raise AssertionError(f"Expected the CPU in use to read {expected}, got {read}.")

        return True

    return assertion


def _the_only_bucket_left_absent(fields: Sequence[str]) -> Assertion[list[MetricBucket]]:
    def assertion(buckets: list[MetricBucket]) -> bool:
        if len(buckets) != 1:
            raise AssertionError(f"Expected one bucket, but {len(buckets)} came back.")

        present = {field: getattr(buckets[0], field) for field in fields
                   if getattr(buckets[0], field) is not None}

        if present:
            raise AssertionError(
                f"Expected {list(fields)} to be absent, but the bucket carried "
                f"{present}."
            )

        return True

    return assertion


@pytest.mark.unit
def test_the_window_is_asked_for_by_the_ends_of_its_minutes() -> None:
    # A sample at `t` describes the minute ending at `t`, so the window's
    # minutes are asked for by their ends. The first is the first minute to
    # begin inside the window - one beginning before it is not in it - and the
    # last is the minute the window ends in, unfinished or not: asking up to
    # its end is what lets a source that can report it do so.
    some_window_start = datetime(2026, 10, 4, 12, 0, 20, tzinfo=UTC)
    some_window_end = datetime(2026, 10, 4, 12, 7, 30, tzinfo=UTC)
    a_minute_in_it = datetime(2026, 10, 4, 12, 5, tzinfo=UTC)
    asked: Kept[httpx2.Request] = Kept()

    Scenario() \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(
                    _a_prometheus_answering_whatever_it_is_asked(a_minute_in_it, asked=asked)
                ),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_window_start, some_window_end, rule_series=None)
        ) \
        .then(
            _every_request_asked_from(
                _the_end_of(datetime(2026, 10, 4, 12, 1, tzinfo=UTC)),
                to=_the_end_of(datetime(2026, 10, 4, 12, 7, tzinfo=UTC)),
                of=asked
            )
        )


@pytest.mark.unit
def test_an_error_prometheus_reports_is_unavailability() -> None:
    # Prometheus refuses a query it cannot run with a status and an envelope
    # saying why. Read as an empty window, that would be a quiet service; it
    # has to arrive as "nobody could say", carrying Prometheus's own reason.
    some_window_start = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_window_end = some_window_start + timedelta(minutes=30)
    some_reason = "parse error at char 5: unexpected identifier"

    Scenario() \
        .when(
            attempting(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(
                    _a_prometheus_refusing_with(400, BAD_DATA, some_reason)
                ),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_window_start, some_window_end, rule_series=None))
        ) \
        .then(
            all_of(
                an_error_was_raised(MetricsSourceUnavailable),
                the_error_mentioned(some_reason)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("status", [302, 502])
def test_an_answer_that_is_not_prometheus_s_is_said_by_its_status_and_its_beginning(
    status: int
) -> None:
    # What a proxy in front of Prometheus answers with: its own page, or the way to where
    # a person signs in. Read as Prometheus's answer, a redirect is one in a shape nobody
    # can read; quoted whole, the page goes into the incident's record and the log.
    dont_care_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    the_beginning = "k" * 200
    a_page = the_beginning + "u" * 5_800

    Scenario() \
        .when(
            attempting(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(
                    lambda dont_care_request: httpx2.Response(status, text=a_page)
                ),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, dont_care_minute, dont_care_minute, rule_series=None))
        ) \
        .then(
            all_of(
                an_error_was_raised(MetricsSourceUnavailable),
                the_error_mentioned(f"with {status}: {the_beginning}"),
                the_logged_error_left_out(f"{the_beginning}u")
            )
        )


@pytest.mark.unit
def test_a_prometheus_nobody_can_reach_is_unavailability() -> None:
    # The transport's own error stops here: nothing above the adapter knows
    # what library asked.
    some_window_start = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_window_end = some_window_start + timedelta(minutes=30)

    Scenario() \
        .when(
            attempting(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(_a_prometheus_nobody_can_reach()),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_window_start, some_window_end, rule_series=None))
        ) \
        .then(
            an_error_was_raised(MetricsSourceUnavailable)
        )


@pytest.mark.unit
def test_a_request_that_failed_with_no_words_is_said_by_its_type() -> None:
    # As a timeout raised bare is. In its own words alone, the failure would stop at
    # its own colon.
    some_window_start = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_window_end = some_window_start + timedelta(minutes=30)

    Scenario() \
        .when(
            attempting(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(
                    _a_prometheus_nobody_can_reach(httpx2.ReadTimeout(""))
                ),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_window_start, some_window_end, rule_series=None))
        ) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            the_error_mentioned("could not be reached: ReadTimeout")
        ))


@pytest.mark.unit
def test_a_base_url_the_client_cannot_read_is_named_by_its_variable_and_not_repeated() -> None:
    # Refused by the client before anything is asked, and not as the settings were read.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)

    Scenario() \
        .given(
            settings := as_handed(PrometheusSettings)(
                prometheus_base_url=f"http://bobi:{SOME_PASSWORD}@{A_HOST_THE_CLIENT_CANNOT_READ}"
            )
        ) \
        .when(
            attempting(lambda: Prometheus(
                settings,
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute, rule_series=None))
        ) \
        .then(all_of(
            an_error_was_raised(MetricsSourceUnavailable),
            the_error_mentioned("PROMETHEUS_BASE_URL"),
            the_logged_error_left_out(SOME_PASSWORD)
        ))


@pytest.mark.unit
def test_a_base_url_whose_host_cannot_be_spelled_is_unavailability() -> None:
    # A deployment's typo, refused by the client before anything is asked - and
    # still a Prometheus nothing could be read from, so still the port's.
    some_window_start = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_window_end = some_window_start + timedelta(minutes=30)

    Scenario() \
        .given(
            settings := as_handed(PrometheusSettings)(
                prometheus_base_url=A_BASE_URL_WHOSE_HOST_CANNOT_BE_SPELLED
            )
        ) \
        .when(
            attempting(lambda: Prometheus(
                settings,
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_window_start, some_window_end, rule_series=None))
        ) \
        .then(
            an_error_was_raised(MetricsSourceUnavailable)
        )


@pytest.mark.unit
@pytest.mark.parametrize("answered", SHAPES_THIS_CANNOT_READ)
def test_an_answer_in_a_shape_this_cannot_read_is_unavailability(answered: dict[str, Any]) -> None:
    # "Nobody could say", as a refusal is, and said as Prometheus's answer -
    # never a raw error, which whoever asked would hear said by its type alone,
    # naming no Prometheus.
    some_window_start = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_window_end = some_window_start + timedelta(minutes=30)

    Scenario() \
        .when(
            attempting(on_a_small_stack(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(_a_prometheus_answering_every_query(**answered)),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_window_start, some_window_end, rule_series=None)))
        ) \
        .then(
            an_error_was_raised(MetricsSourceUnavailable)
        )


@pytest.mark.unit
def test_an_answer_in_a_shape_this_cannot_read_is_said_with_the_type_of_what_failed() -> None:
    # A `KeyError`'s own words are only the key it missed, and the key alone
    # says nothing of what went wrong.
    some_window_start = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_window_end = some_window_start + timedelta(minutes=30)

    Scenario() \
        .when(
            attempting(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(
                    _a_prometheus_answering_every_query(json={STATUS: SUCCESS})
                ),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_window_start, some_window_end, rule_series=None))
        ) \
        .then(
            _it_said(
                f"Prometheus answered in a shape this cannot read: {KeyError.__name__}: "
                f"{DATA!r}"
            )
        )


@pytest.mark.unit
def test_the_paging_rules_query_rides_on_the_buckets_with_its_direction() -> None:
    # The rule's own query is asked beside the fixed ones, and each minute it
    # answers for carries its reading - with the direction the rule judges it
    # in, so whatever reads the bucket next judges it the rule's way round.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_rule_query = SeriesQuery("avg(categoriser_confident_ratio)")

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(some_minute),
                some_rule_query: [(_the_end_of(some_minute), "0.41")]
            })
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute,
              rule_series=RuleSeries(query=some_rule_query, worse_when="below"))
        ) \
        .then(
            _every_bucket_carried(RuleReading(value=0.41, worse_when="below"))
        )


@pytest.mark.unit
def test_the_paging_rules_line_rides_on_the_buckets_with_its_reading() -> None:
    # Carried down from whoever read the rule, as the direction is, so the
    # reading can be judged against the line the rule pages past.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_rule_query = SeriesQuery("avg(categoriser_confident_ratio)")
    some_line = RuleLine(at=0.8, fires_on_it=False)

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(some_minute),
                some_rule_query: [(_the_end_of(some_minute), "0.41")]
            })
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute,
              rule_series=RuleSeries(query=some_rule_query, worse_when="below",
                                     line=some_line))
        ) \
        .then(
            _every_bucket_carried(RuleReading(value=0.41, worse_when="below", line=some_line))
        )


@pytest.mark.unit
@pytest.mark.parametrize("field", QUERY_FOR)
def test_a_rule_over_a_query_already_read_is_given_that_reading(field: str) -> None:
    # Asked a second time, a minute still moving answers a second figure, and
    # the page then gives one measurement as two. Laid out differently it is
    # the same query, and here it is how the double tells a second asking from
    # the first. The reading is the one Prometheus gave, not the whole number
    # some fields of a bucket are rounded to.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_reading = "0.9"
    some_reading_a_moment_later = "0.6"
    the_query_laid_out_differently = SeriesQuery(QUERY_FOR[field].replace("(", "(\n  "))

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(some_minute),
                QUERY_FOR[field]: [(_the_end_of(some_minute), some_reading)],
                the_query_laid_out_differently: [
                    (_the_end_of(some_minute), some_reading_a_moment_later)]
            })
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute,
              rule_series=RuleSeries(query=the_query_laid_out_differently,
                                     worse_when="above"))
        ) \
        .then(
            _every_bucket_carried(RuleReading(value=float(some_reading), worse_when="above"))
        )
    
    
@pytest.mark.unit
def test_a_rules_query_prometheus_refuses_leaves_the_fixed_window_intact() -> None:
    # The rule's query is somebody else's PromQL, and Prometheus may refuse it.
    # That costs the window its sixth series and nothing else: the five a
    # disproof rests on are still there, and the window reads as one with no
    # rule reading - which disproves nothing - rather than as no window at all.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_rule_query = SeriesQuery("avg(categoriser_confident_ratio)")

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                _every_fixed_query_answering_for(some_minute),
                refusing=some_rule_query
            )
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute,
              rule_series=RuleSeries(query=some_rule_query, worse_when="below"))
        ) \
        .then(
            all_of(
                _the_buckets_were_for([to_iso(some_minute)]),
                _every_bucket_carried(None)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("answered", SHAPES_THIS_CANNOT_READ)
def test_a_rules_query_answered_in_a_shape_this_cannot_read_leaves_the_fixed_window_intact(
    answered: dict[str, Any]
) -> None:
    # The same sixth series lost, and only it: an answer this cannot read
    # says no more about the rule than a refusal does.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_rule_query = SeriesQuery("avg(categoriser_confident_ratio)")

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                _every_fixed_query_answering_for(some_minute),
                unreadably=some_rule_query,
                answering_it=answered
            )
        ) \
        .when(
            on_a_small_stack(lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute,
              rule_series=RuleSeries(query=some_rule_query, worse_when="below")))
        ) \
        .then(
            all_of(
                _the_buckets_were_for([to_iso(some_minute)]),
                _every_bucket_carried(None)
            )
        )


@pytest.mark.unit
def test_a_rules_reading_that_is_no_number_leaves_its_minute_without_one() -> None:
    # NaN is clear of a rule firing above its line and past one firing below,
    # since it compares false with both - a verdict nobody measured.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_rule_query = SeriesQuery("avg(categoriser_confident_ratio)")

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering({
                **_every_fixed_query_answering_for(some_minute),
                some_rule_query: [(_the_end_of(some_minute), "NaN")]
            })
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute,
              rule_series=RuleSeries(query=some_rule_query, worse_when="below"))
        ) \
        .then(
            all_of(
                _the_buckets_were_for([to_iso(some_minute)]),
                _every_bucket_carried(None)
            )
        )


@pytest.mark.unit
def test_a_rules_query_with_no_samples_leaves_every_minute_without_a_reading() -> None:
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_rule_query = SeriesQuery("avg(categoriser_confident_ratio)")

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                _every_fixed_query_answering_for(some_minute)
            )
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute,
              rule_series=RuleSeries(query=some_rule_query, worse_when="below"))
        ) \
        .then(
            all_of(
                _the_buckets_were_for([to_iso(some_minute)]),
                _every_bucket_carried(None)
            )
        )


@pytest.mark.unit
def test_a_rules_query_answered_in_several_series_leaves_every_minute_without_a_reading() -> None:
    # An unaggregated query is answered once for every instance it matches, and
    # which of them paged is the rule's own reduction to decide - not the order
    # the answer happened to list them in. Read as one series, it would be
    # whichever came last.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_rule_query = SeriesQuery("categoriser_confident_ratio")

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                {
                    **_every_fixed_query_answering_for(some_minute),
                    some_rule_query: [(_the_end_of(some_minute), "0.41")]
                },
                in_two_series=some_rule_query
            )
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute,
              rule_series=RuleSeries(query=some_rule_query, worse_when="below"))
        ) \
        .then(
            all_of(
                _the_buckets_were_for([to_iso(some_minute)]),
                _every_bucket_carried(None)
            )
        )


@pytest.mark.unit
def test_a_rules_query_prometheus_refuses_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The window survives it, and nothing the walk is told says so. Whoever
    # wrote the rule is the one person who can fix it, and this line is where
    # they find out.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_rule_query = SeriesQuery("avg(categoriser_confident_ratio)")

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                _every_fixed_query_answering_for(some_minute),
                refusing=some_rule_query
            )
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute,
              rule_series=RuleSeries(query=some_rule_query, worse_when="below"))
        ) \
        .then(
            one_record_was_logged(caplog, "metrics_source.prometheus_adapter", logging.WARNING,
                                  "rule query unanswered",
                                  values={"query": some_rule_query},
                                  failure=MetricsSourceUnavailable)
        )


@pytest.mark.unit
def test_a_rules_query_answered_in_a_shape_this_cannot_read_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The same line as a refusal, for the same reader, and the failure it
    # carries says which of the two it was.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_rule_query = SeriesQuery("avg(categoriser_confident_ratio)")

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                _every_fixed_query_answering_for(some_minute),
                unreadably=some_rule_query
            )
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute,
              rule_series=RuleSeries(query=some_rule_query, worse_when="below"))
        ) \
        .then(
            one_record_was_logged(caplog, "metrics_source.prometheus_adapter", logging.WARNING,
                                  "rule query unanswered",
                                  values={"query": some_rule_query},
                                  failure=MetricsSourceUnavailable)
        )


@pytest.mark.unit
def test_a_rules_query_answered_in_several_series_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The rule's query wants an aggregation it does not have, and how many
    # series it matched is what says so.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    some_rule_query = SeriesQuery("categoriser_confident_ratio")

    Scenario() \
        .given(
            prometheus := _a_prometheus_answering(
                {
                    **_every_fixed_query_answering_for(some_minute),
                    some_rule_query: [(_the_end_of(some_minute), "0.41")]
                },
                in_two_series=some_rule_query
            )
        ) \
        .when(
            lambda: Prometheus(
                WATCHING_ONE_SERVICE,
                transport=httpx2.MockTransport(prometheus),
                reported_by=SOME_SERVICE
            )(SOME_SERVICE, some_minute, some_minute,
              rule_series=RuleSeries(query=some_rule_query, worse_when="below"))
        ) \
        .then(
            one_record_was_logged(caplog, "metrics_source.prometheus_adapter", logging.WARNING,
                                  "rule query matched several series",
                                  values={"query": some_rule_query, "series": 2})
        )


@pytest.mark.unit
@pytest.mark.parametrize("query", [
    QUERY_FOR["error_rate"],
    'sum(rate(http_requests_total{code=~"5.."}[1m]))\n  /\n  sum(rate(http_requests_total[1m]))'
], ids=["as-asked", "laid-out-differently"])
def test_a_query_measures_the_error_rate_where_it_is_the_one_asked_for_it(query: str) -> None:
    # A rule over the error rate itself pages on the figure the postmortem
    # already gives as the error rate, and said twice it is a repeat. Laid out
    # differently it is the same query - PromQL reads nothing into spaces.
    Scenario() \
        .when(lambda: Prometheus(WATCHING_ONE_SERVICE, reported_by=None).classify(
            SOME_SERVICE,
            SeriesQuery(query)
        )) \
        .then(_it_measures(Measure.ERROR_RATE))


@pytest.mark.unit
@pytest.mark.parametrize("query", [
    QUERY_FOR["p50_ms"],
    QUERY_FOR["p95_ms"],
    'max(http_request_duration_seconds{quantile="0.99"})\n  * 1000'
], ids=["the-median", "one-in-twenty", "one-in-a-hundred-laid-out-differently"])
def test_a_query_measures_a_latency_where_it_is_one_asked_for_a_quantile(query: str) -> None:
    # A rule over a latency pages on how long requests took, which is what the
    # postmortem gives as the latency - said beside the rule's own series, it
    # is said twice. Laid out differently it is the same query.
    Scenario() \
        .when(lambda: Prometheus(WATCHING_ONE_SERVICE, reported_by=None).classify(
            SOME_SERVICE,
            SeriesQuery(query)
        )) \
        .then(_it_measures(Measure.LATENCY))


@pytest.mark.unit
@pytest.mark.parametrize("query", [
    QUERY_FOR["memory_used_bytes"],
    "avg(categoriser_confident_ratio)"
], ids=["one-of-the-fixed-queries", "the-rules-own"])
def test_any_other_query_measures_something_else(query: str) -> None:
    Scenario() \
        .when(lambda: Prometheus(WATCHING_ONE_SERVICE, reported_by=None).classify(
            SOME_SERVICE,
            SeriesQuery(query)
        )) \
        .then(_it_measures(Measure.OTHER))


@pytest.mark.unit
@pytest.mark.parametrize("query", [
    QUERY_FOR_SOME_SERVICE["error_rate"],
    'sum(rate(http_requests_total{namespace="kukibuki-service", code=~"5.."}[1m]))'
    ' / sum(rate(http_requests_total{namespace="kukibuki-service"}[1m]))'
], ids=["as-asked", "its-matchers-the-other-way-round"])
def test_a_rule_over_one_services_error_rate_measures_that_services_error_rate(
    query: str
) -> None:
    # PromQL reads nothing into the order of a selector's matchers, and whoever
    # wrote the rule had no way to know which way round they are asked here.
    Scenario() \
        .when(lambda: Prometheus(WATCHING_SEVERAL_SERVICES, reported_by=None).classify(
            SOME_SERVICE,
            SeriesQuery(query)
        )) \
        .then(_it_measures(Measure.ERROR_RATE))


@pytest.mark.unit
@pytest.mark.parametrize(("service", "query"), [
    pytest.param(SOME_OTHER_SERVICE, QUERY_FOR_SOME_SERVICE["error_rate"], id="anothers"),
    pytest.param(SOME_SERVICE, QUERY_FOR["error_rate"], id="every-services-together"),
    pytest.param(SOME_SERVICE,
                 QUERY_FOR_SOME_SERVICE["error_rate"].replace("kukibuki-service",
                                                              "kukibuki- service"),
                 id="a-name-with-a-space-in-it")
])
def test_a_rule_over_any_other_error_rate_is_not_the_services(service: str,
                                                              query: str) -> None:
    # Called this service's, the page would give the rule's figure as the error
    # rate it already gives, and they are two different numbers. A space inside a
    # name is part of the name, where one between two words of PromQL is nothing.
    Scenario() \
        .when(lambda: Prometheus(WATCHING_SEVERAL_SERVICES, reported_by=None).classify(
            service,
            SeriesQuery(query)
        )) \
        .then(_it_measures(Measure.OTHER))


@pytest.mark.unit
def test_a_querys_unit_is_the_one_its_metrics_name_carries() -> None:
    # Followed only through what keeps the unit (`prometheus_units`), and said
    # in Argus's own words.
    some_query = SeriesQuery("avg(categoriser_confident_ratio)")

    Scenario() \
        .when(lambda: Prometheus(WATCHING_ONE_SERVICE, reported_by=None).classify(
            SOME_SERVICE,
            some_query
        )) \
        .then(the_answer_was(SeriesKind(measures=Measure.OTHER, unit=Unit.SHARE_OF_ONE)))


@pytest.mark.unit
def test_a_source_that_was_closed_is_asked_nothing_more() -> None:
    # Closed as the process that opened it ends, and its connections with it.
    some_minute = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
    asked = Kept[httpx2.Request]()
    metrics = Prometheus(
        WATCHING_ONE_SERVICE,
        transport=httpx2.MockTransport(
            _a_prometheus_answering_whatever_it_is_asked(some_minute, asked=asked)
        ),
        reported_by=SOME_SERVICE
    )
    metrics.close()

    Scenario() \
        .given(metrics) \
        .when(attempting(lambda: metrics(SOME_SERVICE, some_minute, some_minute,
                                         rule_series=None))) \
        .then(nothing_was_collected(asked))


def _declaring(queries: Mapping[str, str], *, label: str = "") -> PrometheusSettings:
    """A deployment that declares these queries, and its services by this label."""
    return as_handed(PrometheusSettings).model_validate({
        "prometheus_base_url": SOME_BASE_URL,
        "prometheus_service_label": label,
        "prometheus_queries": dict(queries)
    })


def _it_measures(expected: Measure) -> Assertion[SeriesKind]:
    def assertion(kind: SeriesKind) -> bool:
        if kind.measures is not expected:
            raise AssertionError(
                f"Expected the series to measure [{expected}], got [{kind.measures}]."
            )

        return True

    return assertion


def _every_fixed_query_answering_for(minute: datetime) -> dict[str, list[tuple[float, str]]]:
    dont_care_reading = "1"

    return {query: [(_the_end_of(minute), dont_care_reading)] for query in QUERY_FOR.values()}


def _no_error_rate_in(a_minute: datetime,
                      *,
                      then_failing_in: datetime) -> dict[str, list[tuple[float, str]]]:
    """Two minutes every fixed query answers for, but the first has no error rate."""
    dont_care_reading = "1"

    return {
        **{query: [(_the_end_of(a_minute), dont_care_reading),
                   (_the_end_of(then_failing_in), dont_care_reading)]
           for query in QUERY_FOR.values()},
        QUERY_FOR["error_rate"]: [(_the_end_of(then_failing_in), SOME_ERROR_RATE)]
    }


def _the_error_rates_were(expected: Mapping[str, float]) -> Assertion[list[MetricBucket]]:
    def assertion(buckets: list[MetricBucket]) -> bool:
        reported = {to_iso(bucket.bucket_id): bucket.error_rate for bucket in buckets}

        if reported != expected:
            raise AssertionError(
                f"Expected the error rates [{expected}], and they were [{reported}]."
            )

        return True

    return assertion


def _the_queries_asked_were(expected: Iterable[str],
                            asked: Kept[httpx2.Request]) -> Assertion[Any]:
    def assertion(dont_care_buckets: Any) -> bool:
        queries = sorted(request.url.params[QUERY] for request in asked.taken)

        if queries != sorted(expected):
            raise AssertionError(
                f"Expected these queries asked and nothing more, "
                f"{sorted(expected)}, and these were asked: {queries}."
            )

        return True

    return assertion


def _one_question_was(query: str,
                      *,
                      start: float,
                      end: float,
                      of: Kept[httpx2.Request]) -> Assertion[Any]:
    def assertion(dont_care_buckets: Any) -> bool:
        ranges = [(float(request.url.params[START]), float(request.url.params[END]))
                  for request in of.taken if request.url.params[QUERY] == query]

        if (start, end) not in ranges:
            raise AssertionError(
                f"Expected [{query}] to be asked from [{start}] to [{end}], got it asked "
                f"over {ranges}."
            )

        return True

    return assertion


def _one_of_the_queries_asked_was(expected: str,
                                  asked: Kept[httpx2.Request]) -> Assertion[Any]:
    def assertion(dont_care_buckets: Any) -> bool:
        queries = [request.url.params[QUERY] for request in asked.taken]

        if expected not in queries:
            raise AssertionError(f"Expected [{expected}] asked, got {queries}.")

        return True

    return assertion


def _every_question_was_asked_within(look: str, asked_within: Kept[str]) -> Assertion[Any]:
    def assertion(dont_care_buckets: Any) -> bool:
        if set(asked_within.taken) != {look}:
            raise AssertionError(
                f"Expected every question to be asked within [{look}] look, got "
                f"{asked_within.taken}."
            )

        return True

    return assertion


def _every_bucket_carried(expected: RuleReading | None) -> Assertion[list[MetricBucket]]:
    def assertion(buckets: list[MetricBucket]) -> bool:
        carried = [bucket.rule_reading for bucket in buckets]

        if not buckets or any(reading != expected for reading in carried):
            raise AssertionError(
                f"Expected every bucket to carry the rule reading [{expected}], "
                f"and they carried {carried}."
            )

        return True

    return assertion


def _a_prometheus_refusing_with(status: int, error_type: str, error: str) -> Answers:
    """A Prometheus answering every query with Prometheus's error envelope."""
    def answer(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            status,
            json={STATUS: AN_ERROR, ERROR_TYPE: error_type, ERROR: error}
        )

    return answer


def _a_prometheus_answering_every_query(**answered: Any) -> Answers:
    """A Prometheus answering every query with success and the body `answered`
    gives it - `text=` or `json=`, as a response is built."""
    def answer(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, **answered)

    return answer


def _a_prometheus_nobody_can_reach(failure: httpx2.TransportError | None = None) -> Answers:
    """A Prometheus every request to fails with `failure` - or, where which it was
    does not matter, with a refused connection."""
    dont_care_failure = httpx2.ConnectError("connection refused")

    def answer(_: httpx2.Request) -> httpx2.Response:
        raise failure or dont_care_failure

    return answer


def _every_request_asked_from(start: float,
                              to: float,
                              of: Kept[httpx2.Request]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        windows = {
            (float(request.url.params[START]), float(request.url.params[END]))
            for request in of.taken
        }

        if windows != {(start, to)}:
            raise AssertionError(
                f"Expected every request to ask from [{start}] to [{to}], but the "
                f"windows asked for were {sorted(windows)}."
            )

        return True

    return assertion


def _the_service_was_warned_of(caplog: pytest.LogCaptureFixture,
                               *,
                               looked_in_the_days_to: list[datetime]) -> Assertion[Any]:
    return one_record_was_logged(
        caplog, "metrics_source.prometheus_adapter", logging.WARNING, NO_METRICS_OF_THE_SERVICE,
        values={
            "service": SOME_SERVICE,
            "address": SOME_BASE_URL,
            "looked_in_the_days_to": [to_iso(moment) for moment in looked_in_the_days_to],
            "names_are_set_in": ["PROMETHEUS_QUERIES", "PROMETHEUS_SERVICE_LABEL"]
        }
    )


def _nothing_was_logged(caplog: pytest.LogCaptureFixture) -> Assertion[Any]:
    def assertion(dont_care_buckets: Any) -> bool:
        if caplog.records:
            raise AssertionError(
                f"Expected nothing to be logged, got "
                f"{[record.getMessage() for record in caplog.records]}."
            )

        return True

    return assertion


def _the_error_never_mentioned(unwanted: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if unwanted in str(error):
            raise AssertionError(
                f"Expected the failure not to mention [{unwanted}], got [{error}]."
            )

        return True

    return assertion


def _it_said(expected: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if str(error) != expected:
            raise AssertionError(f"Expected the failure to say [{expected}], got [{error}].")

        return True

    return assertion


def _the_end_of(minute: datetime) -> float:
    return (minute + timedelta(minutes=1)).timestamp()


def _the_buckets_were_for(minutes: list[str]) -> Assertion[list[MetricBucket]]:
    def assertion(buckets: list[MetricBucket]) -> bool:
        reported = [to_iso(bucket.bucket_id) for bucket in buckets]

        if reported != minutes:
            raise AssertionError(
                f"Expected buckets for {minutes}, but buckets came back for "
                f"{reported}."
            )

        return True

    return assertion


def _a_prometheus_answering(samples: Mapping[str, Sequence[tuple[float, str]]],
                            asked: Kept[httpx2.Request] | None = None,
                            refusing: str | None = None,
                            in_two_series: str | None = None,
                            unreadably: str | None = None,
                            answering_it: Mapping[str, Any] = AS_A_PAGE) -> Answers:
    """A Prometheus answering each query with its samples, in Prometheus's
    matrix envelope, and recording each request where asked to.

    A query with no samples in the range asked for is answered as Prometheus
    answers a series nobody exposes: success, and an empty result - not an
    error. The one query named
    by `refusing` is answered as Prometheus answers a query it cannot run, the
    one named by `in_two_series` as it answers a query matching two
    instances: once for each, and the one named by `unreadably` with success
    and the body `answering_it` gives it - `text=` or `json=`, a page unless
    it says otherwise.
    """
    def answer(request: httpx2.Request) -> httpx2.Response:
        params = request.url.params

        if asked is not None:
            asked.take(request)

        if params[QUERY] == unreadably:
            return httpx2.Response(200, **answering_it)

        if params[QUERY] == refusing:
            return httpx2.Response(
                400,
                json={STATUS: AN_ERROR, ERROR_TYPE: BAD_DATA, ERROR: "dont-care"}
            )

        values = [[at, value] for at, value in samples.get(params[QUERY], [])
                  if float(params[START]) <= at <= float(params[END])]
        instances = 2 if params[QUERY] == in_two_series else 1

        return httpx2.Response(
            200,
            json={
                STATUS: SUCCESS,
                DATA: {
                    RESULT_TYPE: MATRIX,
                    RESULT: [
                        {METRIC: {"instance": f"dont-care-{instance}"}, VALUES: values}
                        for instance in range(instances)
                    ] if values else []
                }
            }
        )

    return answer


def _a_prometheus_answering_whatever_it_is_asked(in_the_minute: datetime,
                                                 *,
                                                 asked: Kept[httpx2.Request] | None = None
                                                 ) -> Answers:
    """A Prometheus answering any query at all with one sample, in the one minute."""
    dont_care_reading = "1"

    def answer(request: httpx2.Request) -> httpx2.Response:
        query = request.url.params[QUERY]

        return _a_prometheus_answering(
            {query: [(_the_end_of(in_the_minute), dont_care_reading)]}, asked=asked
        )(request)

    return answer


def _a_prometheus_answering_none_before_all_are_asked(
    samples: Mapping[str, Sequence[tuple[float, str]]],
    *,
    waiting_for: int,
    these: Callable[[httpx2.Request], bool]
) -> Answers:
    """A Prometheus answering each query with its samples, and none of `these` before
    `waiting_for` of them have been sent."""
    answering = _a_prometheus_answering(samples)
    all_of_them_sent = threading.Barrier(waiting_for, timeout=LONG_ENOUGH_TO_FAIL)

    def answer(request: httpx2.Request) -> httpx2.Response:
        if these(request):
            all_of_them_sent.wait()

        return answering(request)

    return answer


def _a_prometheus_refusing(query: str,
                           *,
                           only_after: str,
                           answering: Mapping[str, Sequence[tuple[float, str]]]) -> Answers:
    """A Prometheus refusing `query` and `only_after`, each in words that quote it, the
    second of them first."""
    answering_the_rest = _a_prometheus_answering(answering)
    the_other_was_refused = threading.Event()

    def answer(request: httpx2.Request) -> httpx2.Response:
        asked = request.url.params[QUERY]

        if asked not in (query, only_after):
            return answering_the_rest(request)

        if asked == only_after:
            the_other_was_refused.set()
        else:
            the_other_was_refused.wait(LONG_ENOUGH_TO_FAIL)

        return httpx2.Response(400, json={STATUS: AN_ERROR, ERROR_TYPE: BAD_DATA, ERROR: asked})

    return answer


def _a_prometheus_that_can_read(the_late_minute: datetime,
                                *,
                                but_not_by: set[str],
                                samples: Mapping[str, Sequence[tuple[float, str]]]) -> Answers:
    """A Prometheus answering each query with its samples, those of `the_late_minute`
    left out of the queries of `but_not_by`, which were asked before it could be read."""
    return _a_prometheus_answering({
        query: [sample for sample in answered
                if query not in but_not_by or sample[0] != _the_end_of(the_late_minute)]
        for query, answered in samples.items()
    })


def _every_request_went_to(expected: str, asked: Kept[httpx2.Request]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if not asked.taken:
            raise AssertionError(f"Expected requests to [{expected}], but none were made.")

        wrong = [
            str(request.url.copy_with(query=None))
            for request in asked.taken
            if str(request.url.copy_with(query=None)) != expected
        ]

        if wrong:
            raise AssertionError(
                f"Expected every request to go to [{expected}], but these went "
                f"elsewhere: {wrong}."
            )

        return True

    return assertion


def _every_request_asked(step: str, of: Kept[httpx2.Request]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        steps = {request.url.params.get(STEP) for request in of.taken}

        if steps != {step}:
            raise AssertionError(
                f"Expected every request to step by [{step}], but the steps asked "
                f"for were {sorted(map(str, steps))}."
            )

        return True

    return assertion


def _every_request_named(parameters: list[str], of: Kept[httpx2.Request]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        missing = [
            (str(request.url), name)
            for request in of.taken
            for name in parameters
            if not request.url.params.get(name)
        ]

        if missing:
            raise AssertionError(
                f"Expected every request to carry {parameters}, but these were "
                f"missing: {missing}."
            )

        return True

    return assertion
