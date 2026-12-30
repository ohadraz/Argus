"""The pauses an incident takes, and how long a clear stretch has to be to be more than
one of them (spec §16).

Internal to `anomaly`. An onset is reached back across such a pause, a recovery has to
outlast it, and a minute nobody read in one is no end.
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import dropwhile, pairwise
from typing import NamedTuple

from anomaly.departing import FEWEST_CALM_MINUTES, AnomalyThresholds, run_length_from


class _Run(NamedTuple):
    """Departed minutes side by side, named by the first and the last of them."""

    first: int
    last: int


def clear_minutes_a_recovery_has_to_show(departures: Sequence[bool],
                                         thresholds: AnomalyThresholds,
                                         began: int | None) -> int:
    """How many clear minutes in a row this service has to hold before a recovery
    from the incident that began at the minute `began` counts, given which of the
    window's minutes departed: one more than the longest pause the incident has taken
    twice, so one where it has taken none twice. `began` is `None` where nothing dates
    the incident, and the whole window is then the stretch it is in.

    A pause taken twice proves nothing, because the service has twice been exactly
    that well and gone back. Twice, rather than the longest outright: the clear
    stretch a recovery is accruing is itself the longest there is, and happens once
    (spec §16).

    A pause is the incident's in two places. One is the stretch it is in
    (`_the_stretch_it_is_in`), from the first run there that lasted. The other is
    between two runs that each lasted, however far apart and whatever single minutes
    lie between them, since one stray inside a real cycle would otherwise make its
    pauses unequal and hide it. Never pooled: a length seen once in each has not been
    taken twice. Strays of the calm are in neither, which on a service that answers
    few requests fall at equal distances by chance, and hours before.

    Where no run lasted every pause counts. That is a service that flaps a minute at a
    time, with no calm to tell from its rhythm.
    """
    runs = _the_runs_of(departures)
    lasting = [run for run in runs
               if run.last - run.first + 1 >= thresholds.persistence_minutes]

    if not lasting:
        return 1 + _the_longest_pause_taken_twice(runs)

    its_own = _the_stretch_it_is_in(runs, began) if began is not None else runs
    from_the_first_that_lasted = dropwhile(lambda run: run not in lasting, its_own)

    return 1 + max(_the_longest_pause_taken_twice(lasting),
                   _the_longest_pause_taken_twice(list(from_the_first_that_lasted)))


def _the_runs_of(departures: Sequence[bool]) -> list[_Run]:
    """The runs of departed minutes, in window order."""
    return [
        _Run(first, first + run_length_from(departures, first) - 1)
        for first, departed in enumerate(departures)
        if departed and (first == 0 or not departures[first - 1])
    ]


def _the_stretch_it_is_in(runs: Sequence[_Run], began: int) -> Sequence[_Run]:
    """The runs from the first still going at `began` or later, and those before it
    until twenty clear minutes part one from the next."""
    start = next((index for index, run in enumerate(runs) if run.last >= began),
                 len(runs) - 1)

    while start > 0 and _the_pause_between(runs[start - 1], runs[start]) < FEWEST_CALM_MINUTES:
        start -= 1

    return runs[start:]


def _the_longest_pause_taken_twice(runs: Sequence[_Run]) -> int:
    """The longest pause between these runs that two pairs of them share, or nought.

    Between two runs, so neither the calm a window opens with nor the clear minutes it
    ends on is one: each has a departure on one side only, and the last of them is the
    recovery being waited for. The run after a pause need not last. A flap is made of
    single minutes, and asked for more it would have no pauses at all.
    """
    pauses = [_the_pause_between(before, after) for before, after in pairwise(runs)]

    return max((pause for pause in pauses if pauses.count(pause) > 1), default=0)


def _the_pause_between(before: _Run, after: _Run) -> int:
    return after.first - before.last - 1
