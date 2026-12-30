"""A service's minutes, as whatever monitors it reports them.

The port's own vocabulary lives here rather than beside the adapter, so that
naming what a source needs never costs importing the vendor it talks to.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from evidence_contract import MetricBucket, RuleSeries, SeriesQuery, Unit


class MetricsSource(Protocol):
    """What Argus needs from whatever monitors a deployment's services: the minute
    buckets of one of them, `service`, between two instants, chronological, one
    per minute - and, where a rule's series is named, that series' reading on each
    minute it answers for. `None` names none.

    A `Protocol` so that a test doubling it has something introspectable, and
    so that the read tier names the port rather than any vendor behind it.
    Raises `MetricsSourceUnavailable` where the source cannot be read, holds
    another service's metrics with nothing to tell the two apart, or answers for some
    figures of a service and never for another, which it then has under some other name.
    The CPU in use is no such figure: where nobody reports it, the minutes come without.
    An empty list already means a window nobody heard from - of a service that is down
    or new, or whose samples aged out or were never taken - and another service's
    minutes would come back in the shape of a right answer. A source asked by names that
    are all wrong answers nothing either, so that too is an empty list. The rule's
    series is not part of that promise: a source that cannot read it leaves the
    readings off and serves the window.
    """

    def __call__(self,
                 service: str,
                 started_at: datetime,
                 ended_at: datetime,
                 rule_series: RuleSeries | None) -> list[MetricBucket]: ...


class Measure(StrEnum):
    """What a series measures, as far as anything that reads the incident
    needs to know: the error rate every reader is already given, a latency
    every reader is already given at its levels, or something else."""

    ERROR_RATE = "error_rate"
    LATENCY = "latency"
    OTHER = "other"


@dataclass(frozen=True)
class SeriesKind:
    """What a rule's series is, said by the source that runs its query.

    `unit` is the unit the query's own metric carries, and `None` where the
    query does something to it that may change the unit, or the metric carries
    none - unknown, never guessed.
    """

    measures: Measure
    unit: Unit | None


class SeriesClassifier(Protocol):
    """How the read tier learns what a rule's series measures of `service`.

    The query is in the source's own language, so only the source's adapter
    can say what it means - and whether it is the figure that service is read by,
    or the same figure of another, or of several together. A `Protocol` so a test stands it in with
    `create_autospec`; bound where the process starts to the one adapter this
    deployment reads metrics through. Never raises: a query it cannot read
    measures something else, in no unit it can say.
    """

    def __call__(self, service: str, query: SeriesQuery, /) -> SeriesKind: ...


class MetricsSourceUnavailable(Exception):
    """The metrics source gave no answer, whatever the reason.

    A refusal is among its causes - a query the source will not run is one -
    beside a source nothing reaches and an answer that cannot be read. So it never
    says that asking again would fare better, and no loop may wait it out.

    An exception rather than an empty window, because an empty window already
    means something - a service nobody heard from - and "nobody could ask" is
    a different answer.
    """
