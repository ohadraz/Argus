"""A window of minutes the service could actually have reported.

Every calm fixture in this suite is a constant - the one input the departure
rule's floors were built for, and the one shape a real service never produces.
What a shop reports is quantised and jittery: an error rate measured over a
couple of hundred requests moves in half-percent steps and lands on a different
one most minutes, and latency read off a mixture of a fast path and a slow one
has three quantiles that each wobble on their own.

A rule tested only against constants is a rule tested against the case it
already handles. These builders produce the other kind, seeded so that a failure
is reproducible: the same seed is the same window, minute for minute, and a test
that goes red goes red every time.

The figures are the Target Service's rather than invented here - a sample of two
hundred, a baseline near one percent, a cache carrying nine pages in ten at
around twenty-five milliseconds and recomputing the rest at around two hundred.
Copied rather than imported, because the shop is another repository: a fixture
that reached into it would fail for reasons about that repository, and the point
of these numbers is the *shape* they give a series, not their exact values.
"""
from __future__ import annotations

import math
import random
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from core import to_iso_minute
from evidence_contract import MetricBucket, RuleLine, RuleReading

# How many requests a minute's figures are measured over, and so how coarse the
# error rate is: two hundred requests report 1.0% and 1.5% and nothing between.
A_MINUTES_SAMPLE = 200

# What the shop fails without anything being wrong, and how far that drifts.
A_QUIET_ERROR_RATE = 0.01
THE_ERROR_RATE_WOBBLES_BY = 0.005

# The two paths a page takes, and how much of the traffic takes the fast one.
# The median falls inside the cached population and the p95 and the p99 inside
# the recomputed one - which is why three quantiles read off this mixture cannot
# be written down as one baseline and a multiplier, and why a fixture that does
# write them that way is testing a service nobody runs.
PAGES_SERVED_FROM_CACHE = 0.9
A_CACHED_PAGE_MS = 25
A_RECOMPUTED_PAGE_MS = 195
THE_PAGE_LATENCY_WOBBLES_BY_MS = 12

A_QUIET_HEAP_BYTES = 440 * 1024**2
THE_HEAP_WOBBLES_BY_BYTES = 12 * 1024**2
THE_HEAP_LIMIT_BYTES = 2 * 1024**3

_WINDOW_STARTS_AT = datetime(2026, 8, 20, 11, 0, tzinfo=UTC)


def a_quiet_window_of(minutes: int, seed: int) -> list[MetricBucket]:
    """`minutes` consecutive minutes of a service with nothing wrong with it.

    Quiet rather than flat, which is the whole point: no two minutes report the
    same error rate, the median moves a millisecond or two either way, and the
    tail sits a few milliseconds above the p95 instead of a hundred and fifty.

    `seed` is required and has no default, so that a window is named by the test
    that uses it rather than shared with every other one. A test wanting several
    unrelated quiet windows asks for several seeds.
    """
    entropy = random.Random(seed)

    return [
        a_quiet_minute_at(
            to_iso_minute(_WINDOW_STARTS_AT + timedelta(minutes=offset)), entropy
        )
        for offset in range(minutes)
    ]


# How long a window the metrics source keeps, how far traffic swings over it either
# side of its average, and how many minutes the paging rule reads its share over.
A_FULL_WINDOW_MINUTES = 360
TRAFFIC_SWINGS_BY = 0.3
THE_RULE_READS_OVER_MINUTES = 5


def a_window_failing_at(rates: Sequence[float],
                        requests_a_minute: int,
                        seed: int,
                        rules_line: RuleLine | None = None) -> list[MetricBucket]:
    """A window of one minute per rate, each request of it failing with that
    chance, on a service whose traffic is never the same two minutes running.

    The requests are counted as well as the failures, because a share of a varying
    count is what a rare failure is read as: one failure in 198 requests and one in
    203 are two readings, and a window of constant traffic hides every rule that
    takes the gap between them for something. Latency and memory stand still, so
    what is dated is dated by the failures.

    `rules_line` puts the paging rule's own series in the window: the share failed
    over the last five minutes, compared with that line.
    """
    entropy = random.Random(seed)
    requests = [_how_many_come_in(minute, requests_a_minute, entropy)
                for minute in range(len(rates))]
    failures = [entropy.binomialvariate(asked, rate)
                for asked, rate in zip(requests, rates, strict=True)]

    return [
        MetricBucket(
            bucket_id=to_iso_minute(_WINDOW_STARTS_AT + timedelta(minutes=minute)),
            error_rate=failures[minute] / requests[minute],
            p50_ms=A_CACHED_PAGE_MS,
            p95_ms=A_RECOMPUTED_PAGE_MS,
            p99_ms=A_RECOMPUTED_PAGE_MS,
            request_volume=requests[minute],
            memory_used_bytes=A_QUIET_HEAP_BYTES,
            memory_limit_bytes=THE_HEAP_LIMIT_BYTES,
            process_start_time_seconds=_WINDOW_STARTS_AT.timestamp(),
            cpu_used_cores=0.77,
            cpu_limit_cores=3.0,
            rule_reading=(
                None if rules_line is None
                else RuleReading(value=_the_share_failed_by(minute, failures, requests),
                                 worse_when="above", line=rules_line)
            )
        )
        for minute in range(len(rates))
    ]


def a_quiet_minute_at(bucket_id: str, entropy: random.Random) -> MetricBucket:
    """One minute of ordinary traffic, measured the way the service measures it.

    The error rate is counted rather than chosen - a request either failed or it
    did not, and the rate is what is left after dividing by the sample - so it
    is quantised by construction and no test has to remember to quantise it.

    The three quantiles are read off the latencies actually served, for the same
    reason. A mixture of a fast path and a slow one is not a distribution
    anybody can write down, and every rule in `anomaly` is asked
    about exactly that mixture in production.
    """
    failures = sum(
        1
        for _ in range(A_MINUTES_SAMPLE)
        if entropy.random() < A_QUIET_ERROR_RATE + entropy.uniform(
            -THE_ERROR_RATE_WOBBLES_BY, THE_ERROR_RATE_WOBBLES_BY
        )
    )
    served = sorted(_a_page_served(entropy) for _ in range(A_MINUTES_SAMPLE))

    return MetricBucket(
        bucket_id=bucket_id,
        error_rate=round(failures / A_MINUTES_SAMPLE, 4),
        p50_ms=_the_quantile_at(served, 0.50),
        p95_ms=_the_quantile_at(served, 0.95),
        p99_ms=_the_quantile_at(served, 0.99),
        request_volume=A_MINUTES_SAMPLE,
        memory_used_bytes=A_QUIET_HEAP_BYTES + entropy.randint(
            -THE_HEAP_WOBBLES_BY_BYTES, THE_HEAP_WOBBLES_BY_BYTES
        ),
        memory_limit_bytes=THE_HEAP_LIMIT_BYTES,
        process_start_time_seconds=_WINDOW_STARTS_AT.timestamp(),
        cpu_used_cores=0.77,
        cpu_limit_cores=3.0
    )


def with_the_error_rate_raised(window: Sequence[MetricBucket],
                               to: float,
                               over: range) -> list[MetricBucket]:
    """The same window with `over`'s minutes failing at about `to`.

    About, not exactly: the minute keeps its own noise and is lifted by it, so
    an incident staged this way has the internal spread a real one has. A stretch
    of identical incident minutes is the same fiction as a stretch of identical
    quiet ones, one level up.
    """
    return [
        bucket.model_copy(update={"error_rate": round(to + bucket.error_rate, 4)})
        if offset in over
        else bucket
        for offset, bucket in enumerate(window)
    ]


def with_the_cpu_saturated(window: Sequence[MetricBucket],
                           over: range) -> list[MetricBucket]:
    """The same window with `over`'s minutes using every core they have.

    Saturation rather than a figure, because that is the condition itself and
    there is no number to choose: usage clamps at capacity, so a saturated minute
    is one where the two are equal. Nothing else about the minute moves, which is
    what makes it a window that departs in this series and in no other.
    """
    return [
        bucket.model_copy(update={"cpu_used_cores": _every_core_of(bucket)})
        if offset in over
        else bucket
        for offset, bucket in enumerate(window)
    ]


def _how_many_come_in(minute: int, requests_a_minute: int, entropy: random.Random) -> int:
    """One minute's requests: the hour's swing, and the scatter of a count."""
    average = requests_a_minute * (
        1 + TRAFFIC_SWINGS_BY * math.sin(2 * math.pi * minute / A_FULL_WINDOW_MINUTES)
    )

    return max(1, round(entropy.gauss(average, math.sqrt(average))))


def _the_share_failed_by(minute: int,
                         failures: Sequence[int],
                         requests: Sequence[int]) -> float:
    """What the paging rule reads at `minute`: failures over requests, across the
    minutes it looks back over."""
    read_over = slice(max(0, minute + 1 - THE_RULE_READS_OVER_MINUTES), minute + 1)

    return sum(failures[read_over]) / sum(requests[read_over])


def _every_core_of(bucket: MetricBucket) -> float:
    """The minute's whole CPU limit, which is what using every core means.

    A minute with no limit has no such figure, and saturating it would write
    `None` into a usage that is always a number.
    """
    if bucket.cpu_limit_cores is None:
        raise ValueError(
            f"The minute [{bucket.bucket_id}] has no CPU limit, so it cannot be "
            f"saturated."
        )

    return bucket.cpu_limit_cores


def _a_page_served(entropy: random.Random) -> int:
    """How long one page took, in whichever of the two paths it took."""
    from_cache = entropy.random() < PAGES_SERVED_FROM_CACHE
    unwobbled = A_CACHED_PAGE_MS if from_cache else A_RECOMPUTED_PAGE_MS

    return unwobbled + entropy.randint(
        -THE_PAGE_LATENCY_WOBBLES_BY_MS, THE_PAGE_LATENCY_WOBBLES_BY_MS
    )


def _the_quantile_at(served: Sequence[int], quantile: float) -> int:
    """The latency at `quantile` of an already-sorted minute, by nearest rank -
    the rule the service itself reports its quantiles by."""
    return served[round(quantile * (len(served) - 1))]
