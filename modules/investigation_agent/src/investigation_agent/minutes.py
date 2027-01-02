"""The per-minute metrics as a model is shown them: rows under one header, and what
the rows cannot say of themselves.

One form wherever the minutes are shown - in the opening message, and by the tool
that reads them again where the opening had none to show.
"""

from __future__ import annotations

from datetime import datetime
from typing import Final

from core import to_iso
from evidence_contract import (
    RULE_READING_FIELD,
    MetricBucket,
    RuleReading,
    the_figures_unreported_in,
)

from investigation_agent.onset import which_way_the_rules_series_is_worse

HOW_THE_ROWS_ARE_LAID_OUT: Final = (
    "One row per minute, in time order, comma-separated under the header."
)
WHAT_AN_EMPTY_CELL_IS: Final = (
    "An empty cell is a reading this service does not have at all, which is not the "
    "same as a reading of zero."
)

# Said only where such a cell is: the sentence above, alone, would have a service that
# uses no CPU, and that reads as an idle one - and one with no limit on its memory,
# where the exporter that would say so is not there.
_WHAT_AN_EMPTY_CPU_CELL_IS: Final = (
    "The cpu_used_cores column is the exception: every service uses CPU, so an empty "
    "cell there is a use nobody reported, and says neither that the service was busy "
    "nor that it was idle. The limits are not the service's own to report either, so an "
    "empty cell under memory_limit_bytes or cpu_limit_cores may be a limit nobody "
    "reported rather than one the service does not have."
)

_WHAT_AN_EMPTY_MEMORY_CELL_IS: Final = (
    "Every service uses memory too, so an empty cell under memory_used_bytes is a use "
    "nobody reported: what the memory did in that minute is unknown, and it is no sign "
    "that the memory held still."
)
_WHAT_AN_EMPTY_START_CELL_IS: Final = (
    "An empty cell under process_start_time_seconds is a start nobody reported: a "
    "restart in that minute would not show in the rows, so none showing says nothing "
    "of whether there was one."
)


def what_an_empty_cell_is(metric_buckets: list[MetricBucket]) -> str:
    """What the empty cells of these minutes' rows say, for beside the rows - and of an
    empty cell for the CPU in use, the memory in use or the process's start, each only
    where a minute has one, that it is unknown."""
    unreported = frozenset[str]().union(*map(the_figures_unreported_in, metric_buckets))
    what_is_unknown = {
        "cpu_used_cores": _WHAT_AN_EMPTY_CPU_CELL_IS,
        "memory_used_bytes": _WHAT_AN_EMPTY_MEMORY_CELL_IS,
        "process_start_time_seconds": _WHAT_AN_EMPTY_START_CELL_IS
    }

    return " ".join([WHAT_AN_EMPTY_CELL_IS, *(
        said for figure, said in what_is_unknown.items() if figure in unreported
    )])


def what_the_rules_reading_is(rule: str | None,
                              metric_buckets: list[MetricBucket]) -> str | None:
    """What the rows' rule_reading column holds and which way `rule` calls it worse,
    or `None` where no minute carries it.

    Said once, beside the rows, rather than carried in every row: a column the model
    cannot place is a number with no meaning, and the one thing its values cannot say
    for themselves is which way the rule calls worse.
    """
    worse_when = which_way_the_rules_series_is_worse(metric_buckets)

    if worse_when is None:
        return None

    rule_named = f"the rule that fired ({rule})" if rule else "the rule that fired"

    return (
        f"rule_reading is the series {rule_named} evaluates, and that rule calls "
        f"it worse when {worse_when} its threshold. A departure in it is a "
        f"departure in exactly what the rule fired on, even where every other "
        f"column is flat."
    )


def what_no_minute_means(metric_buckets: list[MetricBucket] | None) -> str | None:
    """Why there is no minute of metrics to show a model, where there is none -
    `None` where there is some. `metric_buckets` is `None` where the read went
    unanswered.

    Two absences told apart, because they are fixed by different people: a read
    that answered with nothing, and one that never answered. Neither says
    anything about the service - not that it is well, not that it is broken.
    """
    if metric_buckets:
        return None

    said = ("The service's metrics could not be read." if metric_buckets is None
            else "The service's metrics were read and came back with no minute in them.")

    return (f"{said} So nothing here says how the service is doing, or has done, at "
            f"all - not that it is well and not that it is broken.")


def the_minutes_as_rows(metric_buckets: list[MetricBucket]) -> str:
    """The window as a header and a row per minute, rather than an object each.

    Every reading of every minute still goes in front of the model - what
    changes is that each is labelled once for the window instead of once for
    the minute. Over a full three-hundred-and-sixty-minute window that is the
    difference between 59,468 tokens and 17,057, and none of it is
    information: the field names are four fifths of the payload, and the
    readings they label are the fifth worth sending. It is also the largest
    thing in an opening message, resent on every turn of the conversation, so
    what it costs is paid once per turn rather than once per investigation.

    The fields are taken from the model rather than listed here, so a reading
    added to a bucket arrives in the header without anyone remembering this.
    An absent reading is an empty cell and a zero is a zero, which is said beside
    the rows (`what_an_empty_cell_is`): a service consulting no cache has no hit ratio, and a
    cache answering nothing has one of zero, and a reader that could not tell
    them apart would diagnose the second as the first.

    The rule's reading is the one field left out when no minute carries it. It
    is not a measurement of the service a deployment may lack, as the hit ratio
    is, but what the paging rule evaluates - and a window read for no rule has
    no such column to report empty. Where it is present its cell is the value
    alone: the direction is the same on every minute, and is said once beside
    the rows rather than in each of them.
    """
    fields = [
        field
        for field in MetricBucket.model_fields
        if field != RULE_READING_FIELD
        or which_way_the_rules_series_is_worse(metric_buckets) is not None
    ]
    rows = [
        ",".join(_the_cell(getattr(bucket, field)) for field in fields)
        for bucket in metric_buckets
    ]

    return "\n".join([",".join(fields), *rows])


def _the_cell(reading: object) -> str:
    """One reading as a row writes it: empty where there is none, a rule's
    reading as the number its rule compares, and the minute as every moment is
    written - which `str` of one is not."""
    if reading is None:
        return ""

    if isinstance(reading, RuleReading):
        return str(reading.value)

    if isinstance(reading, datetime):
        return to_iso(reading)

    return str(reading)
