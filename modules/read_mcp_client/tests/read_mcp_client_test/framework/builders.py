"""What a service logged and measured, as each source's port hands it over."""

from __future__ import annotations

from datetime import datetime

from evidence_contract import LogEntry, MetricBucket, RuleReading


def a_metric_at(minute: datetime,
                *,
                error_rate: float = 0.01,
                rule_reading: RuleReading | None = None) -> MetricBucket:
    """A minute of a service serving as it does on any other, but for what a case
    says of it."""
    return MetricBucket(
        bucket_id=minute,
        error_rate=error_rate,
        p50_ms=40,
        p95_ms=200,
        p99_ms=350,
        request_volume=1000,
        memory_used_bytes=440 * 1024**2,
        memory_limit_bytes=2 * 1024**3,
        process_start_time_seconds=1_756_000_000.0,
        cpu_used_cores=0.77,
        cpu_limit_cores=3.0,
        rule_reading=rule_reading
    )


def a_success_at(moment: datetime) -> LogEntry:
    return LogEntry(at=moment, text="INFO target-service: request succeeded")


def a_failure_at(moment: datetime) -> LogEntry:
    return LogEntry(at=moment, text="ERROR target-service: request failed")


def a_cause_at(moment: datetime) -> LogEntry:
    return LogEntry(at=moment, text="WARN target-service: feature flag 'checkout-v2' toggled "
                                    "from 'off' to 'on'")
