"""What Argus asks of a service's figures, whichever source they are read from: which a
minute cannot be made without, which are whole numbers, and what one that is missing
says.

A source's adapter says what each figure is asked for by and what it was answered with;
what that makes of a minute, and of the window, is decided here. A figure goes by the
name of its field in `MetricBucket`, and which are needed is read off that type, so that
the two cannot disagree. Pure functions, naming no source.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto
from typing import Final, get_args

from evidence_contract import (
    MAY_GO_UNREPORTED,
    RULE_READING_FIELD,
    Measure,
    MetricBucket,
    RuleReading,
)

# The field a minute is told by, which is no figure of it.
_THE_MINUTE: Final = "bucket_id"

_FIGURES: Final = {name: field for name, field in MetricBucket.model_fields.items()
                   if name not in (_THE_MINUTE, RULE_READING_FIELD)}

# The figures a minute cannot be made without. What an absence of any other says is told
# beside its field.
EVERY_MINUTE_NEEDS: Final = frozenset(name for name, field in _FIGURES.items()
                                      if field.is_required())

# The figures counted in whole numbers, which a source may answer as floats.
WHOLE_NUMBERS: Final = frozenset(
    name for name, field in _FIGURES.items()
    if int in (field.annotation, *get_args(field.annotation))
)

# The figures that are how long requests took, each at a quantile.
LATENCIES: Final = ("p50_ms", "p95_ms", "p99_ms")

# The share of requests that failed. It is the one figure a minute needs that a service may
# never have had: a source counts failures from the first on, and a service that has not
# failed yet has none to report.
_ERROR_RATE: Final = "error_rate"

# The figures that were there at some time, whatever became of the service, where each is
# asked for by the right name. One that may go unreported is among them, though no minute
# needs it: none in a whole day is worth saying, and any is a sign that the service is heard
# from. In the order they are looked for, which is their record's.
EVERY_SERVICE_HAS_HAD: Final = tuple(
    name for name in _FIGURES
    if (name in EVERY_MINUTE_NEEDS and name != _ERROR_RATE) or name in MAY_GO_UNREPORTED
)


def the_measure_of(figure: str | None) -> Measure:
    """What a series measures that is read as `figure`, or as none of them."""
    if figure == _ERROR_RATE:
        return Measure.ERROR_RATE

    if figure in LATENCIES:
        return Measure.LATENCY

    return Measure.OTHER


def the_minutes_read(readings: Mapping[datetime, Mapping[str, float]],
                     rule_readings: Mapping[datetime, RuleReading]) -> list[MetricBucket]:
    """The minutes of `readings`, each by its figures, in order, with what `rule_readings`
    has of each.

    A minute missing a figure every minute needs is not reported at all, rather than
    reported as zero: a minute of zeros describes a service serving nothing, which is a
    different incident from one nobody heard about.
    """
    return [
        MetricBucket.model_validate({
            _THE_MINUTE: minute,
            **_in_whole_numbers(readings[minute]),
            RULE_READING_FIELD: rule_readings.get(minute)
        })
        for minute in sorted(readings)
        if readings[minute].keys() >= EVERY_MINUTE_NEEDS
    ]


def _in_whole_numbers(reading: Mapping[str, float]) -> dict[str, float | int]:
    """One minute's figures, those counted in whole numbers rounded.

    Rounded rather than truncated: seconds told in milliseconds are
    119.99999999999999 for a latency measured as 120.
    """
    return {figure: round(value) if figure in WHOLE_NUMBERS else value
            for figure, value in reading.items()}


class Missing(Enum):
    """What figures that were never there say, taken together."""

    NOTHING = auto()
    # None of them was there: nobody heard from the service. It is down, or new, or its
    # names are all wrong, and nothing a source answers tells these apart.
    THE_SERVICE = auto()
    # Only such as perhaps nobody reports, and the minutes are read without them.
    WHAT_NOBODY_REPORTS = auto()
    # One the service has had, beside others that were there: it is named otherwise in
    # the source, and each of the window's minutes lacks it.
    A_FIGURE_OF_ITS_OWN = auto()


@dataclass(frozen=True)
class NeverThere:
    """The figures every service has had that neither the window nor a day has, and the
    ends of the days they were looked for in."""

    figures: frozenset[str]
    looked_in_the_days_to: tuple[datetime, ...]

    @property
    def says(self) -> Missing:
        if not self.figures:
            return Missing.NOTHING

        if self.figures == frozenset(EVERY_SERVICE_HAS_HAD):
            return Missing.THE_SERVICE

        if self.figures <= MAY_GO_UNREPORTED:
            return Missing.WHAT_NOBODY_REPORTS

        return Missing.A_FIGURE_OF_ITS_OWN


# Whether a source had anything for a figure in the day before a moment.
type WasThere = Callable[[str, datetime], bool]


def the_figures_never_there(readings: Mapping[datetime, Mapping[str, float]],
                            was_there: WasThere,
                            *,
                            until: datetime,
                            today: datetime) -> NeverThere:
    """The figures every service has had that are in none of `readings`, the minutes of a
    window up to `until`, nor in the day that ended then - or, where that day has none of
    them, nor in the day up to `today`.

    The window alone does not say why it lacks one. An idle service has no latency, one
    that is down has nothing, and one whose metrics a deploy renamed has stopped answering
    under the old name. Each had it that day, and is left for the window to say.

    A day with none of them says nothing of their names: its samples aged out, or were
    never taken. Those of the day up to `today` are asked for then, by themselves, since a
    source limits how much one question may span. A window that ends in the present asks
    nothing more: its day is today. An incident whose figures were all renamed since, read
    once its samples are gone, is therefore an empty window, with nothing missing.
    """
    absent = [figure for figure in EVERY_SERVICE_HAS_HAD
              if not any(figure in reading for reading in readings.values())]
    never_there = frozenset(figure for figure in absent if not was_there(figure, until))

    if never_there != frozenset(EVERY_SERVICE_HAS_HAD) or until >= today:
        return NeverThere(never_there, (until,))

    return NeverThere(frozenset(figure for figure in absent if not was_there(figure, today)),
                      (until, today))
