"""The bar over a service that fails only now and then: how high a series of
noughts goes by chance, and how high a paging rule has let its own series go.

Internal to `anomaly`. A calm of noughts has no spread to draw a bar from, so
the bar over it was nought and two minutes with one failed request each were an
incident. What a series of noughts does by itself is read off the minutes that
failed alone.
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import groupby
from math import exp, log, sqrt
from statistics import median
from typing import Final

from evidence_contract import RuleLine

# How often a window with nothing wrong in it may be read as an incident.
_AS_GOOD_AS_NEVER: Final = 1 / 100

# The most requests of its own minute one failure is taken for. A blip of a
# minute fails alone as well, and taken for one failure its size is the size of
# an incident. Four and not one, because a failure comes with its retries.
_THE_MOST_REQUESTS_ONE_FAILURE_IS_WORTH: Final = 4

# The largest share of the noughts that lone failures can be: at a quarter, a
# minute is as likely to fail as not, and past it no rate answers.
_THE_LARGEST_SHARE_A_RATE_ANSWERS: Final = 0.25


def how_high_chance_takes(readings: Sequence[float],
                          requests: Sequence[int] | None,
                          *,
                          persistence_minutes: int) -> float:
    """The value a series of noughts goes past by chance in fewer than one
    window in a hundred, or nought where one failure is already past chance.

    `readings` are none below nought and at least half of them nought, and
    `requests`, minute for minute, is how many requests each is a share of -
    `None` for a series that is no such share.

    Read off the minutes that failed alone, with a nought either side. An
    incident's minutes come together, so they are not among them, and the rate
    is the calm's whatever else the window holds. From it, the fewest failures
    in a minute that do not come `persistence_minutes` running anywhere in the
    window, nor in its last minute, and half a failure under that many.
    """
    failed = [reading > 0 for reading in readings]
    alone = [
        minute for minute, has_failed in enumerate(failed)
        if has_failed and not any(failed[max(0, minute - 1):minute])
        and not any(failed[minute + 1:minute + 2])
    ]

    if not alone:
        return 0.0

    a_minute = _failures_a_minute(len(alone), of_noughts=failed.count(False))
    failures = 1
    while (len(readings) * _chance_of(failures, a_minute) ** persistence_minutes
           + _chance_of(failures, a_minute)) > _AS_GOOD_AS_NEVER:
        failures += 1

    if failures == 1:
        return 0.0

    return (failures - 0.5) * _what_one_is_worth(alone, readings, requests)


def the_highest_the_rule_let_pass(readings: Sequence[float],
                                  line: RuleLine,
                                  bar: float) -> float:
    """The highest reading of the paging rule's own series among the runs that
    rose above `bar`, came back under it and never passed `line` - or `bar`
    where there was none.

    The rule saw those and did not page, so they are what it takes for ordinary.
    A rule reading its series over five minutes shows one failed request in five
    minutes running, which no count of lone minutes can see. Nothing for a series
    that goes below nought, whose readings do not say how far up from its calm the
    rule lets it go; and nothing for a line at nought, which every rise passes.
    """
    if min(readings) < 0:
        return bar

    runs = [
        (is_above, list(run))
        for is_above, run in groupby(readings, key=lambda reading: reading > bar)
    ]
    came_back = [run for is_above, run in runs[:-1] if is_above]

    return max((max(run) for run in came_back
                if not any(_is_past(line, reading) for reading in run)), default=bar)


def _failures_a_minute(alone: int, *, of_noughts: int) -> float:
    """How many failures a minute shows on average, from how many minutes failed
    alone for each that did not fail.

    A minute that fails with chance `q` stands between two noughts in
    `q(1 - q)` of the noughts' own count, which is solved for `q` and read as a
    count's chance of not being nought."""
    share = min(_THE_LARGEST_SHARE_A_RATE_ANSWERS, alone / of_noughts)
    chance_of_any = (1 - sqrt(1 - 4 * share)) / 2

    return -log(1 - chance_of_any)


def _chance_of(failures: int, a_minute: float) -> float:
    """The chance that a minute shows `failures` or more, where it shows
    `a_minute` on average."""
    exactly = exp(-a_minute)
    fewer = 0.0

    for count in range(failures):
        fewer += exactly
        exactly *= a_minute / (count + 1)

    return max(0.0, 1 - fewer)


def _what_one_is_worth(alone: Sequence[int],
                       readings: Sequence[float],
                       requests: Sequence[int] | None) -> float:
    """What one failure moves the series by: the median of the minutes that
    failed alone, and no more than a few requests of them."""
    reads = median(readings[minute] for minute in alone)

    if requests is None:
        return reads

    one_request = median(1 / max(1, requests[minute]) for minute in alone)

    return min(reads, _THE_MOST_REQUESTS_ONE_FAILURE_IS_WORTH * one_request)


def _is_past(line: RuleLine, reading: float) -> bool:
    return reading >= line.at if line.fires_on_it else reading > line.at
