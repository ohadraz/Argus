"""The incident an investigation is about: the alert, and the minutes around it.

One incident, built the same way everywhere, so that a window named in one
test file means the same thing in the next. The error rates are what make a
minute anomalous or not - the onset is measured from them, and every default
retrieval window is anchored on it.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from core import to_iso
from core.models import AlarmClaim, Alert
from evidence_contract import MetricBucket, RuleReading

# Long enough for the anomaly detector to have a baseline to depart from.
CALM_MINUTES = 10

CALM_ERROR_RATE = 0.01
_CALM_P50_MS = 80
_CALM_P95_MS = 200
_CALM_P99_MS = 350

_REQUEST_VOLUME = 1000
# Flat across every window here: these incidents are about the error rate, and
# a leak is the one shape none of them stages.
_CALM_MEMORY_BYTES = 440 * 1024**2
PROCESS_STARTED_AT = 1_756_000_000.0
# What the shop's cores are doing when nothing is wrong: a quarter of the three
# replicas it is sized for. Named beside the heap's calm figure because it is the
# same kind of fact, and because a case that pins the row the model reads has to
# name these columns without repeating their values.
CALM_CPU_CORES = 0.77
CALM_CPU_CAPACITY_CORES = 3.0

_WINDOW_START = datetime(2026, 8, 20, 11, 0, tzinfo=UTC)
AN_ALERT_TIME = datetime(2026, 8, 20, 11, 8, tzinfo=UTC)
# How long a shop that stopped reporting got to report first, and therefore where
# its window stops. Shorter than the calm stretch above, so the last row lands
# well before the alert - which is the whole of the evidence that anything is
# missing, since nothing in front of the model says what time it is now.
_MINUTES_BEFORE_THE_SHOP_WENT_QUIET = 6
# The minute an absence began: the first one with no reading, which is the minute
# after the last one that has a reading. Not the last minute that reported - that
# one is a minute the shop was well and said so.
A_STATED_ONSET_OF_AN_ABSENCE = _WINDOW_START + timedelta(
    minutes=_MINUTES_BEFORE_THE_SHOP_WENT_QUIET
)
# Far outside the window, because that is the case a stated onset exists for: a
# check that reconciles stored values against the records behind them finds what
# went wrong long after the writing did, and the minute it dates is one no
# retrievable series covers. A week is what a weekly check implies.
A_STATED_ONSET = _WINDOW_START - timedelta(days=7)
# How many minutes the window holds before the alert's own: the window starts
# this many minutes before the alert fired.
MINUTES_BEFORE_THE_ALERT = int((AN_ALERT_TIME - _WINDOW_START) / timedelta(minutes=1))

A_SERVICE = "kuki"


def an_alert(started_at: datetime | None = AN_ALERT_TIME,
             stated_onset: datetime | None = None,
             claim: AlarmClaim = AlarmClaim.A_SERIES_CONDITION,
             stale_entry_keys: tuple[str, ...] | None = None,
             rule: str | None = None) -> Alert:
    """The alert that opened the incident.

    `started_at` is a parameter because its absence is a real case - an alert
    that never said when it fired - and it decides where a default log window
    ends.

    `stated_onset` is absent by default because almost every alert leaves it so,
    and because leaving it so is what keeps these builders describing the
    ordinary incident: a rule watching a series reports a minute the loop
    measures for itself, and the measurement wins wherever there is one. An
    alert states one only where it knows something no series carries, so a test
    that wants the stated minute used has to hand the loop a window with nothing
    in it as well.

    `stale_entry_keys` is absent for a different reason: not that it is rare,
    but that it is the one field on an alert the model must never be shown. It
    is a parameter so a case can put real addresses on the alert and watch them
    not arrive. The count goes with them because the model refuses a pair that
    does not account for itself.

    `claim` is a series condition by default, which is what the alert name here
    already is and what almost every rule in any stack is. A case hands in the
    other reading to stage a rule whose subject no series carries - and that is
    the whole of what decides whether a window with no departure in it closes
    the incident or says nothing about it.

    `rule` is absent by default because an alert naming no rule is read for the
    five fixed series alone, which is what every case written before a rule's
    own series could be read stages. A case names one to have the window read
    for it - and to ask what follows when the window carries that series, or
    does not.
    """
    return Alert(
        service=A_SERVICE,
        alert_name="HighErrorRate",
        started_at=started_at,
        stated_onset=stated_onset,
        claim=claim,
        stale_entry_keys=stale_entry_keys,
        stale_entries_found=None if stale_entry_keys is None else len(stale_entry_keys),
        rule=rule
    )


def a_window_that_starts_calm() -> list[MetricBucket]:
    """Minutes with a locatable onset: a calm baseline, then a departure."""
    return a_window_of([CALM_ERROR_RATE] * CALM_MINUTES + [0.09, 0.18])


def a_window_that_starts_mid_incident() -> list[MetricBucket]:
    """Already elevated at its earliest minute, so the onset is only a lower
    bound - the incident began before anything Argus can see."""
    return a_window_of([0.30, 0.28, 0.25, 0.21, 0.20, 0.19])


def a_window_that_stops_reporting() -> list[MetricBucket]:
    """Calm minutes that simply stop, well before the alert fired.

    The shape of a monitoring blind spot, and not a short window: the minutes
    before the onset are all there and all ordinary, and every minute from the
    onset on is missing rather than flat or zeroed. Nothing departs anywhere,
    because the minutes that would have departed are the absent ones.
    """
    return a_window_of([CALM_ERROR_RATE] * _MINUTES_BEFORE_THE_SHOP_WENT_QUIET)


def a_steady_window(rule_reading: RuleReading | None = None) -> list[MetricBucket]:
    """No minute departs from the baseline, so there is no onset to find.

    `rule_reading` is every minute's reading of the paging rule's series, the
    same one throughout so that series is as steady as the rest. Absent by
    default: a window read for no rule carries none.
    """
    minutes = CALM_MINUTES + 2

    return a_window_of([CALM_ERROR_RATE] * minutes, rule_readings=[rule_reading] * minutes)


def a_steady_window_that_stops_before_the_alert() -> list[MetricBucket]:
    """Steady minutes up to the one before the alert fired, and not that one.

    What a source that reports a minute only once it is over answers when it is
    asked moments after the alert: every minute before the alert's own, and
    nothing yet for the minute the alert fired in.
    """
    return a_window_of([CALM_ERROR_RATE] * MINUTES_BEFORE_THE_ALERT)


def a_window_of(error_rates: list[float],
                cache_hit_ratios: list[float | None] | None = None,
                rule_readings: Sequence[RuleReading | None] | None = None
                ) -> list[MetricBucket]:
    """Minutes carrying these error rates, and nothing else worth noticing.

    `cache_hit_ratios` is the one reading here that can genuinely be absent,
    and it is a parameter because absent and zero are different facts: a
    service consulting no cache has no hit ratio, and a cache answering
    nothing has one of zero. Anything rendering the window has to keep those
    apart, and a builder that could only produce one of them could not ask.

    `rule_readings` is absent for the same reason: a window read for no rule
    carries no reading of one, which is not a reading of zero.
    """
    ratios = cache_hit_ratios if cache_hit_ratios is not None else [None] * len(error_rates)
    readings = rule_readings if rule_readings is not None else [None] * len(error_rates)

    return [
        MetricBucket(
            bucket_id=_the_minute_at(offset),
            error_rate=error_rate,
            p50_ms=_CALM_P50_MS,
            p95_ms=_CALM_P95_MS,
            p99_ms=_CALM_P99_MS,
            request_volume=_REQUEST_VOLUME,
            memory_used_bytes=_CALM_MEMORY_BYTES,
            process_start_time_seconds=PROCESS_STARTED_AT,
            cpu_used_cores=CALM_CPU_CORES,
            cpu_limit_cores=CALM_CPU_CAPACITY_CORES,
            cache_hit_ratio=ratio,
            rule_reading=reading
        )
        for offset, (error_rate, ratio, reading) in enumerate(
            zip(error_rates, ratios, readings, strict=True)
        )
    ]


def the_onset_of(buckets: list[MetricBucket]) -> str:
    """The minute a window's first departure lands in.

    Derived from the buckets rather than restated as a constant, so a test
    asserting what the model was told about the onset cannot drift from the
    window it was given.
    """
    calm = [bucket for bucket in buckets if bucket.error_rate <= CALM_ERROR_RATE]

    return to_iso(buckets[len(calm)].bucket_id)


def _the_minute_at(offset: int) -> datetime:
    return _WINDOW_START + timedelta(minutes=offset)
