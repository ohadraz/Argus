"""The minutes nobody read of an incident seen in a figure that can go unreported: in the
memory in use, or in what the paging rule reads of it or of the CPU (spec §16).

Internal to `anomaly`. Such a minute is neither the incident nor its end: read as clear,
it ended an incident nobody could see any more, or dated one from after the gap.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from evidence_contract import MetricBucket, the_figures_unreported_in

from anomaly.departing import (
    FEWEST_CALM_MINUTES,
    AnomalyThresholds,
    JudgedSeries,
    the_judged_series,
)
from anomaly.pauses import clear_minutes_a_recovery_has_to_show


def the_minutes_that_say(buckets: Sequence[MetricBucket],
                         departed_in: Callable[[JudgedSeries], Sequence[bool]],
                         thresholds: AnomalyThresholds) -> Sequence[MetricBucket]:
    """`buckets` without the unread minutes that say nothing of an incident: those that
    come while the series they are missing from is in one, where no other series is up.
    `departed_in` says which minutes of a series are.

    A series is in its incident from a minute it was up in until it has read clear for
    as long as a recovery from it has to show. One good minute of a flap ends nothing,
    and a gap that begins after it is a gap inside the incident. Twenty clear minutes end
    any: they are a calm of their own.

    A minute another series is up in is the incident whatever this one would have said.
    One that comes after the series was back is kept, since the others say what they say
    of it.
    """
    unread = minutes_unread(buckets)

    if not any(unread):
        return buckets

    each_series = the_judged_series(buckets)
    each_departed = [departed_in(series) for series in each_series]
    lost_from_one = [any(minute) for minute in zip(*(
        _lost_while_in_an_incident(series, is_up, unread, thresholds)
        for series, is_up in zip(each_series, each_departed, strict=True)
    ), strict=True)]
    one_is_up = [any(minute) for minute in zip(*each_departed, strict=True)]

    return [bucket for bucket, is_lost, is_up
            in zip(buckets, lost_from_one, one_is_up, strict=True) if is_up or not is_lost]


def _lost_while_in_an_incident(series: JudgedSeries,
                               departed: Sequence[bool],
                               unread: Sequence[bool],
                               thresholds: AnomalyThresholds) -> list[bool]:
    """Whether each minute is one `series` went unread in while it was in an incident."""
    if None not in series.values:
        return [False] * len(series.values)

    where_it_was_read = [is_up for value, is_up in zip(series.values, departed, strict=True)
                         if value is not None]
    minutes_to_be_back = min(
        clear_minutes_a_recovery_has_to_show(where_it_was_read, thresholds, began=None),
        FEWEST_CALM_MINUTES
    )
    lost: list[bool] = []
    clear_minutes = minutes_to_be_back

    for value, is_unread, is_up in zip(series.values, unread, departed, strict=True):
        lost.append(value is None and is_unread and clear_minutes < minutes_to_be_back)

        if value is not None:
            clear_minutes = 0 if is_up else clear_minutes + 1

    return lost


def the_minutes_read(buckets: Sequence[MetricBucket]) -> Sequence[MetricBucket]:
    """`buckets` without the minutes the rule's series went unread in, whatever was read
    before them - and all of them in a window read for no rule.

    For what is asked of the rule's series alone, where only a calm long enough to judge
    from ends an incident: twenty minutes nobody read are no such calm.
    """
    if all(bucket.rule_reading is None for bucket in buckets):
        return buckets

    return [bucket for bucket, is_unread in zip(buckets, minutes_unread(buckets), strict=True)
            if bucket.rule_reading is not None or not is_unread]


def minutes_unread(buckets: Sequence[MetricBucket]) -> list[bool]:
    """Whether each minute lacks a figure that can go unreported (`MAY_GO_UNREPORTED`)
    and that the window has elsewhere: where one of its series has no reading either,
    nobody read it.

    A series with none in a minute that lacks no such figure is no unread one. A rule
    that counts failures has no series once new replicas serve, since nothing alive has
    failed, and there no reading is the recovery.
    """
    if not buckets:
        return []

    unreported = [the_figures_unreported_in(bucket) for bucket in buckets]
    never_reported = frozenset.intersection(*unreported)

    return [bool(in_this_minute - never_reported) for in_this_minute in unreported]
