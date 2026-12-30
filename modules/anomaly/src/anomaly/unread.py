"""The minutes nobody read of an incident the paging rule sees in the CPU (spec §16).

Internal to `anomaly`. A rule on the CPU has no reading in a minute the platform reported
no CPU for, and such a minute is neither the incident nor its end: read as clear, it ended
an incident nobody could see any more, or dated one from after the gap.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from evidence_contract import MetricBucket

from anomaly.departing import (
    FEWEST_CALM_MINUTES,
    AnomalyThresholds,
    JudgedSeries,
    the_judged_series,
    the_rules_series_in,
)
from anomaly.pauses import clear_minutes_a_recovery_has_to_show


def the_minutes_that_say(buckets: Sequence[MetricBucket],
                         departed_in: Callable[[JudgedSeries], Sequence[bool]],
                         thresholds: AnomalyThresholds) -> Sequence[MetricBucket]:
    """`buckets` without the unread minutes that say nothing of an incident: those that
    come while the rule's series is in one, where no other series is up. `departed_in`
    says which minutes of a series are.

    The series is in its incident from a minute it was up in until it has read clear for
    as long as a recovery from it has to show. One good minute of a flap ends nothing,
    and a gap that begins after it is a gap inside the incident. Twenty clear minutes end
    any: they are a calm of their own.

    A minute another series is up in is the incident whatever the rule's would have said.
    One that comes after the rule's series was back is kept, since the five others say
    what they say of it.
    """
    unread = minutes_unread(buckets)

    if not any(unread):
        return buckets

    # The rule's series is the last of those judged (`the_judged_series`).
    *the_five, in_the_rules = [departed_in(series) for series in the_judged_series(buckets)]
    another_is_up = [any(minute) for minute in zip(*the_five, strict=True)]
    where_it_was_read = [is_up for bucket, is_up in zip(buckets, in_the_rules, strict=True)
                         if bucket.rule_reading is not None]
    minutes_to_be_back = min(
        clear_minutes_a_recovery_has_to_show(where_it_was_read, thresholds, began=None),
        FEWEST_CALM_MINUTES
    )
    say: list[MetricBucket] = []
    clear_minutes = minutes_to_be_back

    for bucket, is_unread, is_up, another in zip(buckets, unread, in_the_rules, another_is_up,
                                                 strict=True):
        if bucket.rule_reading is not None:
            clear_minutes = 0 if is_up else clear_minutes + 1
        elif is_unread and clear_minutes < minutes_to_be_back and not another:
            continue

        say.append(bucket)

    return say


def the_minutes_read(buckets: Sequence[MetricBucket]) -> Sequence[MetricBucket]:
    """`buckets` without its unread minutes, whatever was read before them.

    For what is asked of the rule's series alone, where only a calm long enough to judge
    from ends an incident: twenty minutes nobody read are no such calm.
    """
    return [bucket for bucket, is_unread in zip(buckets, minutes_unread(buckets), strict=True)
            if not is_unread]


def minutes_unread(buckets: Sequence[MetricBucket]) -> list[bool]:
    """Whether each minute is one nobody read: with neither the CPU nor the rule's series.

    A minute the CPU was read in is not one. A rule that counts failures has no series once
    new replicas serve, since nothing alive has failed, and there no reading is the
    recovery. No minute is one in a window with the CPU in none, where the rule read what it
    did of something else, nor in a window read for no rule.
    """
    if (the_rules_series_in(buckets) is None
            or all(bucket.cpu_used_cores is None for bucket in buckets)):
        return [False] * len(buckets)

    return [bucket.cpu_used_cores is None and bucket.rule_reading is None for bucket in buckets]
