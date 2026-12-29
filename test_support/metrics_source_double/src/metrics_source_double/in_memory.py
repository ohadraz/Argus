"""Both metrics-source ports, answered from memory.

Built from a `MetricsState`, and changed by nothing: the ports only read.
Everything it says is what the ports promise and their suite pins over both
adapters: the minutes a window holds, chronological, from the first to begin
at or after its start to the one its end falls in; a rule's series read on the
minutes it answers for, and left off - never refused - where it cannot be
read; another service's window refused, and so is one where no minute is held in it
or in the day it ends; and every query measuring something else, in no unit it can say,
since it reads no query language at all.

A seed no source could report is refused when the double is built, rather
than answered: a figure that is no number (a source's NaN is no reading, and
never reaches a bucket), and a minute already carrying a rule's reading (which
rule's series is read is the caller's).
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Final

from core import parse_iso, to_iso
from evidence_contract import MetricBucket, RuleReading, RuleSeries, SeriesQuery
from metrics_source import Measure, MetricsSourceUnavailable, SeriesKind

from metrics_source_double.state import MetricsState

_A_MINUTE: Final = timedelta(minutes=1)
_A_DAY: Final = timedelta(days=1)


class InMemoryMetrics:
    """One service's metrics held in memory: called, a window's minutes; asked to
    `classify`, what a query measures.

    `MetricsSourceUnavailable` where it holds no minute in the window or in the day
    that ends with it: a service that was never there is not one that went quiet. A window
    with no whole minute in it is answered with none, before that is asked.

    `unreachable` builds a source nothing reaches: every window is refused.
    Classifying reads no source, so it answers whatever `unreachable` says.
    """

    def __init__(self, state: MetricsState, *, unreachable: bool = False) -> None:
        _refuse_what_no_source_holds(state)
        self._service = state.service
        self._minutes = sorted(state.minutes, key=lambda bucket: parse_iso(bucket.bucket_id))
        self._series = {held.query: dict(held.readings) for held in state.series}
        self._unreachable = unreachable

    def __call__(self,
                 service: str,
                 started_at: datetime,
                 ended_at: datetime,
                 rule_series: RuleSeries | None) -> list[MetricBucket]:
        if self._unreachable:
            raise MetricsSourceUnavailable("the source is not reachable")

        if service != self._service:
            raise MetricsSourceUnavailable(
                f"the metrics held here are [{self._service}]'s, and not [{service}]'s"
            )

        first = _the_first_minute_at_or_after(started_at)
        last = _the_minute_of(ended_at)

        if last < first:
            return []

        if not self._holds_a_minute_between(min(first, last - _A_DAY), last):
            raise MetricsSourceUnavailable(
                f"nothing is held of [{service}] in the day to [{to_iso(last + _A_MINUTE)}]"
            )

        readings = self._series.get(rule_series.query, {}) if rule_series is not None else {}

        return [
            _with_its_reading(bucket, rule_series, readings)
            for bucket in self._minutes
            if first <= parse_iso(bucket.bucket_id) <= last
        ]

    def _holds_a_minute_between(self, first: datetime, last: datetime) -> bool:
        return any(first <= parse_iso(bucket.bucket_id) <= last for bucket in self._minutes)

    def classify(self, service: str, query: SeriesQuery, /) -> SeriesKind:
        """Something else, in no unit it can say: this source reads no query."""
        return SeriesKind(measures=Measure.OTHER, unit=None)


def _refuse_what_no_source_holds(state: MetricsState) -> None:
    for bucket in state.minutes:
        if bucket.rule_reading is not None:
            raise ValueError(f"minute [{bucket.bucket_id}] carries a rule's reading: "
                             f"the caller's series says which")

        figures = bucket.model_dump(exclude={"bucket_id", "rule_reading"}).values()

        if any(isinstance(figure, float) and not math.isfinite(figure) for figure in figures):
            raise ValueError(f"minute [{bucket.bucket_id}] holds a figure that is no number")

    for held in state.series:
        if any(not math.isfinite(value) for _, value in held.readings):
            raise ValueError(f"series [{held.query}] holds a reading that is no number")


def _with_its_reading(bucket: MetricBucket,
                      rule_series: RuleSeries | None,
                      readings: dict[datetime, float]) -> MetricBucket:
    """The minute, carrying the rule's reading on it where the series answers
    for it."""
    value = readings.get(parse_iso(bucket.bucket_id))

    if rule_series is None or value is None:
        return bucket

    return bucket.model_copy(update={"rule_reading": RuleReading(
        value=value, worse_when=rule_series.worse_when, line=rule_series.line
    )})


def _the_minute_of(moment: datetime) -> datetime:
    return moment.replace(second=0, microsecond=0)


def _the_first_minute_at_or_after(moment: datetime) -> datetime:
    minute = _the_minute_of(moment)

    return minute if minute == moment else minute + _A_MINUTE
