"""How a stored value is written for a reader.

Here rather than in the document because formatting belongs to whatever shows a
value: the postmortem keeps every amount at the precision it was computed to,
and only what shows it rounds. Here rather than in the page because the page is
not the only thing that shows one - the PDF writes the same amounts, and an
amount written two ways is two figures to a reader comparing them.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Final

from narration import said_as_a_day, said_as_a_time

# A whole commit as git names one: forty hex digits, lower case.
_A_WHOLE_COMMIT: Final = re.compile(r"[0-9a-f]{40}")

# How much of a commit git shows, and so how much a reader pastes back into it.
_A_SHORT_COMMIT: Final = 7


def as_span(span: timedelta) -> str:
    """A stretch of time to the second, from its largest unit down: `2m 40s`,
    `1h 0m 5s`, `7d 0h 3m 5s`, `45s` - or `less than a second`.

    Every unit below the first is said, zero or not, so each sits where a
    reader expects to find it.

    Cut to the whole seconds that have passed rather than rounded, as the
    figure the prose is written from is: one span shown on a tile and named in
    a sentence has to be the same second in both, and a second not yet over is
    not one to claim.
    """
    seconds = span // timedelta(seconds=1)

    if seconds < 1:
        return "less than a second"

    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)

    if days:
        return f"{days}d {hours}h {minutes}m {seconds}s"

    if hours:
        return f"{hours}h {minutes}m {seconds}s"

    if minutes:
        return f"{minutes}m {seconds}s"

    return f"{seconds}s"


def as_minutes(minutes: int) -> str:
    """The engineer minutes a response took: `12 min`, or `none` where nobody
    spent any - a measured nothing, which is not a figure nobody took."""
    return f"{minutes} min" if minutes else "none"


def as_revision(revision: str) -> str:
    """A whole commit by its first seven characters, as git shows one:
    `26f1d7e`. Anything else as written.

    Only a whole commit is cut: a deployment's state is whatever the
    investigation called it, and a tag or a commit already short would lose
    the part that names it.
    """
    if _A_WHOLE_COMMIT.fullmatch(revision):
        return revision[:_A_SHORT_COMMIT]

    return revision


def in_utc(moment: datetime) -> str:
    """A moment, rendered in UTC and saying so: its date, then its time as the
    kernel says one - to the second only where it has one.

    The zone is written out rather than assumed. The Target Service's console
    stamps its minutes in UTC and labels them; an unlabelled time beside it
    reads as local, and the two look as though they disagree about when the
    incident happened.

    Converted rather than trusted: the value arrives from a `TIMESTAMPTZ` in
    whatever zone the connection is set to, and formatting it as it comes would
    make the label a guess.
    """
    return f"{moment.astimezone(UTC):%Y-%m-%d} {said_as_a_time(moment)} UTC"


def on_the_clock(moment: datetime, pattern: str) -> str:
    """A moment in UTC, unlabelled and in `pattern` - for markup a script reads.

    Every moment a person reads is said through the kernel's time, which no
    pattern here could keep in step with. A script reads a pattern of its own,
    and it is that one this is asked for.
    """
    return moment.astimezone(UTC).strftime(pattern)


def on_the_day(moment: datetime, then: str = "") -> str:
    """The day a moment falls on in UTC, said as the kernel says one, and
    after it whatever of the moment `then` says.

    The kernel's day rather than `strftime`'s `%b`, which follows the locale:
    narration's lines on the same page say their days the kernel's way, and
    the two would agree only while the process stayed in the C locale.
    """
    at = moment.astimezone(UTC)

    return f"{said_as_a_day(at)}{at.strftime(then)}"


def on_the_clock_of(moment: datetime, day: date) -> str:
    """A moment as a table's time column says one: its time alone on `day`,
    the day the head names, and its day before its time on any other - a time
    alone below a head dated one day reads as a time of that day."""
    if moment.astimezone(UTC).date() == day:
        return said_as_a_time(moment)

    return f"{on_the_day(moment)} {said_as_a_time(moment)}"


def on_the_day_and_clock(moment: datetime) -> str:
    """A moment in UTC with its day and year, and its time as the kernel says
    one - to the second only where it has one: "Oct 21, 2026, 19:12:55"."""
    return f"{on_the_day(moment, ', %Y, ')}{said_as_a_time(moment)}"
