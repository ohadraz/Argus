"""Both metrics-source ports, answered from memory.

Built from a `MetricsState`, and changed by nothing: the ports only read.
Everything it says is what the ports promise and their suite pins over both
adapters: the minutes a window holds, chronological, from the first to begin
at or after its start to the one its end falls in; a rule's series read on the
minutes it answers for, and left off - never refused - where it cannot be
read; another service's window refused; and every query measuring something
else, in no unit it can say, since it reads no query language at all.

A minute lacking a figure every minute needs is left out of its window. Where every
minute in the window and in the day it ends lacks the same one, and has another, the window
is refused. It has no clock: what a source does about a day it has nothing of, by asking
after today, is its adapter's alone.

A seed no source could report is refused when the double is built, rather
than answered: a figure that is no number (a source's NaN is no reading, and
never reaches a bucket), a minute already carrying a rule's reading (which
rule's series is read is the caller's), and a figure lacking that a minute may be without,
or on a minute not held.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Final

from core import to_iso
from evidence_contract import Measure, MetricBucket, RuleReading, RuleSeries, SeriesQuery
from metrics_source import MetricsSourceUnavailable, SeriesKind

from metrics_source_double.state import MetricsState

_A_MINUTE: Final = timedelta(minutes=1)
_A_DAY: Final = timedelta(days=1)

# The figures that may be lacking: those a minute needs, but the error rate. A service that
# has not failed yet has none, and what its source answers then is that source's to read.
_MAY_BE_LACKING: Final = frozenset(
    name for name, field in MetricBucket.model_fields.items() if field.is_required()
) - {"bucket_id", "error_rate"}

# The figures that say a service was heard from, on a minute that has any of them: its CPU
# too, which no minute needs, since every service uses some.
_A_SIGN_OF_IT: Final = _MAY_BE_LACKING | {"cpu_used_cores"}


class InMemoryMetrics:
    """One service's metrics held in memory: called, a window's minutes; asked to
    `classify`, what a query measures.

    `unreachable` builds a source nothing reaches: every window is refused.
    Classifying reads no source, so it answers whatever `unreachable` says.
    """

    def __init__(self, state: MetricsState, *, unreachable: bool = False) -> None:
        _refuse_what_no_source_holds(state)
        self._service = state.service
        self._minutes = sorted(state.minutes, key=lambda bucket: bucket.bucket_id)
        self._series = {held.query: dict(held.readings) for held in state.series}
        self._lacking = frozenset(state.lacking)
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
        self._refuse_a_figure_never_there(first, last)
        readings = self._series.get(rule_series.query, {}) if rule_series is not None else {}

        return [
            _with_its_reading(bucket, rule_series, readings)
            for bucket in self._minutes
            if first <= bucket.bucket_id <= last
            and not any((bucket.bucket_id, figure) in self._lacking for figure in _MAY_BE_LACKING)
        ]

    def _refuse_a_figure_never_there(self, first: datetime, last: datetime) -> None:
        had = {
            figure
            for bucket in self._minutes
            if min(first, last - _A_DAY) <= bucket.bucket_id <= last
            for figure in _A_SIGN_OF_IT
            if getattr(bucket, figure) is not None
            and (bucket.bucket_id, figure) not in self._lacking
        }
        never_there = sorted(_MAY_BE_LACKING - had)

        if first <= last and had and never_there:
            raise MetricsSourceUnavailable(
                f"the source never had [{', '.join(never_there)}] of [{self._service}]"
            )

    def classify(self, service: str, query: SeriesQuery, /) -> SeriesKind:
        """Something else, in no unit it can say: this source reads no query."""
        return SeriesKind(measures=Measure.OTHER, unit=None)


def _refuse_what_no_source_holds(state: MetricsState) -> None:
    for bucket in state.minutes:
        if bucket.rule_reading is not None:
            raise ValueError(f"minute [{to_iso(bucket.bucket_id)}] carries a rule's reading: "
                             f"the caller's series says which")

        figures = bucket.model_dump(exclude={"bucket_id", "rule_reading"}).values()

        if any(isinstance(figure, float) and not math.isfinite(figure) for figure in figures):
            raise ValueError(f"minute [{to_iso(bucket.bucket_id)}] holds a figure that is "
                             f"no number")

    minutes_held = {bucket.bucket_id for bucket in state.minutes}

    for minute, figure in state.lacking:
        if minute not in minutes_held or figure not in _MAY_BE_LACKING:
            raise ValueError(f"[{figure}] is lacking on [{to_iso(minute)}]: that minute is not "
                             f"held, or may be without it")

    for held in state.series:
        if any(not math.isfinite(value) for _, value in held.readings):
            raise ValueError(f"series [{held.query}] holds a reading that is no number")


def _with_its_reading(bucket: MetricBucket,
                      rule_series: RuleSeries | None,
                      readings: dict[datetime, float]) -> MetricBucket:
    """The minute, carrying the rule's reading on it where the series answers
    for it."""
    value = readings.get(bucket.bucket_id)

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
