"""Where a series left the level it had kept, and stayed away from it (spec §16).

Internal to `anomaly`: an onset is followed back to such a minute, and an alarm
that comes hours into its incident is dated by one.
"""

from __future__ import annotations

from collections.abc import Sequence
from statistics import median

from anomaly.departing import (
    FEWEST_CALM_MINUTES,
    THE_QUIETEST_MINUTES,
    AnomalyThresholds,
    JudgedSeries,
    departure_threshold,
    minutes_above,
    run_length_from,
)


def where_one_left_its_level(each_series: Sequence[JudgedSeries],
                             thresholds: AnomalyThresholds,
                             *,
                             up_to: int) -> int | None:
    """The first minute, no later than `up_to`, at which one of `each_series` left the
    level it had kept and since which it has stayed away from it, or `None`."""
    return next(
        (minute for minute in range(FEWEST_CALM_MINUTES, up_to + 1)
         if any(_left_its_level(series, minute, thresholds, up_to=up_to)
                for series in each_series)),
        None
    )


def _left_its_level(series: JudgedSeries,
                    minute: int,
                    thresholds: AnomalyThresholds,
                    *,
                    up_to: int) -> bool:
    """Whether `series` left the level it had kept at `minute`, for the one it is at
    `up_to`.

    The level it left, and the bar over it, are those of the quietest half of everything
    before the minute: the calm a recovery from it would be measured against. It is past
    the bar in that minute and the next, and in most of the twenty from it on, or of as
    many as the window has.

    From there to `up_to` it never came back for twenty minutes, and most of the way it
    was past the bar and nearer what it reads from `up_to` on than the level it left. A
    new version that takes half again the memory moved the series too, and a leak that
    begins hours later did not begin there.
    """
    before = series.before(minute)

    if len(before.readings) < FEWEST_CALM_MINUTES:
        return False

    bar = departure_threshold(before, thresholds, THE_QUIETEST_MINUTES)
    past = minutes_above(series.values[minute:], bar)

    if (run_length_from(past, 0) < thresholds.persistence_minutes
            or not _most(past[:FEWEST_CALM_MINUTES])
            or run_length_from(with_short_pauses_joined(past), 0) <= up_to - minute):
        return False

    level = median(THE_QUIETEST_MINUTES.minutes(before.readings))
    where_it_is_now = median(
        value for value in series.values[up_to:up_to + FEWEST_CALM_MINUTES] if value is not None
    )

    return _most(minutes_above(series.values[minute:up_to + 1],
                               max(bar, (level + where_it_is_now) / 2)))


def with_short_pauses_joined(past: Sequence[bool]) -> list[bool]:
    """`past`, with every pause of fewer than `FEWEST_CALM_MINUTES` between two
    minutes past the line counted as past it."""
    joined = list(past)
    the_last_past: int | None = None

    for index, is_past in enumerate(past):
        if not is_past:
            continue

        if the_last_past is not None and index - the_last_past - 1 < FEWEST_CALM_MINUTES:
            joined[the_last_past:index] = [True] * (index - the_last_past)

        the_last_past = index

    return joined


def _most(minutes: Sequence[bool]) -> bool:
    return sum(minutes) * 2 > len(minutes)
