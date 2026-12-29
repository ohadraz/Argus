from __future__ import annotations

import os
from datetime import UTC, datetime
from functools import cache
from typing import Annotated

from pydantic import BeforeValidator, PlainSerializer, WithJsonSchema

from core.clock import Clock, the_clock_named_by

TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


@cache
def the_clock() -> Clock:
    """This process's clock, named by the environment the first time it is
    asked for, and the same clock every time after.

    Named once: a stack sets the epoch and speed before it starts anything, and
    a clock that could change under a running walk would have two readings of
    one instant disagree. On first use rather than at import, so that naming
    the kernel reads nothing - and each process's root asks for it first thing
    in `main`, so that a stack configured by half is refused as the process
    starts, not at the first timestamp a walk writes.
    """
    return the_clock_named_by(os.environ)


def utc_now() -> datetime:
    """Now, in UTC - and a seam a test can replace with a clock that does not
    actually wait.

    Here rather than in whichever module first needed to know the time. Two
    agents and a page all measure against the same instant, and a clock kept
    inside one of them is a clock the others import an agent to read.

    The stack's clock rather than the wall's: the real one wherever nothing says
    otherwise, and a faster one where a stack runs on simulated time - see
    `core.clock`.
    """
    return the_clock().now()


def sleep_on_the_clock(seconds: float) -> None:
    """Waits `seconds` of the stack's clock - see `Clock.sleep` for which waits
    those are."""
    the_clock().sleep(seconds)


def in_real_time(seconds: float) -> float:
    """How long `seconds` of the stack's clock lasts on the real one - see
    `Clock.in_real_time`."""
    return the_clock().in_real_time(seconds)


def to_iso(moment: datetime) -> str:
    """`moment` in wire format: UTC, to the second, a trailing `Z`.

    A naive moment is read as UTC, the rule `parse_iso` reads by, so that a
    moment written and read back is the one it was. Read in this process's zone
    instead, it would move with the machine.
    """
    utc = moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)

    return utc.strftime(TIMESTAMP_FORMAT)


def to_iso_minute(moment: datetime) -> str:
    """The minute `moment` falls in, in wire format - the instant truncated.
    """
    return to_iso(moment.replace(second=0, microsecond=0))


def the_second(moment: datetime) -> datetime:
    """`moment` as the value `to_iso` writes: in UTC, with nothing under the second."""
    return parse_iso(to_iso(moment))


def the_minute(moment: datetime) -> datetime:
    """The start of the minute `moment` falls in, in UTC."""
    return the_second(moment).replace(second=0)


def parse_iso(value: str) -> datetime:
    """Reads an ISO-8601 instant, treating a naive one as UTC.

    Raises `ValueError` when `value` is not a timestamp at all.
    """
    parsed = datetime.fromisoformat(value)

    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _read(value: object) -> datetime:
    """A moment as it arrives: the text of one, or an instant. Raises `ValueError`
    for anything else - a number among it, which pydantic would take for seconds
    since the epoch."""
    if isinstance(value, str):
        return the_second(parse_iso(value))

    if isinstance(value, datetime):
        return the_second(value)

    raise ValueError(f"no moment is said as a {type(value).__name__}")


# A moment as a contract carries it: an instant in the code, so that two are compared
# and not their spellings, and `to_iso`'s text wherever it is written - in JSON, in a
# row, and in the plain values `model_dump` answers with.
#
# To the second as it is read, since that is all that is written: a fraction kept in
# between would leave a value unequal to itself read back. So it is no type for a
# moment stored with its fraction, as an event's own `at` is.
#
# `model_copy(update=...)` and a dataclass check nothing they are handed, so whoever
# builds one hands it `the_second(...)`. An instant put into text is said by
# `to_iso` and never by itself, which Python spells with a space and an offset.
#
# Its schema is text's and no more: a tool's client was never told a format.
#
# The moments an incident's events carry (`incident_events`) are text, by decision.
# Each is written once, with `to_iso`, by whoever saw it happen, and is read back from
# the log by a story that says it and a write-up that parses the few it measures from.
# None is put in order as text, which is what this type is for, and every event would
# have to be built and read another way for it. The page does find a row of metrics by
# one: both sides of that match are written by `to_iso`.
Moment = Annotated[
    datetime,
    BeforeValidator(_read),
    PlainSerializer(to_iso, return_type=str),
    WithJsonSchema({"type": "string"})
]
