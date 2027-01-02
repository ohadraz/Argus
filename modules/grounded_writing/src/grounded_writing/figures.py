"""A figure prose may name: what one is, what it measures, and how a reader is
told an instant.

A figure is written by its name and written in by code (`figures_written`), so
what is held here is what that needs of one: the two forms it has, the kind that
decides what it can be worked with, and how a word of prose is told from a
figure written in digits. Which figures there are, what each name measures and
how each is found is its writer's to say: a name here would be one writer's
field.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Final

from pydantic import BaseModel
from wording import said_as_a_day, said_as_a_time

# A figure written in digits: a number, with whatever marks a number wears - a
# sign, a currency, a percentage, a unit, the rest of a date or an instant. Any
# other word with a digit in it is a name: a label (`T2`, `AI-3`), a revision,
# a pod. Refusing those refused the evidence's own words, and a revision refused
# as a figure was swapped for a label nobody outside the prompt can read.
#
# A time wears the marks a log or a clock writes it with: a trailing `Z` for
# UTC, a clock's `23h16`, a span's `5m`.
_A_FIGURE: Final = re.compile(
    r"[~≈]?[-+−]?[$€£¥₪]?"
    r"\d[\d,.:/-]*"
    r"(?:T[\d:.]+Z?)?"
    r"(?:-?(?:%|[kKMB]|bn|ms|s|secs?|m|mins?|minutes?|h\d{2}|h|hrs?|hours?"
    r"|d|days?|weeks?|x|[KMGT]i?B|am|pm|Z))?"
)

# What joins two figures into one word: a range (`21:35–21:39`, the form log
# groups are printed in) or an interval (`…Z/…Z`, as an instant pair is written).
_BETWEEN_FIGURES: Final = re.compile(r"[–—/]")

# What a word is trimmed of before it is judged: the punctuation prose wraps a
# word in, which is not part of the number it is.
AROUND_A_WORD: Final = "()[],;:.!?\"'"

# A number inside a logged message, and what stands for it where the message is
# shown once for all the times it was logged and the number was not the same in
# each: `{"left":37}` and `{"left":12}` are shown as `{"left":#}`.
#
# One with its thousands set apart is one number only where a reader would read it so:
# after a space, a bracket, an equals sign or a currency. `[1,200]` is two numbers, and
# `09:00:00,123` is how Python's `logging` writes a second and its milliseconds.
A_NUMBER_LOGGED: Final = re.compile(
    r"((?<![^\s(=$€£¥₪])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d|,\d)"
    r"|\d+(?:\.\d+)?)"
)
WHERE_IT_VARIED: Final = "#"

# An instant as a wire format writes one, which the alert's sender may.
_AN_INSTANT: Final = re.compile(r"\d{4}-\d{2}-\d{2}T[\d:.]+Z?")


class FigureKind(StrEnum):
    """What a figure is a measure of, which decides what it can be worked with.

    Said as the fault about a working says it.
    """

    INSTANT = "an instant"
    SPAN = "a span"
    SHARE = "a share"
    LEVEL = "a level"


class Figure(BaseModel):
    """One figure the incident gives: as the model is shown it, and as the
    document writes it in.

    Two forms, because they are read for different things. The model reads an
    instant to the second in the form every other instant it is handed takes,
    and compares them; a reader reads a sentence.

    `a_set_of_minutes` where it is the minutes a log group was logged in after
    Argus first acted: known by what it is, since a set of one minute is
    written as a moment is, and a sentence placing a moment at it says less
    than it does.

    `kind` where a row Argus measured states it, whose name says nothing of
    what it measures: `R1.3` is a level only because R1 is a row of them.
    """

    given: str
    written: str
    a_set_of_minutes: bool = False
    kind: FigureKind | None = None


def is_a_figure(word: str) -> bool:
    """Whether a word is a figure written in digits - or a range or interval of
    them, every part of which is one.

    Matched whole first, so that a rate (`5/s`, `120/min`) is the one figure it
    is rather than a number and a unit split apart. Then split, so that a range
    whose first half ends in a `Z` or a time is still read part by part, and so
    that `HTTP/2` and `AI-3/AI-4` stay the names they are: neither is a figure
    whole, and not every part of either is one.
    """
    parts = [part for part in _BETWEEN_FIGURES.split(word) if part]

    return (bool(_A_FIGURE.fullmatch(word))
            or (bool(parts) and all(_A_FIGURE.fullmatch(part) for part in parts)))


def the_value_of(logged: str) -> float:
    """What a number found in a log line (`A_NUMBER_LOGGED`) is worth, its thousands set
    apart or not."""
    return float(logged.replace(",", ""))


def is_an_instant(word: str) -> bool:
    """Whether a word is an instant as a wire format writes one, whole."""
    return bool(_AN_INSTANT.fullmatch(word))


def kind_of(name: str,
            figures: Mapping[str, Figure],
            kinds: Mapping[str, FigureKind]) -> FigureKind | None:
    """A figure's kind: by its name where its writer says what that name
    measures (`kinds`), as its row gave it where a measured row states it, and
    otherwise an instant where it was shown as one - a line of an account's time
    is an instant whoever wrote it - or none, where what it measures is its
    writer's to know.

    By its name first, whether or not `figures` holds it: a working of a figure
    this run could not measure is told what it could be worked with all the
    same."""
    if name in kinds:
        return kinds[name]

    if name in figures and figures[name].kind is not None:
        return figures[name].kind

    if name in figures and is_an_instant(figures[name].given):
        return FigureKind.INSTANT

    return None


def as_a_reader_says(at: datetime, day: date | None) -> str:
    """An instant as the page says one: to the minute, and to the second only
    where it has one - a minute said "20:45:00" claims a precision nothing
    measured.

    The day only where it is not the `day` the incident began: the page dates
    the incident once, in its head, and "Oct 20, 2026, 22:45 UTC" said in every
    sentence buries the time a reader is after. Never the year, which the head
    says too. In full where there is no day it began to leave unsaid.
    """
    at = at.astimezone(UTC)

    if day is None:
        return f"{said_as_a_day(at)}, {at:%Y}, {said_as_a_time(at)} UTC"

    if at.date() != day:
        return said_with_its_day(at)

    return f"{said_as_a_time(at)} UTC"


def said_with_its_day(at: datetime) -> str:
    """An instant with its day and without its year."""
    return f"{said_as_a_day(at)}, {said_as_a_time(at)} UTC"
