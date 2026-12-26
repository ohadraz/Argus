"""What a real Prometheus answers about a service that has not failed yet.

A client library exports a labelled counter from its first count on, so a
service that has not answered a 5xx since it started has no `code="500"` series
at all, and Prometheus answers its error rate with nothing. The stand-in cannot
show that - the shop exports both of its counters from the start - so it is
asked here of a real Prometheus given a history written for the case.

Written rather than scraped, because the case is hours of a service doing well
and then failing. Prometheus's own `promtool` builds the blocks from it, inside
the container that then serves them.
"""

from __future__ import annotations

import subprocess
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx2
import pytest
from argus_testkit import Assertion, Scenario, all_of, as_handed
from core import to_iso
from evidence_contract import MetricBucket
from metrics_source.prometheus_adapter import buckets_between
from metrics_source.prometheus_settings import PrometheusSettings

A_MINUTE = timedelta(minutes=1)
A_SCRAPE = timedelta(seconds=15)
REQUESTS_PER_SCRAPE = 50
FAILURES_PER_SCRAPE = 15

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
    """Where a Prometheus of the compose file's version serves the history."""
    name = f"argus-contract-prometheus-{uuid4().hex[:8]}"
    serving = subprocess.Popen(
        ["docker", "compose", "run", "--rm", "-T", "--no-deps", "--name", name,
         "--publish", f"127.0.0.1::{ITS_PORT}", "--entrypoint", "sh",
         "prometheus", "-c", BUILD_AND_SERVE],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

    try:
        assert serving.stdin is not None
        serving.stdin.write(_the_history().encode())
        serving.stdin.close()

        yield _where_it_answers(name, serving)
    finally:
        subprocess.run(["docker", "rm", "--force", name], check=False, capture_output=True)
        serving.wait()


@pytest.mark.contract
def test_the_minutes_before_a_services_first_failure_come_back_as_failing_nothing(
    a_prometheus_holding_the_history: str
) -> None:
    Scenario() \
        .when(lambda: buckets_between(
            SOME_CALM_MINUTES[0], THE_FAILING_MINUTES[-1],
            as_handed(PrometheusSettings)(prometheus_base_url=a_prometheus_holding_the_history),
            rule_series=None
        )) \
        .then(all_of(
            _the_minutes_read_were([*SOME_CALM_MINUTES, *THE_FAILING_MINUTES]),
            _the_error_rate_was_nought_in_exactly(SOME_CALM_MINUTES)
        ))


def _the_history() -> str:
    """What the service exported at each scrape, in OpenMetrics - its failures'
    counter from the first failure on, and not before."""
    scrapes = [THE_SERVICE_STARTED + at * A_SCRAPE
               for at in range(1 + (THE_HISTORY_ENDS - THE_SERVICE_STARTED) // A_SCRAPE)]
    started = THE_SERVICE_STARTED.timestamp()
    answered: list[str] = []
    failed: list[str] = []
    busy: list[str] = []
    failures = 0

    for number, at in enumerate(scrapes, start=1):
        if at > THE_FIRST_FAILURE:
            failures += FAILURES_PER_SCRAPE
            failed.append(f'http_requests_total{{code="500"}} {failures} {at.timestamp()}')

        answered.append(f'http_requests_total{{code="200"}} '
                        f'{number * REQUESTS_PER_SCRAPE - failures} {at.timestamp()}')
        busy.append(f"container_cpu_usage_seconds_total {number} {at.timestamp()}")

    return "\n".join([
        "# TYPE http_requests counter", *answered, *failed,
        "# TYPE container_cpu_usage_seconds counter", *busy,
        "# TYPE http_request_duration_seconds gauge",
        *(f'http_request_duration_seconds{{quantile="{quantile}"}} 0.1 {at.timestamp()}'
          for quantile in ("0.5", "0.95", "0.99") for at in scrapes),
        "# TYPE process_resident_memory_bytes gauge",
        *(f"process_resident_memory_bytes 400000000 {at.timestamp()}" for at in scrapes),
        "# TYPE process_start_time_seconds gauge",
        *(f"process_start_time_seconds {started} {at.timestamp()}" for at in scrapes),
        "# EOF", ""
    ])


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
            bucket.bucket_id for bucket in buckets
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
        nought = [bucket.bucket_id for bucket in buckets if bucket.error_rate == 0]

        if nought != expected:
            raise AssertionError(
                f"Expected an error rate of nought in the minutes before the first "
                f"failure, {expected}, and no other, and it was nought in {nought}."
            )

        return True

    return assertion
