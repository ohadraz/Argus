"""When an incident began, and whether a window holds one at all (spec §16).

Internal to `anomaly`, which re-exports what a caller outside the package
uses.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from itertools import groupby
from typing import Final, NamedTuple

from core import the_minute
from evidence_contract import MetricBucket

from anomaly.departing import (
    FEWEST_CALM_MINUTES,
    THE_QUIETEST_MINUTES,
    THE_WINDOWS_OPENING,
    AnomalyThresholds,
    CalmStretch,
    JudgedSeries,
    departure_threshold,
    minutes_above,
    minutes_departed,
    minutes_past_the_rules_line,
    opening_length,
    persisted_runs,
    run_length_from,
    the_judged_series,
    the_rules_series_in,
)
from anomaly.levels import where_one_left_its_level, with_short_pauses_joined
from anomaly.pauses import clear_minutes_a_recovery_has_to_show
from anomaly.unread import minutes_unread, the_minutes_read, the_minutes_that_say

# The span every measured onset is dated to: the metrics' minute.
_A_MINUTE: Final = timedelta(minutes=1)

# How seldom a series is past its rule's line before an incident for the line to be none
# the service ordinarily passes: one minute in fifty.
_SELDOM: Final = 1 / 50

# How many minutes side by side past its rule's line are an earlier incident, and no
# measure of how often the service ordinarily passes it.
_AN_INCIDENT_OF_ITS_OWN: Final = 10

# How far past the opening an onset has to land before it is believed as a
# start rather than reported as a lower bound. An onset nearer than this was
# measured against minutes that are themselves part of the climb: the baseline
# rose with the fault, and the first minute that cleared it says where the
# window happens to open, not where anything began. Twice, because a ramp
# measured against an opening of `n` minutes clears its own threshold at about
# `1.7n` - so anything inside `2n` is the shape of a window that opened
# mid-climb, and anything beyond it is a start the window can actually show.
_OPENINGS_BEFORE_A_START_IS_VISIBLE = 2


def find_onset(buckets: Sequence[MetricBucket],
               thresholds: AnomalyThresholds) -> datetime | None:
    """The `bucket_id` of the minute the incident started, or `None` when no
    minute in the window departs from the rest (spec §16).

    The window's own calm stretch is the baseline, so a service that idles at
    0.5% errors and one that idles at 8% are both judged against themselves.
    Answers a `bucket_id` because that is the minute a `get_log_lines` window is
    anchored on - no separate onset scheme to keep in sync.

    A single departed minute is not an onset. An incident is a state the
    service stays in - it is still broken the minute after it broke - where a
    measurement that departs alone has, by the next minute, already recovered.
    Anchoring on one of those points the whole investigation at a minute
    nothing happened in, and every widening reaches further away from the
    incident rather than towards it. So the onset is the first minute of a run
    that lasts (`anomaly_persistence_minutes`), and a run still going when the
    window ends counts however short it is - an incident that began a minute
    ago has not failed to persist, it has yet to be given the chance.

    The *latest* such run rather than the first, for the same reason the onset
    is a run at all. The window is hours wide, and a service that departs
    briefly and comes back has had an incident that is over: dating the current
    one from it would put the onset before minutes the service was measurably
    healthy in, and every window derived from that onset - the logs read, the
    changes considered, the money counted - would cover mostly calm time. The
    state the service is in now began the last time it entered it - reached back
    across every pause the service keeps taking, because a pause that recurs is
    no recovery, and a service broken two minutes in three entered its state
    where the flapping began (`_back_across_the_pauses_it_keeps_taking`).

    The question is asked of both calm stretches and the earlier answer is
    taken. The two ask different things of the same numbers - one what is
    unusual for this service, the other when this window stopped looking like
    its own beginning - and a fault that ramps is invisible to the first: its
    lowest half by value *is* the early climb, so the baseline rises with the
    fault and the spread derived from it is the slope. Neither answer is
    discarded, because a window holding an older resolved episode needs the
    value-ordered one to keep from dating the current incident from it.

    Each answer is followed back to where a series left the level it had kept
    (`_the_onset_against`), since a bar drawn from the incident's own minutes finds
    its last dip and not its start.

    A minute a figure went unread in is no break in a run seen in that figure
    (`the_minutes_that_say`).
    """
    dated = _the_onset_dated(buckets, thresholds)

    return dated.buckets[dated.minute].bucket_id if dated is not None else None


def its_calm_was_read(buckets: Sequence[MetricBucket],
                      thresholds: AnomalyThresholds,
                      onset: datetime | None) -> bool:
    """Whether a series this window dates an incident in was read in twenty of the minutes
    before the incident, or more: enough to say what is usual for it.

    `onset` is where the incident began, and `None` takes the minute this window dates it
    from. `False` where the window dates none.

    Asked of its readings and not of the window's minutes. A figure can go unread through
    a calm every minute of which is there, and what is usual for it is then drawn from the
    incident as well.
    """
    dated = _the_onset_dated(buckets, thresholds)

    if dated is None:
        return False

    began = the_minute(onset) if onset is not None else dated.buckets[dated.minute].bucket_id

    return any(
        sum(value is not None and bucket.bucket_id < began
            for bucket, value in zip(dated.buckets, series.values, strict=True))
        >= FEWEST_CALM_MINUTES
        for series in dated.departed_in
    )


class _AnOnset(NamedTuple):
    """A minute an incident is dated from, by its place among `buckets`, and the series
    that had departed there."""

    minute: int
    buckets: Sequence[MetricBucket]
    departed_in: Sequence[JudgedSeries]


def _the_onset_dated(buckets: Sequence[MetricBucket],
                     thresholds: AnomalyThresholds) -> _AnOnset | None:
    """`find_onset`, with what it was found in."""
    def departed_in(series: JudgedSeries) -> list[bool]:
        return minutes_above(series.values, min(
            departure_threshold(series, thresholds, calm)
            for calm in (THE_QUIETEST_MINUTES, THE_WINDOWS_OPENING)
        ))

    buckets = the_minutes_that_say(buckets, departed_in, thresholds)
    found = [
        dated
        for dated in (_the_onset_against(buckets, thresholds, THE_QUIETEST_MINUTES),
                      _the_onset_against(buckets, thresholds, THE_WINDOWS_OPENING))
        if dated is not None
    ]

    return min(found, key=lambda dated: dated.minute) if found else None


def where_the_level_was_left(buckets: Sequence[MetricBucket],
                             thresholds: AnomalyThresholds) -> datetime | None:
    """The `bucket_id` of the minute a series left the level it had kept, still away from
    it in the window's last twenty minutes, or `None`.

    For the alarm that comes hours into its incident, and asked only where `find_onset`
    answers nothing. Once an incident has lasted about half the window, its own minutes
    are in the quietest half of it and nothing departs, though the calm before it is
    still there to be read.

    Of the paging rule's own series alone, where the window carries it: that series is
    what the alarm is about, and another that moved for good hours ago is not. A minute
    nobody read is no pause in it (`the_minutes_read`).
    """
    buckets = the_minutes_read(buckets)
    the_rules = the_rules_series_in(buckets)
    index = where_one_left_its_level(
        the_judged_series(buckets) if the_rules is None else [the_rules],
        thresholds,
        up_to=len(buckets) - FEWEST_CALM_MINUTES,
        unread=minutes_unread(buckets)
    )

    return buckets[index].bucket_id if index is not None else None


def where_the_rules_line_was_passed(buckets: Sequence[MetricBucket],
                                    thresholds: AnomalyThresholds) -> datetime | None:
    """The `bucket_id` where the latest lasting run of minutes the paging rule's
    condition holds in began, or `None` where most of the minutes its series was
    read in are not past its line.

    For the incident that fills its window, and asked only where `find_onset`
    answers nothing. Both calm stretches are then made of the incident's own
    minutes, so nothing departs from them, and the alarm would be called false
    over a window broken from end to end. The rule's line is the one measure of
    the service that is not drawn from the window.

    Most of those minutes, because that is when the quietest half stops being
    calm, and because less is no evidence of an incident: a line set inside the
    range a service ordinarily keeps is passed at the minute the alarm fired and
    in many before it, and that alarm is the one a disproof is for.

    A pause of fewer minutes than a calm can be judged from is the incident going
    on. A service just past its line dips under it by chance, and dated from its
    last such dip, an incident hours old began minutes ago. A minute nobody read is no
    pause at all (`the_minutes_read`).
    """
    buckets = the_minutes_read(buckets)
    past = minutes_past_the_rules_line(buckets)

    if sum(past) * 2 <= _how_many_the_rule_read(buckets):
        return None

    index = _where_the_latest_lasting_run_began(with_short_pauses_joined(past), thresholds)

    return buckets[index].bucket_id if index is not None else None


def where_a_line_seldom_passed_was_passed(buckets: Sequence[MetricBucket],
                                          thresholds: AnomalyThresholds) -> datetime | None:
    """The `bucket_id` where the latest lasting run of minutes the paging rule's
    condition holds in began, or `None` where the minutes before it do not say that
    the service seldom passes that line.

    For the incident too small for its calm, and asked only where `find_onset` answers
    nothing. The bar over a calm stands well clear of it, and a rule's line may be drawn
    nearer: a confidence that falls from 0.92 to 0.70 stays inside three tenths of its
    usual level, with its rule paging under 0.80. The service had kept off that line, and
    went past it and stayed.

    Seldom is in one minute in fifty at most, of twenty or more read before the run. A
    line set inside the range a service ordinarily keeps is passed in more of them, and
    fewer than twenty are too few to say. A run past it of ten minutes or more is counted
    in neither: it is an earlier incident, and counted it would make the next one like it a
    false alarm.

    A pause is what it is to `where_the_rules_line_was_passed`, and so is a minute nobody
    read.
    """
    buckets = the_minutes_read(buckets)
    past = minutes_past_the_rules_line(buckets)
    index = _where_the_latest_lasting_run_began(with_short_pauses_joined(past), thresholds)

    if index is None:
        return None

    in_earlier_incidents = _how_many_in_runs_that_last(past[:index])
    read_before = _how_many_the_rule_read(buckets[:index]) - in_earlier_incidents
    passed_before = sum(past[:index]) - in_earlier_incidents

    if read_before < FEWEST_CALM_MINUTES or passed_before > read_before * _SELDOM:
        return None

    return buckets[index].bucket_id


def the_end_of_the_onset(onset: datetime) -> datetime:
    """The latest instant a change can have come and still have begun an
    incident whose onset is `onset`.

    The end of its minute where the onset is dated to one, as every measured
    onset is (`find_onset` answers a minute's bucket): a flag switched on a few
    seconds into a minute breaks that minute, so the change comes after the
    minute's start and began what the minute shows. The onset itself where it
    is dated to its second, as only an alert's stated onset can be: a change
    after that instant came after the incident began.
    """
    if onset.second or onset.microsecond:
        return onset

    return onset + _A_MINUTE


def _how_many_the_rule_read(buckets: Sequence[MetricBucket]) -> int:
    """How many of these minutes carry a reading of the paging rule's own series."""
    return sum(bucket.rule_reading is not None for bucket in buckets)


def _how_many_in_runs_that_last(past: Sequence[bool]) -> int:
    """How many of these minutes are in a run past the line long enough to have been an
    incident of its own."""
    runs = [len(list(run)) for is_past, run in groupby(past) if is_past]

    return sum(length for length in runs if length >= _AN_INCIDENT_OF_ITS_OWN)


def _the_onset_against(buckets: Sequence[MetricBucket],
                       thresholds: AnomalyThresholds,
                       calm: CalmStretch) -> _AnOnset | None:
    """Which minute one calm stretch dates the incident from and in which series, or
    `None` if it sees no departure that persisted.

    Where a series past its bar at that departure left the level it had kept, if one
    did. The stretch holds the incident's own minutes as well, so its bar can stand
    inside the incident, and the latest run past it begins at the last dip under it.
    Only what departed there is followed: another series that moved hours before is not
    this incident. Where nothing is followed the departure stands, and the opening's is
    then only as much of a start as it can claim.
    """
    departed = _where_the_latest_lasting_run_began(
        minutes_departed(buckets, thresholds, calm), thresholds
    )
    if departed is None:
        return None

    departed_there = [
        series for series in the_judged_series(buckets)
        if minutes_above(series.values, departure_threshold(series, thresholds, calm))[departed]
    ]
    minute = where_one_left_its_level(departed_there, thresholds, up_to=departed,
                                      unread=minutes_unread(buckets))
    if minute is None:
        minute = (_the_start_the_opening_can_claim(departed, len(buckets))
                  if calm is THE_WINDOWS_OPENING else departed)

    return _AnOnset(minute, buckets, departed_there)


def _where_the_latest_lasting_run_began(departures: Sequence[bool],
                                        thresholds: AnomalyThresholds) -> int | None:
    """The first minute of the latest run that lasts, reached back across the
    pauses it keeps taking, or `None` where no run lasts."""
    required = thresholds.persistence_minutes

    for index in reversed(range(len(departures))):
        if not departures[index] or (index > 0 and departures[index - 1]):
            continue

        length = run_length_from(departures, index)

        if length >= required or index + length == len(departures):
            return _back_across_the_pauses_it_keeps_taking(departures, index, thresholds)

    return None


def _back_across_the_pauses_it_keeps_taking(departures: Sequence[bool],
                                            index: int,
                                            thresholds: AnomalyThresholds) -> int:
    """Where the incident whose latest run begins at `index` began, reached back
    across every pause shorter than the clear stretch a recovery from it has to
    show.

    The latest run is the onset because a service that departs and comes back
    has had an incident that is over - and a pause the service keeps taking is
    not one. A capacity that will not settle is broken two minutes in three, and
    read run by run its incident began a minute before the window ended: every
    figure measured from that onset covered one minute of a quarter of an hour.
    Whether a pause ended the incident is the question recovery already answers,
    so it is asked the same way - `clear_minutes_a_recovery_has_to_show` - and a
    pause shorter than that answer is the incident still going on.

    Measured rather than set, for the reason the recovery's wait is: a bridge of
    one minute fits two bad minutes for one good and is wrong about the next
    ratio. Read off the pauses that are the incident's, as the recovery's is, so
    strays in the calm before it are no rhythm of its own. Only runs that are
    themselves a state are joined: a minute departing alone is not an incident,
    and a pause before it is not one the incident took. Where no pause recurs a
    recovery asks for one clear minute, no pause is shorter, and the latest run
    stands - every incident that does not flap is dated as before.
    """
    persisted_from = next(persisted_runs(departures, thresholds), None)
    if persisted_from is None:
        return index

    clear_minutes = clear_minutes_a_recovery_has_to_show(departures, thresholds, began=index)

    while index > persisted_from:
        before = index - 1
        while before >= 0 and not departures[before]:
            before -= 1

        if before < 0 or index - before - 1 >= clear_minutes:
            return index

        start = before
        while start > 0 and departures[start - 1]:
            start -= 1

        if run_length_from(departures, start) < thresholds.persistence_minutes:
            return index

        index = start

    return index


def _the_start_the_opening_can_claim(index: int, window_length: int) -> int:
    """The opening's answer, or the window's first minute when that answer
    lands too near the opening to have been measured against calm.

    A baseline drawn from minutes that are themselves climbing rises with the
    fault, so the first minute to clear it says where the window happens to
    open and not where anything began. The honest answer is then the earliest
    minute there is, reported as the lower bound it is - which is exactly what
    tells the Investigator to read further back rather than believe this one.
    """
    visible_from = _OPENINGS_BEFORE_A_START_IS_VISIBLE * opening_length(window_length)

    return index if index >= visible_from else 0


def earliest_bucket_is_anomalous(buckets: Sequence[MetricBucket],
                                 thresholds: AnomalyThresholds) -> bool:
    """Whether the window opens already inside the incident - the structural
    trigger for widening the next iteration (spec §9).

    True means no calm stretch is visible: the baseline is off the left edge,
    so the onset predates everything retrieved and the next iteration has to
    reach further back. An empty window has no earliest bucket and so cannot
    show one.
    """
    if not buckets:
        return False

    return find_onset(buckets, thresholds) == buckets[0].bucket_id


def has_a_departure_in_it(buckets: Sequence[MetricBucket],
                          thresholds: AnomalyThresholds) -> bool:
    """Whether this window holds an incident for a recovery to be measured against.

    What keeps `has_recovered_since` from answering about a window it has no evidence
    of. That one reports every minute of a flat window as recovered, which is true of
    the minutes and says nothing about whether anything was ever wrong - so a caller
    reading it alone confirms whatever was just done on the strength of a window that
    was never evidence of anything.

    A sibling asked first rather than a wider answer from that one, which is the
    shape this package already chose for the same class of defect:
    `has_a_reading_since` exists because a `False` from the recovery question
    covered a service nobody watched and a service that has not come back. One
    mechanism applied twice is worth more than two mechanisms for one problem.

    Takes no moment, and that absence is the design rather than an omission. The
    natural reading of a moment here would be "a departure *before* it", and that
    is a state the package deliberately supports: the incident's own level in
    `recovery` falls back to every departed minute in the window precisely
    because an action can land at or before the first departed minute, and a
    flapping capacity asked from every minute in turn does exactly that. A
    predicate answering `False` there would stop a caller judging a window that
    plainly holds an incident. What a caller needs to know is whether *this
    window* holds one, which is a question about the window and not about the
    action dividing it.

    The same bar `find_onset` holds, by using it rather than by a comment
    promising the bars match. A single departed minute is not an incident - it has,
    by the next minute, already come back - and two rules disagreeing about that
    would leave a caller told there is something to judge and an onset finder that
    never found it.

    It knows nothing about how an incident was dated or what was done about it.
    Both belong to the layers above a metrics rule, and a predicate taught either
    would be this module reaching into them.
    """
    return find_onset(buckets, thresholds) is not None
