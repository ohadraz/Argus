"""Whether an incident has ended, and at which minute, read off the window's
own minutes rather than off anything Argus did (spec §7.3, §16).

Internal to `anomaly`, which re-exports what a caller outside the package
uses.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from itertools import dropwhile, pairwise
from math import ceil, inf, log
from statistics import median
from typing import Final, NamedTuple

from core import the_minute
from evidence_contract import MetricBucket

from anomaly.chance import A_ROUNDING, chance_of_at_most
from anomaly.departing import (
    FEWEST_CALM_MINUTES,
    THE_QUIETEST_MINUTES,
    WHAT_MOST_RULES_PAGE_ON,
    AnomalyThresholds,
    JudgedSeries,
    departure_threshold,
    is_nought_when_quiet,
    minutes_above,
    persisted_runs,
    run_length_from,
    signals_judged_in,
    the_error_rate_in,
    the_judged_series,
    the_minutes_that_say,
)

# How often an incident still going may read clear by luck for as long as a
# recovery has to hold.
_AS_GOOD_AS_NEVER: Final = 1 / 100

# The longest a verdict is waited for so that luck can be told from a recovery.
_THE_LONGEST_WAIT_TO_RULE_OUT_LUCK: Final = 10

# How many of the calm's minutes are inside the range the service usually keeps to.
_NEARLY_ALL: Final = 9 / 10


# The signals that are one thing read at three places: how slowly the service answers.
_THE_SLOWNESS: Final = ("p50_ms", "p95_ms", "p99_ms")
_THE_HEAP: Final = "memory_used_bytes"


class _AgainstItsCalm(NamedTuple):
    """One judged series beside what its calm says of it."""

    series: JudgedSeries
    # What a minute departs above.
    bar: float
    # Whether the calm the bar was drawn from is all nought.
    is_nought_when_calm: bool

    @property
    def departed(self) -> list[bool]:
        """Which of the window's minutes are above the bar."""
        return minutes_above(self.series.values, self.bar)


def has_recovered_since(buckets: Sequence[MetricBucket],
                        moment: datetime,
                        thresholds: AnomalyThresholds,
                        onset: datetime | None) -> bool:
    """Whether the incident has subsided over the minutes from `moment` onwards
    (spec §7.3).

    Not the departure rule `find_onset` uses, and deliberately not. Starting an
    incident and ending one are different questions asked of the same numbers:
    an onset is the first minute that leaves the quiet stretch, and recovery is
    the incident's own level falling away. Judging recovery on the onset's
    threshold demands a return to indistinguishable-from-quiet, which a service
    still shedding the last of an outage does not reach inside any time it is
    given - and the mitigation that fixed it is then refuted and put back.

    So a minute has recovered once it has fallen most of the way from the
    incident's own level back towards the baseline - and, where the incident is so
    small that its own minutes fall that far, once the service is back where it
    usually is as well (`_the_small_rise`). Both ends come from the
    window: the baseline from the calm before `onset` - the minute the incident
    began, `None` from a caller that holds none (`_against_its_calm`) - and the
    incident from the minutes that departed. A window with no departure in it
    has no incident to have recovered from, and every minute in it counts as
    recovered, so whether anything rose above the calm at all is asked first
    (`rises_above_its_calm`).

    A lone departed minute is not a relapse, for the same reason `find_onset`
    refuses to call one an onset: an incident is a state the service stays in,
    and a single minute that departs has, by the next one, already come back.
    Reading one as evidence against recovery would be worse here than there,
    because the window Mitigation reads only grows - a minute that never leaves
    it denies the verdict for as long as anyone waits, and no length of wait
    buys anything.

    No minute at or after `moment` is **not** recovery. Absence of evidence
    would otherwise confirm a mitigation the instant it was taken, before the
    service had any chance to answer. Nor is a stretch in which no minute has
    fallen clear at all, which is the same situation one reading later: the
    service has not answered yet. That is what keeps the paragraph above from
    reading the single minute since an action as the lone noisy one it is
    entitled to disregard.

    The whole window is passed down rather than the minutes since `moment`,
    because how long a recovery has to hold for is read off the incident - see
    `clear_minutes_a_recovery_has_to_show` - and the minutes since an action
    are the one stretch that cannot say.

    `moment` is passed down as well, and for the opposite reason: the level the
    incident is judged against comes from the minutes before the action, while
    the verdict is evaluated over every minute since it. Two spans with two
    jobs, which is already how the quiet stretch and the judged minutes relate.
    See `_the_incidents_own_level` for what the window Mitigation reads does to
    a level computed over the whole of it.

    A minute the CPU went unread in is no minute here of an incident the paging rule
    sees in the CPU (`_the_minutes_that_say`), so a stretch of nothing else is not
    recovery either.
    """
    buckets = _the_minutes_that_say(buckets, thresholds, onset)
    from_index = _first_index_at_or_after(buckets, moment)

    if from_index is None:
        return False

    still_the_incident = _minutes_still_at_the_incidents_level(
        buckets, thresholds, onset, the_action=from_index
    )

    return _stays_clear_of_the_incident(
        buckets, still_the_incident, from_index, thresholds, onset
    )


def has_recovered_in_part_since(buckets: Sequence[MetricBucket],
                                moment: datetime,
                                thresholds: AnomalyThresholds,
                                onset: datetime | None,
                                acted_in: datetime) -> bool:
    """Whether part of what was wrong when the change was made, in the minute
    `acted_in`, has come back from `moment` on.

    For a service `has_recovered_since` finds still up. Two readings show it and
    either is enough, since each misses what the other sees. One asks each thing
    that can go wrong by itself, against the calm before `onset`
    (`_something_of_it_came_back`). The other takes the window's own quietest half
    for ordinary, and so sees one series fall back to a level it had long held
    (`_the_rise_over_the_quietest_half_came_back`).

    Up as the change was made, and not merely before `moment`: a rollout takes
    minutes, and what it is ending may be over before the last of them.

    A small rise that is not over has not come back, though minutes of it read clear
    (`_the_small_rise`), and only another series can have.
    """
    buckets = _the_minutes_that_say(buckets, thresholds, onset)
    from_index = _first_index_at_or_after(buckets, moment)

    if from_index is None:
        return False

    acted_at = _how_many_come_before(buckets, acted_in)
    a_small_rise = _the_small_rise(buckets, thresholds, onset, from_index)
    remaining = (a_small_rise.rose
                 if a_small_rise is not None and not a_small_rise.is_over_since(from_index)
                 else frozenset())

    return (
        _something_of_it_came_back(buckets, from_index, thresholds, onset, acted_at, remaining)
        or (not remaining
            and _the_rise_over_the_quietest_half_came_back(buckets, moment, thresholds, acted_at))
    )


def _something_of_it_came_back(buckets: Sequence[MetricBucket],
                               from_index: int,
                               thresholds: AnomalyThresholds,
                               onset: datetime | None,
                               acted_at: int,
                               remaining: frozenset[str]) -> bool:
    """Whether the errors, the slowness, the paging rule's own series or the heap was
    part of the incident as the change was made and has come back since - none of them
    where a series it is read at is one of the `remaining`, those of a small rise that is
    not over.

    The slowness is one thing read at three places, and came back where every one of
    them that was up did: a tail that reads clear by luck while the middle is still
    slow is no recovery. The heap says nothing where a new process serves, since
    starting one empties it whatever else it did.
    """
    each = dict(zip(signals_judged_in(buckets), _each_series(buckets, thresholds, onset),
                    strict=True))
    alone = [[judged] for signal, judged in each.items()
             if signal not in (*_THE_SLOWNESS, _THE_HEAP, *remaining)]
    the_slowness = ([] if remaining & {*_THE_SLOWNESS} else
                    [each[signal] for signal in _THE_SLOWNESS])
    a_new_process_serves = a_new_process_serves_since(
        buckets, buckets[from_index].bucket_id, buckets[acted_at].bucket_id
    )
    the_heap = [] if a_new_process_serves or _THE_HEAP in remaining else [each[_THE_HEAP]]

    began = _the_minutes_before(buckets, onset)
    must_hold = _minutes_to_hold_from(from_index, buckets, thresholds, onset)

    def was_up(judged: _AgainstItsCalm) -> bool:
        still = _still_at_its_level(judged, thresholds, from_index)
        the_last_minutes = max(must_hold, _its_own_pauses_ask_for(judged, thresholds, began)) + 1

        return (
            _departs_for_long_enough_to_be_the_incident(
                judged.departed[began or 0:from_index], thresholds
            )
            and any(still[max(0, acted_at - the_last_minutes):acted_at])
        )

    def came_back(judged: _AgainstItsCalm) -> bool:
        since = _still_at_its_level(judged, thresholds, from_index)[from_index:]

        return (
            _stays_clear_for_long_enough_to_be_a_recovery(
                since, _its_own_pauses_ask_for(judged, thresholds, began)
            )
            and not _departs_for_long_enough_to_be_the_incident(since, thresholds)
        )

    what_was_up = [
        [judged for judged in one_thing if was_up(judged)]
        for one_thing in (*alone, the_slowness, the_heap)
    ]

    return any(up and all(came_back(judged) for judged in up) for up in what_was_up)


def _still_at_its_level(judged: _AgainstItsCalm,
                        thresholds: AnomalyThresholds,
                        the_action: int) -> list[bool]:
    """Whether each minute of one series is still up at the level the incident held it
    at before `the_action`."""
    return minutes_above(judged.series.values,
                         _subsided_threshold(judged, thresholds, the_action))


def _its_own_pauses_ask_for(judged: _AgainstItsCalm,
                            thresholds: AnomalyThresholds,
                            began: int | None) -> int:
    """`clear_minutes_a_recovery_has_to_show` of one series.

    From all of its minutes and not from the onset on, which can be dated late: a
    service that flapped on after a revert had its rhythm cut off by it, and read as
    come back in one of its pauses.
    """
    return clear_minutes_a_recovery_has_to_show(judged.departed, thresholds, began)


def _the_rise_over_the_quietest_half_came_back(buckets: Sequence[MetricBucket],
                                               moment: datetime,
                                               thresholds: AnomalyThresholds,
                                               acted_at: int) -> bool:
    """Whether what the window's own quietest half shows as the incident was up as the
    change was made and has come back from `moment` on.

    The quietest half takes a level held for more than half the window to be ordinary,
    so it sees only what rose above that. Up in the last minutes before the change, as
    many as a recovery has to hold for and one more, rather than anywhere in the
    window: a rise that ended earlier did not end with the change.

    Come back is recovered, or clear in every minute read since for however few
    of them there are (`has_been_clear_since`): the part of a service that has not
    failed once since is no more still failing than the whole of one is.
    """
    from_index = _how_many_come_before(buckets, moment)
    still_the_incident = _minutes_still_at_the_incidents_level(
        buckets, thresholds, onset=None, the_action=from_index
    )
    the_last_minutes = _minutes_to_hold_from(from_index, buckets, thresholds, onset=None) + 1

    return (
        any(still_the_incident[max(0, acted_at - the_last_minutes):acted_at])
        and (has_recovered_since(buckets, moment, thresholds, onset=None)
             or has_been_clear_since(buckets, moment, thresholds, onset=None))
    )


def minutes_failing_more_since(buckets: Sequence[MetricBucket],
                               moment: datetime,
                               thresholds: AnomalyThresholds,
                               onset: datetime | None,
                               acted_in: datetime) -> int:
    """How many of the last minutes read, side by side and all from `moment` on,
    failed more of their requests than the service did before the change made in the
    minute `acted_in` - nought where the last did not, or none was read.

    More is by one in twenty (`WHAT_MOST_RULES_PAGE_ON`), above both the bar the calm
    before `onset` sets and the most the service failed in any of the twenty minutes
    before the change: one that fails as it did before is not failing more. The most
    of those and not their middle, so that a flap as bad as the last is no worse.

    Asked of the error rate by itself because a failure that begins with the change
    has no level the incident held, and `has_recovered_since` leaves it out.
    """
    from_index = _first_index_at_or_after(buckets, moment)

    if from_index is None:
        return 0

    rate = _against_its_calm(the_error_rate_in(buckets), thresholds,
                             _the_minutes_before(buckets, onset))
    before_the_change = [bucket.error_rate
                         for bucket in buckets[:_how_many_come_before(buckets, acted_in)]]
    line = max(rate.bar, *before_the_change[-FEWEST_CALM_MINUTES:], 0.0) + WHAT_MOST_RULES_PAGE_ON
    the_latest_first = minutes_above(rate.series.values, line)[from_index:][::-1]

    return run_length_from(the_latest_first, 0)


def a_new_process_serves_since(buckets: Sequence[MetricBucket],
                               moment: datetime,
                               acted_in: datetime) -> bool:
    """Whether a minute from `moment` on was served by another process than the last
    minute before the one the change was made in, `acted_in` - `True` where none was
    read before it, since nothing says the process is the same."""
    before = [bucket.process_start_time_seconds
              for bucket in buckets[:_how_many_come_before(buckets, acted_in)]]

    return not before or any(bucket.process_start_time_seconds != before[-1]
                             for bucket in buckets[_how_many_come_before(buckets, moment):])


def has_too_little_calm_before(buckets: Sequence[MetricBucket],
                               onset: datetime,
                               moment: datetime) -> bool:
    """Whether the window has lost the calm an incident that began at `onset`
    is judged against: too few of its minutes come before the onset, and the
    incident's own, up to `moment`, are half of it or more.

    Both, because either alone leaves something to judge by. With calm before
    the onset the length of the incident costs nothing, and with a short
    incident the window's quietest half is still minutes from outside it.
    """
    calm_minutes = _how_many_come_before(buckets, onset)
    the_incidents = _how_many_come_before(buckets, moment) - calm_minutes

    return calm_minutes < FEWEST_CALM_MINUTES and the_incidents * 2 >= len(buckets)


def persists_above_its_calm(buckets: Sequence[MetricBucket],
                            thresholds: AnomalyThresholds,
                            onset: datetime | None) -> bool:
    """Whether a run of minutes long enough to be a state is above the calm a
    recovery is measured from.

    Asked beside `has_a_departure_in_it`, whose rule takes its calm from the
    whole window and so finds nothing in one the incident fills.
    """
    buckets = _the_minutes_that_say(buckets, thresholds, onset)

    return _where_the_incident_persisted_from(buckets, thresholds, onset) is not None


def rises_above_its_calm(buckets: Sequence[MetricBucket],
                         thresholds: AnomalyThresholds,
                         onset: datetime | None) -> bool:
    """Whether any minute at all is above the calm a recovery is measured from.

    Where none is, `has_recovered_since` has no level to judge against and
    answers `True` of every minute, whatever `has_a_departure_in_it` found by
    the onset's own rule.
    """
    return any(_minutes_above_the_calm(buckets, thresholds, onset))


def has_a_reading_since(buckets: Sequence[MetricBucket], moment: datetime) -> bool:
    """Whether the minute `moment` falls in, or any after it, was read at all.

    The other half of the question above, and the half it cannot answer. A `False`
    from `has_recovered_since` covers two states that mean opposite things: the
    service was watched and has not come back, or nobody watched it. Collapsed,
    a service nobody can see reads as a service still failing - and a caller
    acting on that refutes an explanation nothing measured, undoes the change that
    fixed it, and strikes the cause off the list.

    So this is asked first wherever the difference matters, and what it reports is
    about the window rather than about the service: not whether the minutes are
    well, but whether they exist. Inclusive of the minute `moment` falls in,
    matching the recovery question asked of the same window, because a reading
    taken at the minute asked about is a reading of it.

    No thresholds, and the absence is the point: nothing here judges a level, so
    there is nothing for a bar to be drawn against. A window either covers those
    minutes or it does not, and that is true whatever anybody's idea of quiet is.
    """
    return _first_index_at_or_after(buckets, moment) is not None


def _the_minutes_that_say(buckets: Sequence[MetricBucket],
                          thresholds: AnomalyThresholds,
                          onset: datetime | None) -> Sequence[MetricBucket]:
    """`the_minutes_that_say`, of an incident that began at `onset`: up is above the calm
    a recovery is measured from."""
    before_the_onset = _the_minutes_before(buckets, onset)

    return the_minutes_that_say(
        buckets,
        lambda series: _against_its_calm(series, thresholds, before_the_onset).departed
    )


def _first_index_at_or_after(buckets: Sequence[MetricBucket],
                             moment: datetime) -> int | None:
    """Where in the window the minute `moment` falls in is, or the first read
    after it, or `None` if the window ends first.

    Shared by the two questions above so that they cannot come to disagree about
    which minutes count as *since* - the whole value of asking them together is
    that one narrows the other's answer, which it cannot do if each does its own
    arithmetic. And the other side of `_how_many_come_before`, so no minute is
    both before a moment and since it, or neither.
    """
    before = _how_many_come_before(buckets, moment)

    return before if before < len(buckets) else None


def minutes_a_recovery_must_hold(buckets: Sequence[MetricBucket],
                                 thresholds: AnomalyThresholds,
                                 onset: datetime | None) -> int:
    """How many clear minutes in a row this window's recovery has to show, so a
    caller can decide how long to watch for them.

    The same number `has_recovered_since` judges by, asked for rather than
    inferred - because the deadline a verdict is bounded by has to be long enough
    to see the recovery the rule would accept, and a caller that guessed it would
    be refusing actions this module would have confirmed. A configured figure is
    wrong in both directions at once: longer than a step incident needs, and far
    shorter than the six clear minutes a service failing one minute in five has
    to hold still for before anyone may say it recovered. The second direction is
    the one that costs something, since a wait ending before the evidence could
    exist refutes the mitigation that worked and puts it back.

    Minutes, because a window is minutes. Turning that into a deadline is the
    caller's arithmetic and deliberately not done here: this module has no clock -
    the same reason §16 gives for the rollout channel saying when a state began
    rather than how long ago - and a duration computed here would differ between
    two reads of one unchanged window.

    Asked as the window ends: what is asked about a minute inside it is asked of
    the failing that was going on at that minute (`_minutes_to_hold_from`).

    One for any window with no rhythm in it whose incident could not read clear
    by luck, which is nearly all of them, so nothing about the ordinary case gets
    slower. A verdict is reached the moment the clear minutes have been seen; this
    only says when to stop waiting for them. See
    `clear_minutes_a_recovery_has_to_show` for the service's own rhythm and why it
    is a recurrence rather than a maximum, and `_minutes_that_rule_out_luck` for
    the other half. `minutes_to_wait_for_a_recovery` is this number as a wait.
    Where the incident's own minutes read clear, a recovery has more to show than
    these (`_the_small_rise`).
    """
    buckets = _the_minutes_that_say(buckets, thresholds, onset)

    return _minutes_to_hold_from(len(buckets), buckets, thresholds, onset)


def _minutes_to_hold_from(the_action: int,
                          buckets: Sequence[MetricBucket],
                          thresholds: AnomalyThresholds,
                          onset: datetime | None) -> int:
    """`minutes_a_recovery_must_hold`, of a recovery that would begin at
    `the_action` rather than as the window ends."""
    return max(_minutes_its_rhythm_asks_for(buckets, thresholds, onset),
               _minutes_that_rule_out_luck(buckets, thresholds, onset, the_action))


def minutes_to_wait_for_a_recovery(buckets: Sequence[MetricBucket],
                                   thresholds: AnomalyThresholds,
                                   onset: datetime | None) -> int:
    """How many minutes it is worth watching for a recovery: what one must hold
    for, and no more than ten of them where it is luck that is being ruled out.

    A thin service's incident can ask for more clear minutes than anybody should
    wait, and past ten the answer is a person's (`has_been_clear_since`). What the
    service's own rhythm asks for is waited out however long it is: a shorter wait
    could only refute the action that worked.

    The whole ten where the incident is a small rise (`_the_small_rise`): one in ten of
    a well service's minutes is as high as one of its own, so it takes more of them to
    tell the two apart.
    """
    buckets = _the_minutes_that_say(buckets, thresholds, onset)
    at_most = max(_THE_LONGEST_WAIT_TO_RULE_OUT_LUCK,
                  _minutes_its_rhythm_asks_for(buckets, thresholds, onset))

    if _the_small_rise(buckets, thresholds, onset, the_action=len(buckets)) is not None:
        return at_most

    return min(minutes_a_recovery_must_hold(buckets, thresholds, onset), at_most)


def has_been_clear_since(buckets: Sequence[MetricBucket],
                         moment: datetime,
                         thresholds: AnomalyThresholds,
                         onset: datetime | None) -> bool:
    """Whether every minute read from `moment` on is clear of the incident, for
    however few of them there are - `False` where none was read.

    What a wait that ends without a recovery asks last. A service at the
    incident's level in none of those minutes is not still at it, and has not held
    long enough to be known to have left it either.

    A small rise's own minutes are clear of it (`_the_small_rise`), so there it is
    `False` too where the service is back in so few of them that the rise goes on.
    """
    buckets = _the_minutes_that_say(buckets, thresholds, onset)
    from_index = _first_index_at_or_after(buckets, moment)

    if from_index is None:
        return False

    still_the_incident = _minutes_still_at_the_incidents_level(
        buckets, thresholds, onset, the_action=from_index
    )

    a_small_rise = _the_small_rise(buckets, thresholds, onset, from_index)

    return (
        not any(_the_unwell_minutes(buckets, still_the_incident, thresholds, onset)[from_index:])
        and (a_small_rise is None or not a_small_rise.goes_on_since(from_index))
    )


def _minutes_its_rhythm_asks_for(buckets: Sequence[MetricBucket],
                                 thresholds: AnomalyThresholds,
                                 onset: datetime | None) -> int:
    return clear_minutes_a_recovery_has_to_show(
        _minutes_above_the_calm(buckets, thresholds, onset), thresholds,
        began=_the_minutes_before(buckets, onset)
    )


def _minutes_that_rule_out_luck(buckets: Sequence[MetricBucket],
                                thresholds: AnomalyThresholds,
                                onset: datetime | None,
                                the_action: int) -> int:
    """How many clear minutes in a row this incident, still going at
    `the_action`, would show fewer than one time in a hundred.

    On a service that answers ten requests a minute, an incident failing one in
    ten leaves every third minute without a failure, and the first such minute
    after an action that did nothing was taken for the recovery. So the share of
    requests that failed and how many a minute answered are read off the failing
    that was going on at `the_action` (`_where_it_was_failing`), and say how likely
    one of its minutes is to read clear.

    The error rate's alone, since it is the one series that is a count of
    something, and one where it was not failing then: this incident is in another
    series.
    """
    rate = _against_its_calm(the_error_rate_in(buckets), thresholds,
                             _the_minutes_before(buckets, onset)) if buckets else None
    if rate is None or rate.series.requests is None:
        return 1

    failing_minutes = _where_it_was_failing(
        rate.departed, thresholds, _the_minutes_before(buckets, onset) or 0, the_action
    )
    if failing_minutes is None:
        return 1

    requests = rate.series.requests[failing_minutes]
    shares = [value or 0.0 for value in rate.series.values[failing_minutes]]
    failing = sum(share * asked for share, asked in zip(shares, requests, strict=True)
                  ) / max(1, sum(requests))
    a_minute = max(1, round(median(requests)))
    clear_at = _subsided_threshold(rate, thresholds, the_action)
    by_luck = chance_of_at_most(int(clear_at * a_minute + A_ROUNDING), a_minute, failing)

    if by_luck <= _AS_GOOD_AS_NEVER:
        return 1

    return (min(ceil(log(_AS_GOOD_AS_NEVER) / log(by_luck)), len(buckets) + 1)
            if by_luck < 1 else len(buckets) + 1)


class _ASmallRise(NamedTuple):
    """An incident so little above the calm that its own minutes read clear of it."""

    # The series that rose.
    rose: frozenset[str]
    # Which of the window's minutes are back where the service usually is, in all of them.
    is_back: list[bool]
    # How often a minute of the incident's own is.
    by_luck: float
    # How often a minute from before it is.
    when_well: float

    def is_over_from(self, minute: int) -> bool:
        """Whether the service is back in `minute`, and in so many of the minutes from it
        on that the incident would show them less than one time in a hundred.

        In so many and not in every one: one in ten of a well service's own minutes is
        higher than the other nine.
        """
        from_here = self.is_back[minute:minute + FEWEST_CALM_MINUTES]

        return from_here[0] and any(
            chance_of_at_most(read - sum(from_here[:read]), read, 1 - self.by_luck)
            <= _AS_GOOD_AS_NEVER
            for read in range(1, len(from_here) + 1)
        )

    def is_over_since(self, minute: int) -> bool:
        """Whether it is over from `minute` or from any after it."""
        return any(self.is_over_from(later) for later in range(minute, len(self.is_back)))

    def goes_on_since(self, minute: int) -> bool:
        """Whether so few of the minutes from `minute` on are back that the service would
        show them less than one time in a hundred if it were over."""
        since = self.is_back[minute:]

        return chance_of_at_most(sum(since), len(since), self.when_well) <= _AS_GOOD_AS_NEVER


def _the_small_rise(buckets: Sequence[MetricBucket],
                    thresholds: AnomalyThresholds,
                    onset: datetime | None,
                    the_action: int) -> _ASmallRise | None:
    """The incident going on at `the_action` where its clear minutes say nothing, since
    it is about as high as the line they are clear under - `None` of any other.

    That line is never under the bar, which is how high chance takes the calm. A service
    that answers sixty requests a minute and is 1.8 times as slow as usual stands at it:
    half of its minutes read clear, and the first of them after an action that did
    nothing was taken for the recovery. Such an incident is over where the service is
    back where it usually is (`_still_up`), in everything that rose, in more minutes than
    the incident shows by luck.

    Read off the last twenty minutes before `the_action`, from the first of them that
    departed and without the one after the last that did: an incident begins and ends
    part way through a minute, and neither says how high it is. Where that shows none,
    from the first run of them that lasted: a minute of the calm's own departs now and
    then, and most of the clear ones after it are the calm's. That run alone would not
    do, since an incident this small departs one minute at a time for a while before a
    run of it lasts.
    """
    departed = _minutes_above_the_calm(buckets, thresholds, onset)
    the_last = range(max(0, the_action - FEWEST_CALM_MINUTES), the_action)
    failing = [minute for minute in the_last if departed[minute]]
    lasting = [minute for minute in persisted_runs(departed[:the_action], thresholds)
               if minute in the_last]

    for first in (*failing[:1], *lasting[:1]):
        its_minutes = [minute for minute in range(first, the_action) if minute != failing[-1] + 1]
        a_small_rise = _a_small_rise_over(its_minutes, departed, buckets, thresholds, onset,
                                          the_action)
        if a_small_rise is not None:
            return a_small_rise

    return None


def _a_small_rise_over(its_minutes: Sequence[int],
                       departed: Sequence[bool],
                       buckets: Sequence[MetricBucket],
                       thresholds: AnomalyThresholds,
                       onset: datetime | None,
                       the_action: int) -> _ASmallRise | None:
    """The small rise an incident is, taken to be `its_minutes`: where most of the clear
    ones among them are still up in one series it is in - `None` where they are in none.

    A flap's are not. The service was back in them, and how long it stays back is its
    rhythm's to say.
    """
    began = _the_minutes_before(buckets, onset)
    if began is None:
        return None

    before = min(began, its_minutes[0])
    clear = [minute for minute in its_minutes if not departed[minute]]
    each = {
        signal: _still_up(judged, thresholds, before, the_action)
        for signal, judged in _the_series_it_is_in(buckets, thresholds, onset, its_minutes).items()
    }
    rose = {signal: still_up for signal, still_up in each.items()
            if sum(still_up[minute] for minute in clear) * 2 > len(clear)}
    if not rose:
        return None

    is_back = [not any(minute) for minute in zip(*rose.values(), strict=True)]

    return _ASmallRise(
        frozenset(rose), is_back,
        by_luck=(1 + sum(is_back[minute] for minute in its_minutes)) / (1 + len(its_minutes)),
        when_well=sum(is_back[:before]) / (1 + before)
    )


def _the_series_it_is_in(buckets: Sequence[MetricBucket],
                         thresholds: AnomalyThresholds,
                         onset: datetime | None,
                         its_minutes: Sequence[int]) -> dict[str, _AgainstItsCalm]:
    """The series that departed in one of `its_minutes`, and all three places the
    slowness is read at where one of them did: a service whose tail is over its bar is
    slow in the middle as well, and says so more plainly there."""
    each = dict(zip(signals_judged_in(buckets), _each_series(buckets, thresholds, onset),
                    strict=True))
    departed = {signal for signal, judged in each.items()
                if any(judged.departed[minute] for minute in its_minutes)}

    return {signal: judged for signal, judged in each.items()
            if signal in departed or (signal in _THE_SLOWNESS and departed & {*_THE_SLOWNESS})}


def _still_up(judged: _AgainstItsCalm,
              thresholds: AnomalyThresholds,
              before: int,
              the_action: int) -> list[bool]:
    """Whether each minute of one series is above where the service usually is: higher
    than nine in ten of its minutes before `before`, and than where most of the rise from
    the middle of them has gone.

    The rise to the incident's own level (`_the_incidents_own_level`), or to the bar in
    a series that never reached it. Both, because either alone is too strict: a well
    service that moves a lot is above the second in many of its minutes, and one that
    hardly moves at all is above the first a hair from where it usually is.
    """
    calm = sorted(judged.series.before(before).readings)
    if len(calm) < FEWEST_CALM_MINUTES:
        return [False] * len(judged.departed)

    level = (_the_incidents_own_level(judged.series.values, judged.departed, the_action)
             if any(judged.departed) else judged.bar)
    usual = median(calm)

    return minutes_above(judged.series.values, max(
        calm[ceil(len(calm) * _NEARLY_ALL) - 1],
        level - thresholds.recovery_fraction_of_the_rise * (level - usual)
    ))


def _where_it_was_failing(departed: Sequence[bool],
                          thresholds: AnomalyThresholds,
                          since: int,
                          the_action: int) -> slice | None:
    """The failing that was going on at `the_action`: from its first lasting run
    to its last departed minute, or `None` where there was none.

    Departed minutes are one stretch until twenty clear ones running part them,
    which is what an incident's end is everywhere here. A stretch over by
    `the_action` is another incident's, or was how this one opened, and says
    nothing of what the minutes from there on would show.
    """
    before = [minute for minute in range(since, the_action) if departed[minute]]

    if not before or the_action - before[-1] > FEWEST_CALM_MINUTES:
        return None

    began = ended = before[-1]

    for minute in reversed(before):
        if began - minute > FEWEST_CALM_MINUTES:
            break
        began = minute

    for minute in range(the_action, len(departed)):
        if minute - ended > FEWEST_CALM_MINUTES:
            break
        if departed[minute]:
            ended = minute

    lasting = next(persisted_runs(departed[began:ended + 1], thresholds), None)

    return slice(began + lasting, ended + 1) if lasting is not None else None


def find_recovery(buckets: Sequence[MetricBucket],
                  thresholds: AnomalyThresholds,
                  since: datetime | None) -> datetime | None:
    """The `bucket_id` of the minute the incident ended, or `None` when the
    window ends with the service still in it (spec §16).

    The other end of `find_onset`, and the moment every measurement of an
    incident has to be bounded by. A window bounded instead by when the walk
    closed the incident is bounded by a fact about Argus: the walk stays open
    through the verification wait, the code-fix attempt and the write-up, so
    the minutes after the mitigation landed are healthy ones, and an average
    taken across them describes a service that was mostly fine. That is how a
    rise in errors came to be reported as *negative*.

    Recovery is read off the metrics rather than off Argus's own timeline - not
    from the moment an action was applied, and not from the moment a verdict was
    reached. Those say when Argus acted and when it concluded, and a service does
    not recover because somebody acted on it; taking them for this would put the
    same defect back at the other boundary. A verdict that carries a recovery
    minute is no exception, because that minute was itself read off the metrics -
    what it is not is the instant the verdict was reached.

    The rule Mitigation's verdict is judged by, stated once here and called from
    both: a minute counts as the incident while it is still up at the incident's
    own level - `_minutes_still_at_the_incidents_level`, the hysteresis bar that
    sits above the departure bar - and the incident is over at the first minute
    that falls below it and stays below it for longer than this incident has ever
    paused. A single minute dipping and climbing back is not the end of an
    incident, for the reason a single minute departing is not the start of one.

    Sharing the rule is worth doing, and it is not what stops the two callers
    disagreeing. Every input the rule has is a function of the minutes handed to
    it, so one rule over a window being polled and over a window bounded by an
    incident's close is two answers. What makes them agree is that the question
    is asked once: Mitigation calls this on the window it holds, records the
    minute, and the write-up reads what was recorded rather than asking again.

    `None` where no minute was ever at the incident's level, because a window
    with no incident in it has no recovery to report and dating one at its
    opening would end an incident before it began. `None` too where the window
    runs out with the service still broken - which is an answer, not a missing
    one: every figure measured over such a window is a lower bound, and the
    caller has to say so rather than quietly bounding it at the last minute
    read.

    Each candidate is judged against the level the incident held *before* that
    minute, which is why the vector is recomputed per candidate rather than read
    once. Mitigation bounds the same history at the first minute its change was
    in force for; here there is no action, and the boundary is the minute being
    judged - one rule evaluated on what each caller holds, rather than the whole
    window at one end and a bounded stretch at the other. A level read off the
    whole window instead lets the minutes *after* a recovery decide how far the
    service had to fall to have recovered, and a service that sheds most of a
    rise and holds there then reads as never having recovered at all. See
    `_the_incidents_own_level`.

    How long a recovery has to hold for is *not* bounded the same way, and the
    asymmetry is deliberate. `clear_minutes_a_recovery_has_to_show` reads the
    incident's pauses to the end of the window, because a rhythm that began
    shortly before the action has repeated only after it and gaps bounded here
    would not see it. What makes that safe is recurrence rather than a boundary:
    the clear stretch a recovery is itself accruing happens once, so it cannot
    inflate the number it is being judged against.

    `since` is the incident's onset, `None` from a caller that holds none. The
    calm is read from before it, as every question here reads its own, and no
    end is dated before it. Where the incident began was decided once, by the
    investigation, and a window re-read for its start finds whichever persisted
    run it opens on - on a service that flaps, an earlier episode, whose end then
    dates a recovery from an incident that had not yet begun. The levels are
    read off the window, that episode included: how far this service falls and
    how long it pauses are about the service, not about where the scan starts.

    The minute dated is itself the start of a clear stretch long enough to be a
    recovery. `_stays_clear_of_the_incident` asks whether any such stretch follows
    and forgives a lone departed minute on the way, which is right for a verdict
    on an action and wrong for a date: on a service broken two minutes in three
    whose last bad minute came alone, the pause before that minute was dated the
    end, a minute before a minute still at the incident's level. Only here, where
    a minute is being named; `has_recovered_since` keeps asking for any stretch,
    for the reason its docstring gives. Of a small rise it is the first of the
    minutes the service is back for as well (`_the_small_rise`).

    Of an incident the paging rule sees in the CPU, never a minute the CPU went unread
    in: the service may have come back in it, and nothing read says so
    (`_the_minutes_that_say`).
    """
    buckets = _the_minutes_that_say(buckets, thresholds, onset=since)
    began = _where_the_incident_persisted_from(buckets, thresholds, since)

    if began is None:
        return None

    if since is not None:
        began = max(
            began,
            next((index for index, bucket in enumerate(buckets)
                  if bucket.bucket_id >= since), len(buckets))
        )

    for index in range(began + 1, len(buckets)):
        still_the_incident = _minutes_still_at_the_incidents_level(
            buckets, thresholds, since, the_action=index
        )

        if still_the_incident[index]:
            continue

        clear = [
            not unwell
            for unwell in _the_unwell_minutes(buckets, still_the_incident,
                                              thresholds, since)
        ]
        must_hold = _minutes_to_hold_from(index, buckets, thresholds, since)

        if run_length_from(clear, index) < must_hold:
            continue

        a_small_rise = _the_small_rise(buckets, thresholds, since, index)

        if a_small_rise is not None and not a_small_rise.is_over_from(index):
            continue

        if _stays_clear_of_the_incident(
            buckets, still_the_incident, index, thresholds, since
        ):
            return buckets[index].bucket_id

    return None


def find_back_to_normal(buckets: Sequence[MetricBucket],
                        thresholds: AnomalyThresholds,
                        since: datetime,
                        onset: datetime | None) -> datetime | None:
    """The `bucket_id` of the first minute, from `since` on, at which every
    series the incident moved is back inside the range it keeps when nothing is
    wrong - and stays there for as long as a recovery has to hold - or `None`
    where the window ends before one is.

    A different question from `find_recovery`'s, and asked beside it rather than
    instead of it. That one asks when the service fell off the incident's own
    level, which is what a verdict on an action needs: an action that brought a
    service most of the way down has done what it was taken to do. This asks when
    the harm was over, which is what an impact's end is. A fix landing half way
    through a minute leaves that minute off the incident's level and still
    outside the service's range - recovered, and not yet normal - and an impact
    ended there leaves out a minute the service was still broken in.

    `since` is where to start looking, and the caller's recovered minute is the
    answer worth starting from: nothing before the service left the incident can
    be it back to normal. `onset` is where the incident began, `None` from a
    caller that holds none, and is not `since`: the range the service keeps is
    read from the calm before the one, and looked for from the other.

    The incident's series only, judged against the departure bar, so "back
    inside its range" and "departed" are one line read from either side. A
    series the incident never moved has nothing to come back from, and a noisy
    minute in one is that series being itself. Moved means persisted before
    `since`, for the reason a lone departed minute is not an onset. Where nothing
    persisted there is nothing to come back from, and `since` itself is back.

    Held for the clear minutes `clear_minutes_a_recovery_has_to_show` measures,
    because a service flapping across its range is not back at the first minute
    it happens to be inside it.

    And never while the paging rule's own condition holds. The rule defines
    acceptable, and a minute on the firing side of its line is one it would go
    on paging in - however far inside its usual range the bar allows the series
    to be. Both, rather than the line alone: a rule drawn well clear of where a
    service runs would otherwise read a minute still far off as back.
    """
    buckets = _the_minutes_that_say(buckets, thresholds, onset)
    start = next((index for index, bucket in enumerate(buckets)
                  if bucket.bucket_id >= since), None)
    if start is None:
        return None

    moved = [
        departed for departed in (
            judged.departed for judged in _each_series(buckets, thresholds, onset)
        )
        if any(run < start for run in persisted_runs(departed, thresholds))
    ]
    inside = [
        not any(series[index] for series in moved)
        and not (bucket.rule_reading is not None and bucket.rule_reading.is_past_its_line())
        for index, bucket in enumerate(buckets)
    ]
    hold = _minutes_to_hold_from(start, buckets, thresholds, onset)

    return next((buckets[index].bucket_id for index in range(start, len(buckets))
                 if run_length_from(inside, index) >= hold), None)


def _how_many_come_before(buckets: Sequence[MetricBucket], moment: datetime) -> int:
    """How many of the window's minutes were over before the minute `moment`
    falls in - its minute rather than itself, since an onset an alert stated carries
    its seconds and the minute holding it is the incident's."""
    its_minute = the_minute(moment)

    return sum(bucket.bucket_id < its_minute for bucket in buckets)


def _against_its_calm(series: JudgedSeries,
                      thresholds: AnomalyThresholds,
                      before_the_onset: int | None) -> _AgainstItsCalm:
    """One series beside the value it has to exceed to count as the incident:
    drawn from the quietest half of its readings before the incident began.

    Of those rather than of the whole window's, because once an incident has
    held for about half the window the quietest half is minutes of the incident.
    The bar then sits above the incident, nothing in the window departs from
    it, and an action that did nothing is told the service came back
    (spec §16).

    The series is cut at the onset first and its missing readings dropped
    after: in the other order the cut lands as many minutes into the incident
    as the calm had gaps. The whole window's quietest half where fewer than
    `FEWEST_CALM_MINUTES` readings come before, or where `before_the_onset` -
    how many of the window's minutes do - is `None`.
    """
    before = series.before(before_the_onset) if before_the_onset is not None else None
    calm = (before if before is not None and len(before.readings) >= FEWEST_CALM_MINUTES
            else series)

    return _AgainstItsCalm(
        series,
        bar=departure_threshold(calm, thresholds, THE_QUIETEST_MINUTES),
        is_nought_when_calm=is_nought_when_quiet(calm.readings)
    )


def _each_series(buckets: Sequence[MetricBucket],
                 thresholds: AnomalyThresholds,
                 onset: datetime | None) -> list[_AgainstItsCalm]:
    """Each judged series beside the bar its minutes depart above, in an
    incident that began at `onset`."""
    before_the_onset = _the_minutes_before(buckets, onset)

    return [_against_its_calm(series, thresholds, before_the_onset)
            for series in the_judged_series(buckets)]


def _the_minutes_before(buckets: Sequence[MetricBucket], onset: datetime | None) -> int | None:
    """How many of the window's minutes come before `onset`, or `None` from a
    caller that holds none."""
    return _how_many_come_before(buckets, onset) if onset is not None else None


def _minutes_above_the_calm(buckets: Sequence[MetricBucket],
                            thresholds: AnomalyThresholds,
                            onset: datetime | None) -> list[bool]:
    """Whether each minute, in window order, is above any judged series' bar."""
    if not buckets:
        return []

    each_series = [judged.departed for judged in _each_series(buckets, thresholds, onset)]

    return [any(minute) for minute in zip(*each_series, strict=True)]


def _where_the_incident_persisted_from(buckets: Sequence[MetricBucket],
                                       thresholds: AnomalyThresholds,
                                       onset: datetime | None) -> int | None:
    """Where in the window the first departure run long enough to be a state
    begins, or `None` where the window holds no such run.

    Asked of the departure bar rather than of the incident's level, because
    `find_recovery` derives that level per candidate and where the incident began
    cannot be read off a vector that is about to be recomputed against it.

    The calm's bar alone, where `find_onset` asks the quiet half and the
    window's opening and takes the earlier answer. So this does not see the one
    departure the opening exists to catch - a climb filling the whole window,
    which has no quiet stretch to be measured against - and it does not need to:
    a window that is still climbing when it ends has no clear stretch after its
    departure, so the candidate scan has nothing to report whichever stretch
    found the start.

    The run rather than the first departed minute. `still_the_incident` used to
    carry the persistence test for free, because a series with no persisted run
    is excluded into `inf` and contributes no minute at all, so "did anything
    reach the incident's level" answered "did anything persist" as a side effect.
    Reading the bare bar instead leaves that behind, and a lone departed minute
    then begins an incident, takes a level from its own single sample, and hands
    the calm after it a recovery. Measured on two shapes - a series departing
    every other minute, and one minute departing alone - both of which reported
    a recovery where nothing had persisted.
    """
    return next(persisted_runs(_minutes_above_the_calm(buckets, thresholds, onset),
                               thresholds), None)


def _stays_clear_of_the_incident(buckets: Sequence[MetricBucket],
                                 still_the_incident: Sequence[bool],
                                 from_index: int,
                                 thresholds: AnomalyThresholds,
                                 onset: datetime | None) -> bool:
    """Whether the window's minutes from `from_index` on are the incident being
    over rather than pausing.

    The one sentence both questions about recovery are asked through -
    Mitigation's "has it recovered since I acted" and "which minute did it come
    back at". Stated once and called twice because two spellings of one judgement
    drift apart, which is reason enough; it is not what keeps the answers
    consistent. Every input here is a function of the minutes handed in, so the
    same sentence over two spans is two answers - and what settles that is the
    minute being measured once and recorded, not this being one function.

    The whole window comes in and the stretch is cut from it here, because the two
    halves of this read different things. What a run of clear minutes has to prove
    is a fact about *this incident* - how long it has been known to pause - and
    only the minutes before the action can say. What the stretch has to show is
    then read off the minutes since it.

    How long is not a number this module owns, and that is the correction. It
    asked for `anomaly_persistence_minutes` clear minutes, on the reasoning that
    an incident takes that many departed minutes to begin so leaving one is
    staying out for as long. The symmetry is decorative: the onset's number is
    there to stop a single noisy minute in a calm window anchoring an
    investigation, and recovery has the hysteresis bar for that job already. What
    the number was actually standing in for is whether the signal oscillates - and
    applied flat it is wrong in both directions. A service that dropped from a
    third of its requests failing to half a percent and stayed there is recovered
    on the first minute, and waiting a second spends a minute of the verification
    window on a question already answered. A service clear four minutes in every
    six is recovered on none of them, and two minutes confirms a mitigation in the
    middle of a lull.

    So the number is measured instead - `clear_minutes_a_recovery_has_to_show`.

    Which minutes count as unwell is the other half, and it turns on whether
    anything in this window persisted. Where something did, the incident has a
    level and the hysteresis bar is what a minute is judged against, exactly as
    before - that is the ordinary case, and it is the one `_subsided_threshold`
    paid six hours to get right, because a service that has shed most of a rise
    and held is still above the *departure* bar and must not be read as unwell.
    Where nothing persisted, there is no level to judge against: every series was
    excluded to `inf`, so the vector is uniformly clear and the longest clear run
    is the whole stretch, and no requirement raised against it can fail. That is
    the window a flapping service produces, and the only vector that can see it is
    the one that says which minutes departed at all.

    So the question is asked of the departures there and of the level everywhere
    else. Not a second rule: it is the same sentence read off whichever vector
    this window has evidence in, and the branch exists because "nothing is at the
    incident's level" means two opposite things - a service genuinely back at its
    baseline, and a service nobody can get a level from because it never holds
    still. See `clear_minutes_a_recovery_has_to_show` for what the second kind is
    then asked for.

    The departed side keeps the allowance it has, and must. A lone departed minute
    is not a relapse, for the reason a lone departed minute is not an onset - and
    the argument is stronger here, because the window Mitigation reads only grows:
    its last minute is always the freshest sample and always the end of whatever
    run it is in, so one noisy minute would deny a verdict for as long as anybody
    waited.

    And clear is not enough where the incident's own minutes are clear of it too. There
    the service has to be back where it usually is besides, somewhere in the stretch and
    for as long as `_the_small_rise` says.
    """
    stretch = _the_unwell_minutes(buckets, still_the_incident, thresholds, onset)[from_index:]
    a_small_rise = _the_small_rise(buckets, thresholds, onset, from_index)

    return (
        _stays_clear_for_long_enough_to_be_a_recovery(
            stretch, _minutes_to_hold_from(from_index, buckets, thresholds, onset)
        )
        and not _departs_for_long_enough_to_be_the_incident(stretch, thresholds)
        and (a_small_rise is None or a_small_rise.is_over_since(from_index))
    )


def _the_unwell_minutes(buckets: Sequence[MetricBucket],
                        still_the_incident: Sequence[bool],
                        thresholds: AnomalyThresholds,
                        onset: datetime | None) -> list[bool]:
    """Which minutes count as unwell for a recovery: those at the incident's
    level, or those that departed at all where nothing in the window persisted -
    see `_stays_clear_of_the_incident`, which says why the two are one question.
    """
    if _where_the_incident_persisted_from(buckets, thresholds, onset) is None:
        return _minutes_above_the_calm(buckets, thresholds, onset)

    return list(still_the_incident)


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


def _stays_clear_for_long_enough_to_be_a_recovery(
    still_the_incident: Sequence[bool],
    clear_minutes_required: int
) -> bool:
    """Whether any run of clear minutes reaches `clear_minutes_required`.

    Takes the number rather than the thresholds, because it is not one of them -
    it is measured from the incident by `clear_minutes_a_recovery_has_to_show`,
    and a function that read it off `AnomalyThresholds` here would be the fixed
    number this stopped being.

    Any run in the stretch rather than the run it ends on. The stretch is
    everything measured since an action, and a service that came back and then
    caught one noisy sample has recovered - what denies recovery is the *departed*
    side reaching persistence, which is the other half of the expression this sits
    in. Requiring the stretch to end clear would hand that decision to whichever
    minute happened to be freshest.

    A stretch with no clear minute at all fails this for the same reason a calm
    window has no onset: there is nothing here to have lasted.
    """
    return any(
        run_length_from([not elevated for elevated in still_the_incident], index)
        >= clear_minutes_required
        for index in range(len(still_the_incident))
    )


def _minutes_still_at_the_incidents_level(
    buckets: Sequence[MetricBucket],
    thresholds: AnomalyThresholds,
    onset: datetime | None,
    the_action: int
) -> list[bool]:
    """Whether each minute is still up at the incident's level, rather than
    merely above the quiet stretch.

    A fraction of the rise rather than a figure, for the reason the departure
    rule is in units of the baseline's own spread: a service that fails a third
    of its requests and one that doubles its latency have recovered by the same
    proportion and by wildly different amounts.

    Every signal an onset is found in, and for the same reason each was added
    there. A mitigation judged on the symptoms alone would confirm a restart
    the instant latency eased, with the heap already climbing again behind it -
    and would judge a leak recovered on the strength of the metric that reacts
    to it last. The tail is the sharpest case: an incident found in the tail
    alone left every other series where it was, so asking those whether they
    have returned to their baselines confirms a mitigation the instant it is
    taken.

    `the_action` is where the window stops being the incident's history. Only the
    level is read from that stretch; which minutes are judged is the caller's own
    question and every minute of the window is answered here.
    """
    if not buckets:
        return []

    each_series = [
        _still_at_its_level(judged, thresholds, the_action)
        for judged in _each_series(buckets, thresholds, onset)
    ]

    return [any(minute) for minute in zip(*each_series, strict=True)]


def _subsided_threshold(judged: _AgainstItsCalm,
                        thresholds: AnomalyThresholds,
                        the_action: int) -> float:
    """What a minute has to have fallen below to count as no longer the
    incident, or `inf` where this series never was the incident.

    Between the departure bar and the incident's own level
    (`_the_incidents_own_level`), and never below that bar - except over a calm of
    noughts, where it is a fifth of the level whatever the bar. That bar is how
    high chance takes the calm, not where the calm is: measured down to it, an
    incident just over it was over at every minute it dipped.

    A series that never departed for long enough to be a state has no level to
    fall back from, and `inf` leaves it out of the judgement: no minute exceeds
    it. The departure bar is not used in its place: on a rate that moves in
    coarse steps it sits just above the baseline, and calm minutes would read as
    the incident. Whether it departed is asked of a run of minutes and never of
    the worst one, which a single noisy sample moves arbitrarily far
    (spec §16).
    """
    above = judged.departed

    if not _departs_for_long_enough_to_be_the_incident(above, thresholds):
        return inf

    subsided = thresholds.recovery_fraction_of_the_rise
    level = _the_incidents_own_level(judged.series.values, above, the_action)

    if judged.is_nought_when_calm:
        return level * (1 - subsided)

    return max(judged.bar, level - subsided * (level - judged.bar))


def _the_incidents_own_level(values: Sequence[float | None],
                             above: Sequence[bool],
                             the_action: int) -> float:
    """How high this series sat while it was the incident, taken from the
    minutes that departed and before the action divided them.

    The history rather than the whole window, and the reason is not that a
    recovered minute would drag the level down - it would not, because a minute
    back at its baseline is below the departure bar and never enters this set at
    all. It is the *partly* recovered minute that does, and what it costs is not
    a wrong answer in one direction but an answer that depends on when the poll
    happened to land.

    Measured on a service that fell from a plateau at 1000ms to 350ms and held
    there, with the bar at 260. Over the whole window the verdict reads recovered
    one, two and three minutes after the action, not recovered at five and eight,
    and recovered again at thirteen and twenty-one. Nothing about the service
    changes across that. What changes is the window Mitigation is holding: first
    the 350ms minutes join the departed set and pull the level down to their own,
    which drops the ceiling below them and reads them as a relapse; later they
    outnumber the incident in the window's quiet half, which lifts the departure
    bar above the plateau until nothing has departed at all. Read from the
    history, every one of those polls answers recovered, which is the right
    answer and - more to the point - the same answer.

    Where the history holds no departed minute the level falls back to every
    departed minute in the window, and that stretch is reached rather than
    hypothetical: the action can land at or before the incident's first departed
    minute - a series that was well until it was acted on, or a window asked
    about its own opening - and a flapping capacity asked from every minute in
    turn does exactly that. The fallback is the answer rather than a degenerate
    one, because something in this window did depart and the judgement should be
    against it. What it must not do is exclude the series: `inf` here would judge
    a signal that is departed *now* against no level at all, which is the false
    `CONFIRMED` this whole function exists to stop.
    """
    departed_minutes = [
        (minute, value)
        for minute, (value, departed) in enumerate(zip(values, above, strict=True))
        if departed and value is not None
    ]
    its_history = [
        value for minute, value in departed_minutes if minute < the_action
    ]

    return median(its_history or [value for _, value in departed_minutes])


def _departs_for_long_enough_to_be_the_incident(departures: Sequence[bool],
                                                thresholds: AnomalyThresholds) -> bool:
    """Whether any run of departed minutes is long enough to be a state rather
    than noise.

    A run that reaches `anomaly_persistence_minutes`, and only that. `find_onset`
    additionally counts a run still going when the window ends - an incident that
    began a minute ago has not failed to persist, it has yet to be given the
    chance - and that allowance is exactly wrong at this end.

    The window Mitigation reads is the window it has just polled, so its final
    minute is always the freshest sample and always the end of whatever run it
    is in. Crediting that run with persistence it has not shown lets one noisy
    minute deny a verdict every minute before it supports, and waiting does not
    clear it: the window only grows, and each new last minute is a fresh chance
    to land noisy. A real relapse is unaffected - it is still departed at the
    next poll, where it is a run of two and evidence rather than a sample.

    What the two ends share is the bar a minute has to clear. What a run of them
    has to prove is asked differently, because starting an incident and ending
    one are different questions.
    """
    return next(persisted_runs(departures, thresholds), None) is not None
