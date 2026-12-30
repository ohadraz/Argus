"""The lines and the windows every `anomaly` suite asks its questions of.

Shared by the suites of `anomaly`, which ask the parts of one rule about the same
windows. These are stated rather than sampled - a figure per minute,
written down by the test - so every expectation is arithmetic on what the test
wrote. `windows.py` holds the other kind: the quantised, jittery minutes a real
service reports.
"""

from __future__ import annotations

from collections.abc import Container, Sequence
from datetime import UTC, datetime, timedelta

from anomaly import AnomalySettings, AnomalyThresholds
from evidence_contract import MetricBucket, RuleLine, RuleReading, WorseWhen

# Where these suites draw the algorithm's lines: the numbers the environment
# carries by default. Every expectation in these suites is arithmetic on them.
DEFAULT_THRESHOLDS = AnomalyThresholds(
    deviations_from_baseline=(
        AnomalySettings.model_fields["anomaly_deviations_from_baseline"].default
    ),
    persistence_minutes=AnomalySettings.model_fields["anomaly_persistence_minutes"].default,
    recovery_fraction_of_the_rise=(
        AnomalySettings.model_fields["recovery_fraction_of_the_rise"].default
    )
)

CALM_MINUTES = 6
CALM_P50_MS = 80
CALM_P95_MS = 200
CALM_P99_MS = 350
CALM_MEMORY_BYTES = 440 * 1024**2
CALM_ERROR_RATE = 0.01
_MEMORY_LIMIT_BYTES = 2 * 1024**3

# What every stated window carries and no rule here judges: when it opens, how
# many requests a minute it serves, and how busy its cores are.
_WINDOW_OPENS_AT = datetime(2026, 8, 20, 11, 0, tzinfo=UTC)
_REQUEST_VOLUME = 1000
_CPU_USED_CORES = 0.77
_CPU_LIMIT_CORES = 3.0


def a_window_departing_from(steady_rate: float) -> list[MetricBucket]:
    """The same shape of departure - a calm stretch, then a ninefold rise -
    around whatever rate the service idles at."""
    return a_window_of(
        [steady_rate] * CALM_MINUTES + [steady_rate * 9, steady_rate * 18]
    )


def a_window_of(error_rates: list[float],
                p95_ms_values: list[int] | None = None,
                memory_bytes: list[int] | None = None,
                p50_ms_values: list[int] | None = None,
                p99_ms_values: list[int] | None = None,
                rule_readings: Sequence[float | None] | None = None,
                worse_when: WorseWhen = "above",
                line: RuleLine | None = None,
                requests_a_minute: int = _REQUEST_VOLUME) -> list[MetricBucket]:
    """A window of one minute per error rate, every other series calm unless
    stated, and the rule's series carried where `rule_readings` gives one."""
    latencies = p95_ms_values or [CALM_P95_MS] * len(error_rates)
    medians = p50_ms_values or [CALM_P50_MS] * len(error_rates)
    tails = p99_ms_values or [CALM_P99_MS] * len(error_rates)
    memory = memory_bytes or [CALM_MEMORY_BYTES] * len(error_rates)
    readings = rule_readings or [None] * len(error_rates)

    return [
        MetricBucket(
            bucket_id=_WINDOW_OPENS_AT + timedelta(minutes=offset),
            error_rate=error_rate,
            p50_ms=p50_ms,
            p95_ms=p95_ms,
            p99_ms=p99_ms,
            request_volume=requests_a_minute,
            memory_used_bytes=memory_used,
            memory_limit_bytes=_MEMORY_LIMIT_BYTES,
            process_start_time_seconds=_WINDOW_OPENS_AT.timestamp(),
            cpu_used_cores=_CPU_USED_CORES,
            cpu_limit_cores=_CPU_LIMIT_CORES,
            rule_reading=(
                None if reading is None
                else RuleReading(value=reading, worse_when=worse_when, line=line)
            )
        )
        for offset, (error_rate, p50_ms, p95_ms, p99_ms, memory_used, reading) in enumerate(
            zip(error_rates, medians, latencies, tails, memory, readings, strict=True)
        )
    ]


def with_no_cpu_read_in(minutes: Container[int],
                        window: Sequence[MetricBucket]) -> list[MetricBucket]:
    """`window` with the CPU in use unreported in these of its minutes, by position."""
    return [bucket.model_copy(update={"cpu_used_cores": None}) if minute in minutes else bucket
            for minute, bucket in enumerate(window)]


def a_window_paged_on_the_cpu(readings: Sequence[float | None],
                              line: RuleLine | None = None,
                              error_rates: list[float] | None = None) -> list[MetricBucket]:
    """A window read for a rule on the CPU, calm in everything else unless `error_rates`
    says otherwise. In a minute without a reading the CPU is not reported either."""
    return with_no_cpu_read_in(
        [minute for minute, reading in enumerate(readings) if reading is None],
        a_window_of(error_rates or [CALM_ERROR_RATE] * len(readings),
                    rule_readings=readings, line=line)
    )
