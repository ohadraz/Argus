"""What a real Prometheus answers of histories the stand-in cannot hold: a service
that has not failed yet, and two services watched at once.

A client library exports a labelled counter from its first count on, so a
service that has not answered a 5xx since it started has no `code="500"` series
at all, and Prometheus answers its error rate with nothing. The stand-in cannot
show that - the shop exports both of its counters from the start - so it is
asked here of a real Prometheus given a history written for the case.

Nor can the stand-in hold a second service, since the shop is one. That a label
narrows every query to one of two is a claim about how Prometheus reads a matcher
beside those already there, so it is asked of the real one: the two do well and
badly over the same minutes, and each has to come back as if it were alone.

And the stand-in always has a minute to answer with, so a service that stopped, and
one never watched, are asked about here too: both are silence, and of the second the
log says that its name, or its metrics', may be wrong.

A latency exported as a histogram, which the shop's is not, is asked about for the
query a deployment declares for it: that PromQL reads it is Prometheus's to say.

Written rather than scraped, because the case is hours of a service doing well
and then failing. Prometheus's own `promtool` builds the blocks from it, inside
the container that then serves them.
"""

from __future__ import annotations

import logging
import subprocess
import time
from collections.abc import Iterator, Mapping
from contextlib import AbstractContextManager, closing, contextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx2
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    one_record_was_logged,
    the_answer_was,
    the_error_mentioned,
)
from core import to_iso
from evidence_contract import MetricBucket
from metrics_source import MetricsSourceUnavailable
from metrics_source.prometheus_adapter import Prometheus
from metrics_source.prometheus_settings import DeclaredQueries, PrometheusSettings

A_MINUTE = timedelta(minutes=1)
A_SCRAPE = timedelta(seconds=15)
REQUESTS_PER_SCRAPE = 50
FAILURES_PER_SCRAPE = 15

SOME_SERVICE = "kukibuki-service"
A_BUSIER_SERVICE = "shuki-service"
TIMES_AS_BUSY = 3
# The label every exporter carries where one Prometheus watches both.
THE_SERVICES_LABEL = "namespace"

# Every request of a service whose latency is a histogram ended within its first
# bucket, whose quantiles Prometheus takes to lie evenly between nought and its bound.
THE_FIRST_BUCKETS_BOUND_MS = 100
THE_LATENCY_IN_A_HISTOGRAM = {
    f"p{percent}_ms": (
        f"histogram_quantile(0.{percent}, sum by (le) "
        "(rate(http_request_duration_seconds_bucket{<service>}[1m]))) * 1000"
    )
    for percent in (50, 95, 99)
}

# The history: a service that starts, serves for an hour, and then fails. Hours
# ago, so that nothing the compose file has Prometheus scrape is in it.
THE_SERVICE_STARTED = (datetime.now(UTC) - timedelta(hours=6)).replace(second=0, microsecond=0)
THE_FIRST_FAILURE = THE_SERVICE_STARTED + timedelta(hours=1)
THE_HISTORY_ENDS = THE_FIRST_FAILURE + 5 * A_MINUTE

# The last minutes before the first failure, which is what an incident's calm is
# read from, and the failing ones after it.
SOME_CALM_MINUTES = [THE_FIRST_FAILURE - at * A_MINUTE for at in range(10, 0, -1)]
THE_FAILING_MINUTES = [THE_FIRST_FAILURE + at * A_MINUTE for at in range(5)]

# Prometheus's own port, inside its container.
ITS_PORT = "9090"

LONG_ENOUGH_TO_START_SECONDS = 60.0
BETWEEN_LOOKS_SECONDS = 0.5

# The blocks built from what arrives on standard input, then served for ever.
BUILD_AND_SERVE = (
    "cat > /tmp/history.om"
    " && promtool tsdb create-blocks-from openmetrics /tmp/history.om /prometheus"
    " && exec prometheus --config.file=/etc/prometheus/prometheus.yml"
    " --storage.tsdb.path=/prometheus --storage.tsdb.retention.time=1y"
)


@pytest.fixture(scope="module")
def a_prometheus_holding_the_history() -> Iterator[str]:
    """Where a Prometheus serves the one service's history."""
    with _a_prometheus_holding(_the_history()) as base_url:
        yield base_url


@pytest.fixture(scope="module")
def a_prometheus_watching_two_services() -> Iterator[str]:
    """Where a Prometheus serves two services' histories: one that never failed,
    and a busier one that did - every series of each under its own label."""
    with _a_prometheus_holding(_the_histories_of_two()) as base_url:
        yield base_url


@pytest.fixture(scope="module")
def a_prometheus_holding_latency_as_a_histogram() -> Iterator[str]:
    """Where a Prometheus serves the one service's history, its latency exported as a
    histogram and not as quantiles."""
    with _a_prometheus_holding(_the_history(latency_as_a_histogram=True)) as base_url:
        yield base_url


@contextmanager
def _a_prometheus_holding(history: str) -> Iterator[str]:
    """Where a Prometheus of the compose file's version serves `history`."""
    name = f"argus-contract-prometheus-{uuid4().hex[:8]}"
    serving = subprocess.Popen(
        ["docker", "compose", "run", "--rm", "-T", "--no-deps", "--name", name,
         "--publish", f"127.0.0.1::{ITS_PORT}", "--entrypoint", "sh",
         "prometheus", "-c", BUILD_AND_SERVE],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

    try:
        assert serving.stdin is not None
        serving.stdin.write(history.encode())
        serving.stdin.close()

        yield _where_it_answers(name, serving)
    finally:
        subprocess.run(["docker", "rm", "--force", name], check=False, capture_output=True)
        serving.wait()


@pytest.mark.contract
def test_the_minutes_before_a_services_first_failure_come_back_as_failing_nothing(
    a_prometheus_holding_the_history: str
) -> None:
    with _a_reader_of(a_prometheus_holding_the_history) as minutes_of:
        Scenario() \
            .when(lambda: minutes_of(
                SOME_SERVICE, SOME_CALM_MINUTES[0], THE_FAILING_MINUTES[-1],
                rule_series=None
            )) \
            .then(all_of(
                _the_minutes_read_were([*SOME_CALM_MINUTES, *THE_FAILING_MINUTES]),
                _the_error_rate_was_nought_in_exactly(SOME_CALM_MINUTES)
            ))


@pytest.mark.contract
@pytest.mark.parametrize(("service", "requests_per_scrape", "minutes_with_no_failure"), [
    pytest.param(SOME_SERVICE, REQUESTS_PER_SCRAPE, [*SOME_CALM_MINUTES, *THE_FAILING_MINUTES],
                 id="the-one-that-never-failed"),
    pytest.param(A_BUSIER_SERVICE, TIMES_AS_BUSY * REQUESTS_PER_SCRAPE, SOME_CALM_MINUTES,
                 id="the-busier-one-that-did")
])
def test_each_of_two_services_reads_as_if_it_were_the_only_one(
    a_prometheus_watching_two_services: str,
    service: str,
    requests_per_scrape: int,
    minutes_with_no_failure: list[datetime]
) -> None:
    # One matcher left off is enough to fail this: requests added together, or
    # one service's failures in the other's error rate.
    with _a_reader_of_two_services(a_prometheus_watching_two_services) as minutes_of:
        Scenario() \
            .when(lambda: minutes_of(
                service, SOME_CALM_MINUTES[0], THE_FAILING_MINUTES[-1],
                rule_series=None
            )) \
            .then(all_of(
                _the_minutes_read_were([*SOME_CALM_MINUTES, *THE_FAILING_MINUTES]),
                _the_error_rate_was_nought_in_exactly(minutes_with_no_failure),
                _every_minute_served(requests_per_scrape * (A_MINUTE // A_SCRAPE))
            ))


@pytest.mark.contract
def test_a_service_that_stopped_answering_is_read_as_silent(
    a_prometheus_holding_the_history: str
) -> None:
    # Past the last sample by more than Prometheus goes on answering a series that
    # stopped, so the window has nothing and the day it ends has it all.
    long_after_it_stopped = THE_HISTORY_ENDS + 10 * A_MINUTE

    with _a_reader_of(a_prometheus_holding_the_history) as minutes_of:
        Scenario() \
            .when(lambda: minutes_of(
                SOME_SERVICE, long_after_it_stopped, long_after_it_stopped + 5 * A_MINUTE,
                rule_series=None
            )) \
            .then(the_answer_was([]))


@pytest.mark.contract
def test_a_service_prometheus_never_heard_of_is_read_as_silent_and_warned_of(
    a_prometheus_watching_two_services: str, caplog: pytest.LogCaptureFixture
) -> None:
    # Of the other two there are answers, and none of them says how this one is named.
    a_service_it_does_not_watch = "bobi-service"

    with _a_reader_of_two_services(a_prometheus_watching_two_services) as minutes_of:
        Scenario() \
            .when(lambda: minutes_of(
                a_service_it_does_not_watch, SOME_CALM_MINUTES[0], THE_FAILING_MINUTES[-1],
                rule_series=None
            )) \
            .then(all_of(
                the_answer_was([]),
                one_record_was_logged(caplog, "metrics_source.prometheus_adapter", logging.WARNING,
                                      "no metrics of the service, which is down, new or asked for "
                                      "by the wrong names",
                                      values={"service": a_service_it_does_not_watch})
            ))


@pytest.mark.contract
def test_a_latency_exported_as_a_histogram_is_an_error_where_no_query_is_declared_for_it(
    a_prometheus_holding_latency_as_a_histogram: str
) -> None:
    with _a_reader_of(a_prometheus_holding_latency_as_a_histogram) as minutes_of:
        Scenario() \
            .when(attempting(lambda: minutes_of(
                SOME_SERVICE, SOME_CALM_MINUTES[0], SOME_CALM_MINUTES[-1],
                rule_series=None
            ))) \
            .then(all_of(
                an_error_was_raised(MetricsSourceUnavailable),
                *(the_error_mentioned(latency) for latency in THE_LATENCY_IN_A_HISTOGRAM)
            ))


@pytest.mark.contract
def test_a_latency_exported_as_a_histogram_is_read_by_the_query_declared_for_it(
    a_prometheus_holding_latency_as_a_histogram: str
) -> None:
    with _a_reader_of(
        a_prometheus_holding_latency_as_a_histogram,
        DeclaredQueries.model_validate(THE_LATENCY_IN_A_HISTOGRAM)
    ) as minutes_of:
        Scenario() \
            .when(lambda: minutes_of(
                SOME_SERVICE, SOME_CALM_MINUTES[0], SOME_CALM_MINUTES[-1],
                rule_series=None
            )) \
            .then(all_of(
                _the_minutes_read_were(SOME_CALM_MINUTES),
                _every_minutes_latency_was(p50_ms=THE_FIRST_BUCKETS_BOUND_MS * 50 // 100,
                                           p95_ms=THE_FIRST_BUCKETS_BOUND_MS * 95 // 100,
                                           p99_ms=THE_FIRST_BUCKETS_BOUND_MS * 99 // 100)
            ))


def _a_reader_of(base_url: str,
                 queries: DeclaredQueries | None = None) -> AbstractContextManager[Prometheus]:
    """The adapter over a Prometheus holding the one service's history, asking by `queries`
    where any are declared, and closed as the block ends."""
    return closing(Prometheus(
        as_handed(PrometheusSettings)(prometheus_base_url=base_url,
                                      prometheus_queries=queries or DeclaredQueries()),
        reported_by=SOME_SERVICE
    ))


def _a_reader_of_two_services(base_url: str) -> AbstractContextManager[Prometheus]:
    """The adapter over a Prometheus whose series are told apart by their label, closed as
    the block ends."""
    return closing(Prometheus(
        as_handed(PrometheusSettings)(prometheus_base_url=base_url,
                                      prometheus_service_label=THE_SERVICES_LABEL),
        reported_by=None
    ))


def _the_history(*, latency_as_a_histogram: bool = False) -> str:
    """The one service's history, whose series say nothing of whose they are."""
    exported = _what_was_exported(labelled="", requests_per_scrape=REQUESTS_PER_SCRAPE,
                                  fails=True)

    if latency_as_a_histogram:
        del exported["http_request_duration_seconds gauge"]
        exported["http_request_duration_seconds histogram"] = _latency_as_a_histogram()

    return _as_one_file(exported)


def _latency_as_a_histogram() -> list[str]:
    """Every request so far, at each scrape, within the first bucket."""
    return [
        f'http_request_duration_seconds_bucket{{le="{bound}"}} '
        f"{number * REQUESTS_PER_SCRAPE} {at.timestamp()}"
        for bound in (THE_FIRST_BUCKETS_BOUND_MS / 1000, "+Inf")
        for number, at in enumerate(_the_scrapes(), start=1)
    ]


def _the_histories_of_two() -> str:
    return _as_one_file(
        _what_was_exported(labelled=f'{THE_SERVICES_LABEL}="{SOME_SERVICE}"',
                           requests_per_scrape=REQUESTS_PER_SCRAPE, fails=False),
        _what_was_exported(labelled=f'{THE_SERVICES_LABEL}="{A_BUSIER_SERVICE}"',
                           requests_per_scrape=TIMES_AS_BUSY * REQUESTS_PER_SCRAPE, fails=True)
    )


def _as_one_file(*exported: Mapping[str, list[str]]) -> str:
    """What each service exported, in OpenMetrics, which has every sample of one
    metric together, whoever's it is."""
    return "\n".join([
        line
        for metric in exported[0]
        for line in (f"# TYPE {metric}", *(sample for each in exported for sample in each[metric]))
    ] + ["# EOF", ""])


def _what_was_exported(*, labelled: str, requests_per_scrape: int,
                       fails: bool) -> dict[str, list[str]]:
    """What a service exported at each scrape, by metric and its type, every series
    carrying `labelled` - and where it `fails`, its failures' counter from the
    first failure on, and not before."""
    scrapes = _the_scrapes()
    started = THE_SERVICE_STARTED.timestamp()
    answered: list[str] = []
    failed: list[str] = []
    busy: list[str] = []
    failures = 0

    for number, at in enumerate(scrapes, start=1):
        if fails and at > THE_FIRST_FAILURE:
            failures += FAILURES_PER_SCRAPE
            failed.append(f"http_requests_total{_labels('code="500"', labelled)} "
                          f"{failures} {at.timestamp()}")

        answered.append(f"http_requests_total{_labels('code="200"', labelled)} "
                        f"{number * requests_per_scrape - failures} {at.timestamp()}")
        busy.append(f"container_cpu_usage_seconds_total{_labels(labelled)} {number} "
                    f"{at.timestamp()}")

    return {
        "http_requests counter": [*answered, *failed],
        "container_cpu_usage_seconds counter": busy,
        "http_request_duration_seconds gauge": [
            f"http_request_duration_seconds{_labels(f'quantile="{quantile}"', labelled)} 0.1 "
            f"{at.timestamp()}"
            for quantile in ("0.5", "0.95", "0.99") for at in scrapes
        ],
        "process_resident_memory_bytes gauge": [
            f"process_resident_memory_bytes{_labels(labelled)} 400000000 {at.timestamp()}"
            for at in scrapes
        ],
        "process_start_time_seconds gauge": [
            f"process_start_time_seconds{_labels(labelled)} {started} {at.timestamp()}"
            for at in scrapes
        ]
    }


def _the_scrapes() -> list[datetime]:
    return [THE_SERVICE_STARTED + at * A_SCRAPE
            for at in range(1 + (THE_HISTORY_ENDS - THE_SERVICE_STARTED) // A_SCRAPE)]


def _labels(*labels: str) -> str:
    """A series' labels as it is exported with them, and nothing where it has none."""
    said = ",".join(label for label in labels if label)

    return f"{{{said}}}" if said else ""


def _where_it_answers(name: str, serving: subprocess.Popen[bytes]) -> str:
    """The base URL of the container once it is ready, on the port Docker gave it."""
    give_up_at = time.monotonic() + LONG_ENOUGH_TO_START_SECONDS

    while time.monotonic() < give_up_at and serving.poll() is None:
        published = subprocess.run(["docker", "port", name, ITS_PORT],
                                   check=False, capture_output=True, text=True).stdout.split()

        if published and _it_is_ready(base_url := f"http://{published[0]}"):
            return base_url

        time.sleep(BETWEEN_LOOKS_SECONDS)

    raise AssertionError(
        f"Expected a Prometheus serving the history written for it within "
        f"{LONG_ENOUGH_TO_START_SECONDS} seconds, and none was ready: "
        f"its container's exit code is [{serving.poll()}]."
    )


def _it_is_ready(base_url: str) -> bool:
    try:
        return httpx2.get(f"{base_url}/-/ready", timeout=2.0).is_success
    except httpx2.HTTPError:
        return False


def _the_minutes_read_were(expected: list[datetime]) -> Assertion[list[MetricBucket]]:
    def assertion(buckets: list[MetricBucket]) -> bool:
        missing = {to_iso(minute) for minute in expected} - {
            to_iso(bucket.bucket_id) for bucket in buckets
        }

        if missing:
            raise AssertionError(
                f"Expected every minute read, those before the first failure too, and "
                f"these were dropped: {sorted(missing)}."
            )

        return True

    return assertion


def _the_error_rate_was_nought_in_exactly(
    minutes: list[datetime]
) -> Assertion[list[MetricBucket]]:
    def assertion(buckets: list[MetricBucket]) -> bool:
        expected = [to_iso(minute) for minute in minutes]
        nought = [to_iso(bucket.bucket_id) for bucket in buckets if bucket.error_rate == 0]

        if nought != expected:
            raise AssertionError(
                f"Expected an error rate of nought in the minutes before the first "
                f"failure, {expected}, and no other, and it was nought in {nought}."
            )

        return True

    return assertion


def _every_minute_served(expected: int) -> Assertion[list[MetricBucket]]:
    def assertion(buckets: list[MetricBucket]) -> bool:
        served = {bucket.request_volume for bucket in buckets}

        if served != {expected}:
            raise AssertionError(f"Expected [{expected}] requests in every minute, got {served}.")

        return True

    return assertion


def _every_minutes_latency_was(*, p50_ms: int, p95_ms: int,
                               p99_ms: int) -> Assertion[list[MetricBucket]]:
    def assertion(buckets: list[MetricBucket]) -> bool:
        expected = (p50_ms, p95_ms, p99_ms)
        read = {(bucket.p50_ms, bucket.p95_ms, bucket.p99_ms) for bucket in buckets}

        if read != {expected}:
            raise AssertionError(
                f"Expected p50, p95 and p99 of {expected} ms in every minute, got {read}."
            )

        return True

    return assertion
