"""Prose with every figure it names written in, and the checks on how a sentence
names them.

The model writes each figure's name where the figure goes, `{duration}`, and
code writes the figure in from the table of them it is handed, in digits,
exactly as the incident gave it.

A figure the incident never gave as one - how long until it was back to normal,
how many times worse it got - is a working of two it did,
`{back_to_normal - began}`, which
code works out from the two figures as the model was shown them: by their kinds,
so an instant less an instant is a span and two shares subtract to points, and
from what was shown rather than what was measured, so the result never
disagrees with the figures beside it by a rounding. What each name measures is
the writer's to say, and comes in beside its figures (`kinds`), as does the day
an instant worked out is said against (`day`): neither is defaulted, so a writer
that has none says so.

Before anything is written in, a sentence's namings are held to what can be:
a unit said after a figure that misreads its scale, a working that works out to
nothing, and anything in braces that is neither a name nor a working, are sent
back to the model rather than written.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Final

from core import parse_iso
from wording import as_a_sentence_opens, said_as_a_level, said_as_a_span

from grounded_writing.figures import (
    A_NUMBER_LOGGED,
    WHERE_IT_VARIED,
    Figure,
    FigureKind,
    as_a_reader_says,
    kind_of,
)

# A figure's name: a word, and where the figure is one a piece of evidence
# states, its place in that evidence (`Gbac1.2`).
_A_NAME: Final = r"[A-Za-z][A-Za-z0-9_]*(?:\.\d+)?"

# A figure's name as the prose writes it.
A_FIGURE_NAME: Final = re.compile(rf"\{{({_A_NAME})\}}")

# One operation on two figures as the prose writes it, `{back_to_normal - began}`:
# the model names what it wants worked out, and code works it out.
_A_WORKING: Final = re.compile(rf"\{{\s*({_A_NAME})\s*([-+/])\s*({_A_NAME})\s*\}}")

# Either, in the order a sentence writes them: a name alone in group 1, or a
# working's two names in groups 2 and 4.
_A_NAMING: Final = re.compile(f"{A_FIGURE_NAME.pattern}|{_A_WORKING.pattern}")

# A figure's name where a writer is shown it, after the figure - and not one the
# evidence has in braces of its own, doubled, as a template does: `{{version}}`.
_A_NAME_SHOWN: Final = re.compile(
    rf"(?<!\{{){A_FIGURE_NAME.pattern}|{A_FIGURE_NAME.pattern}(?!\}})"
)

# What a quote is read by, to be looked for in the evidence: a name in braces, in
# group 1, or a letter that is part of none.
_A_NAME_OR_A_LETTER: Final = re.compile(rf"{A_FIGURE_NAME.pattern}|\S")

# Whatever space stands between two letters, or none.
_HOWEVER_SPACED: Final = r"\s*"

# A pair of braces and all that is in it, others too, written over with two
# characters no prose holds - its first, and each of the rest - so that a pattern
# can read past it whole: a pattern alone cannot tell which brace closes which.
_A_PAIR_OPENS: Final = "\x02"
_A_PAIR_GOES_ON: Final = "\x03"
_A_PAIR: Final = f"{_A_PAIR_OPENS}{_A_PAIR_GOES_ON}+"
_A_LETTER: Final = rf"[^{{}}\s{_A_PAIR_OPENS}{_A_PAIR_GOES_ON}]"

# Whatever a sentence has in braces, its pairs written over: a pair; and where a
# brace has no other, what it is written against - the pairs there, up to the last,
# or the word - so that a fault can quote more than the brace, and a brace beside a
# figure's name is read with it.
_IN_BRACES: Final = re.compile(
    rf"\{{+\s*(?:{_A_LETTER}*{_A_PAIR})+"
    rf"|\{{+\s*{_A_LETTER}*"
    rf"|(?:(?:{_A_LETTER}|{_A_PAIR})+\s*)?\}}+"
    rf"|{_A_PAIR}"
)


class _Measure(StrEnum):
    """What a unit measures, which decides which other units it can be
    mistaken for."""

    TIME = "time"
    SHARE = "share"
    POINTS = "points"
    RATIO = "ratio"


# Each unit a figure is written in with, by every spelling a sentence says it
# in, and what it measures. A figure written in carries its unit, and a model
# reading "215.13 ms {series_before}" writes "{series_before} ms" as often as
# the name alone - the unit sits outside the name where it is shown. Said again
# in another spelling it is still the same unit; said as another unit of the
# same measure it is a misreading of the figure's scale, which only the model
# can put right.
_UNITS: Final = {
    spelling: (unit, measure)
    for unit, measure, spellings in (
        ("millisecond", _Measure.TIME,
         ("ms", "msec", "msecs", "millisecond", "milliseconds")),
        ("second", _Measure.TIME, ("s", "sec", "secs", "second", "seconds")),
        ("minute", _Measure.TIME, ("min", "mins", "minute", "minutes")),
        ("hour", _Measure.TIME, ("h", "hr", "hrs", "hour", "hours")),
        ("day", _Measure.TIME, ("day", "days")),
        ("week", _Measure.TIME, ("week", "weeks")),
        ("percent", _Measure.SHARE, ("%", "percent", "per cent")),
        ("percentage point", _Measure.POINTS,
         ("percentage point", "percentage points", "point", "points")),
        ("times", _Measure.RATIO, ("times",)))
    for spelling in spellings
}

# What a figure says in brackets after its unit: what it counts, "14 minutes (from
# each responder taking the page until the page was closed)".
_WHAT_IT_COUNTS: Final = re.compile(r"\s*\([^()]*\)$")

# The longest spelling first, so "percentage points" is not read as "points".
_SPELLINGS_LONGEST_FIRST: Final = sorted(_UNITS, key=len, reverse=True)

# A floor as prose says it, and the same floor after an "at" of the prose's.
_AT_LEAST: Final = "at least"
_NO_LESS_THAN: Final = "no less than"
# Every way the prose says a floor of its own just before a figure.
_SAYINGS_OF_A_FLOOR: Final = (
    _AT_LEAST, _NO_LESS_THAN, "not less than", "no fewer than", "a minimum of"
)
# "More than" just before a figure, which says it is past the floor rather than
# at it - but not where a word before it makes it another claim: taken out of
# "no more than", it would leave the "no" standing before the figure.
_MORE_THAN: Final = re.compile(
    r"(?:^|(?<=\W))"
    + "".join(rf"(?<!\b{word} )"
              for word in ("no", "not", "little", "much", "far", "slightly", "well"))
    + r"more than $",
    re.IGNORECASE
)
# Where a clause ends: punctuation that a space or the text's end follows,
# which a figure's own "1,840.01" never is.
_A_CLAUSE_ENDS: Final = r"[.,;:!?](?:\s|$)"

# What a sentence says straight after a figure's name or a working, which may
# be its unit again: a percent sign, with or without a space, a unit `_UNITS`
# spells, or any other word - a unit's symbol as a level is written in it
# ("bytes") is the figure's own where the figure ends in it, and the writer's
# where not.
_A_UNIT_AFTER: Final = (
    r"(?P<after>\s*%|\s+(?:"
    + "|".join(re.escape(spelling).replace(r"\ ", r"\s+")
               for spelling in _SPELLINGS_LONGEST_FIRST if spelling != "%")
    + r")\b|\s+[^\W\d_]+\b)?"
)
_A_NAME_AND_A_UNIT: Final = re.compile(A_FIGURE_NAME.pattern + _A_UNIT_AFTER, re.IGNORECASE)
_A_WORKING_AND_A_UNIT: Final = re.compile(_A_WORKING.pattern + _A_UNIT_AFTER, re.IGNORECASE)

# What a ratio is written to: as far as a reader compares two levels by.
_A_TENTH: Final = Decimal("0.1")

# Each operation a working may ask for, as a sentence says it.
_OPERATIONS: Final = {"-": "minus", "+": "plus", "/": "divided by"}

# How each operation on two kinds is worked out, from the two figures as the
# model was shown them, into what the page writes. One missing works out to
# nothing, and is sent back to the model.
#
# A difference of two shares is in points rather than a share: "rose by 32.7%"
# reads as a share of where it started. A difference of two levels is a level,
# in whatever unit the paging rule watches.
_WORKINGS: Final[dict[tuple[FigureKind, str, FigureKind],
                      Callable[[Figure, Figure, date | None], str]]] = {
    (FigureKind.INSTANT, "-", FigureKind.INSTANT):
        lambda first, second, _: said_as_a_span(parse_iso(first.given)
                                                - parse_iso(second.given)),
    (FigureKind.INSTANT, "+", FigureKind.SPAN):
        lambda first, second, day: as_a_reader_says(parse_iso(first.given)
                                                    + _span_shown(second), day),
    (FigureKind.INSTANT, "-", FigureKind.SPAN):
        lambda first, second, day: as_a_reader_says(parse_iso(first.given)
                                                    - _span_shown(second), day),
    (FigureKind.SPAN, "+", FigureKind.SPAN):
        lambda first, second, _: said_as_a_span(_span_shown(first) + _span_shown(second)),
    (FigureKind.SPAN, "-", FigureKind.SPAN):
        lambda first, second, _: said_as_a_span(_span_shown(first) - _span_shown(second)),
    (FigureKind.SPAN, "/", FigureKind.SPAN):
        lambda first, second, _: _how_many_times(_seconds_shown(first) / _seconds_shown(second)),
    (FigureKind.SHARE, "-", FigureKind.SHARE):
        lambda first, second, _: (f"{_percent_shown(first) - _percent_shown(second)} "
                                  f"percentage points"),
    (FigureKind.SHARE, "/", FigureKind.SHARE):
        lambda first, second, _: _how_many_times(_percent_shown(first) / _percent_shown(second)),
    (FigureKind.LEVEL, "-", FigureKind.LEVEL):
        lambda first, second, _: _a_difference_of_levels(first, second),
    (FigureKind.LEVEL, "/", FigureKind.LEVEL):
        lambda first, second, _: _how_many_times(_level_shown(first) / _level_shown(second))
}

# A level as the model was shown it: the number, and whatever unit follows it -
# a space and the unit's name, or a percent sign straight after. The number
# may be one that is none, as Prometheus writes it (`+Inf`, `NaN`).
_A_LEVEL_SHOWN: Final = re.compile(r"^(?P<number>[-+]?(?:[\d.]+|Inf|NaN))(?P<unit>.*)$")
_PERCENT_SHOWN: Final = "%"

# A span, a count and its unit at a time, as `said_as_a_span` says one: "7
# minutes 12 seconds".
_A_COUNT_OF_A_UNIT: Final = re.compile(r"(\d+) (day|hour|minute|second)s?\b")


def names_in(prose: str) -> list[str]:
    """The figures a sentence names, in the order it names them - alone, or as
    what a working is worked out from."""
    return [name
            for naming in _A_NAMING.finditer(prose)
            for name in ([naming.group(1)] if naming.group(1) is not None
                         else [naming.group(2), naming.group(4)])]


def in_braces(prose: str) -> list[str]:
    """Whatever a sentence has in braces, braces and all, each once and in the
    order it is written: what it names, and what names nothing.

    Each from its outermost brace, with whatever it has in braces inside it: a name
    in a line of JSON is part of the line, and `{duration}}` is no name with a brace
    after it, which would go out beside the figure."""
    pairs_written_over = _with_its_pairs_written_over(prose)

    return list(dict.fromkeys(prose[found.start():found.end()]
                              for found in _IN_BRACES.finditer(pairs_written_over)))


def _with_its_pairs_written_over(prose: str) -> str:
    """`prose`, as long as it was, with each outermost pair of braces, and all it
    has inside, written over (`_A_PAIR`)."""
    opened: list[int] = []
    pairs: list[tuple[int, int]] = []
    for place, letter in enumerate(prose):
        if letter == "{":
            opened.append(place)
        elif letter == "}" and opened:
            opens = opened.pop()
            while pairs and pairs[-1][0] > opens:
                pairs.pop()
            pairs.append((opens, place + 1))

    kept = ""
    for opens, ends in pairs:
        kept += prose[len(kept):opens] + _A_PAIR_OPENS + _A_PAIR_GOES_ON * (ends - opens - 1)

    return kept + prose[len(kept):]


def braces_nobody_gave(prose: str, shown: str, figures: Mapping[str, Figure]) -> list[str]:
    """What a sentence has in braces that is no figure's name, no working of two
    and no quote of what its writer was shown (`quotes_what_was_shown`).

    Left in, it goes out as written: nothing here can know what `{ duration }` or
    `{duration * responders}` was meant to come to.
    """
    return [written for written in in_braces(prose)
            if _A_NAMING.fullmatch(written) is None
            and not quotes_what_was_shown(written, shown, figures)]


def quotes_what_was_shown(written: str, shown: str, figures: Mapping[str, Figure]) -> bool:
    """Whether what a sentence has in braces is the evidence's own text, quoted
    back: `shown` holds it, `shown` being everything its writer was handed to
    write from. A line of a log or of source is left as it is, any name of its own
    in braces with it.

    Never what names figures of `figures` and has no word or number of its own
    beside them - a name, or a name and a brace too many - nor what has a working of
    two of them, whatever the evidence holds: that one is written in, or refused
    where it comes to nothing. A diff's `{total - paid}` is text while either is no
    figure of the incident's.

    It is looked for whole, however it is spaced, and as its writer was shown it: a
    line quoted with a figure's name where the figure was is the line. The line was
    shown with each figure's name written after the figure, which is no part of it;
    and one logged many times over, with `WHERE_IT_VARIED` for a number that did.
    """
    quoted = _without_spaces(written)
    if _has_nothing_beside_its_figures(quoted, figures) or any(
            working.group(1) in figures and working.group(3) in figures
            for working in _A_WORKING.finditer(quoted)):
        return False

    the_evidence_s_own = _A_NAME_SHOWN.sub(
        lambda naming: ("" if (naming.group(1) or naming.group(2)) in figures
                        else naming.group(0)),
        shown)

    return re.search(_as_it_was_shown(quoted, figures), the_evidence_s_own) is not None


def _has_nothing_beside_its_figures(quoted: str, figures: Mapping[str, Figure]) -> bool:
    """Whether `quoted` names a figure, and has no letter or digit but in such names."""
    beside = A_FIGURE_NAME.sub(
        lambda naming: "" if naming.group(1) in figures else naming.group(0), quoted)

    return beside != quoted and not any(letter.isalnum() for letter in beside)


def _as_it_was_shown(quoted: str, figures: Mapping[str, Figure]) -> str:
    """The pattern of `quoted`, however it is spaced, with each figure it names as the
    incident gave it."""
    return _HOWEVER_SPACED.join(
        _as_a_line_shows(figures[part.group(1)].given) if part.group(1) in figures
        else _spaced_anyhow(part.group(0))
        for part in _A_NAME_OR_A_LETTER.finditer(quoted))


def _as_a_line_shows(given: str) -> str:
    """The pattern of a figure where a line has it whole - 0 is no part of 10, nor of
    0.5 - with each number in it as it is, or as a repeated line shows one that
    varied: `#%` for `36.50%`."""
    parts = A_NUMBER_LOGGED.split(given)
    begins = "" if parts[0] else r"(?<![\d.])"
    ends = "" if parts[-1] else r"(?!\.?\d)"

    return begins + _HOWEVER_SPACED.join(
        _spaced_anyhow(part) if place % 2 == 0
        else f"(?:{re.escape(part)}|{re.escape(WHERE_IT_VARIED)})"
        for place, part in enumerate(parts) if part) + ends


def _spaced_anyhow(text: str) -> str:
    return _HOWEVER_SPACED.join(re.escape(letter) for letter in _without_spaces(text))


def _without_spaces(text: str) -> str:
    return "".join(text.split())


def written_in(prose: str,
               figures: Mapping[str, Figure],
               *,
               kinds: Mapping[str, FigureKind],
               day: date | None,
               dated: Callable[[str], str] = lambda result: result) -> str:
    """`prose` with every figure it names, and every working of two, written in -
    for a postmortem's sentence and an executive overview alike.

    Each in turn, left to right, as `written` goes in where the prose stands:
    a working's result passed through `dated`; a unit said again after it left
    out (`_with_its_unit_once`); and its qualifiers, "at least" in front and
    "so far" behind, given way to where the prose says them already
    (`_said_once`). A name no figure has, and a working that cannot be worked
    out, are left as written, for the checks to send back: nothing here can
    know which figure was meant, and a guess written in would be a number
    nobody measured.

    `kinds` is what each name measures, and `day` the one an instant worked
    out is said against, or `None` where the reader was told none.

    One pass, because a figure's qualifier in front can rewrite the prose
    already passed ("at at least" becomes "at"), which only a pass keeping
    its own output can do. So each figure meets its clause with the figures
    before it written in and those after it not yet: two "so far" figures in
    one clause have it dropped from the second, where the first already said
    it.

    A sentence that opens with a figure opens with a capital once it is
    written in: "less than a second after the alert was raised" is written
    lower case.
    """
    opens_with_one = prose.startswith("{")
    said = sorted([*((naming, _worked_out(naming, figures, kinds, day))
                     for naming in _A_WORKING_AND_A_UNIT.finditer(prose)),
                   *((naming, figures[naming.group(1)].written
                      if naming.group(1) in figures else None)
                     for naming in _A_NAME_AND_A_UNIT.finditer(prose))],
                  key=lambda each: each[0].start())
    kept = ""
    passed = 0
    for naming, written in said:
        before = kept + prose[passed:naming.start()]
        passed = naming.end()
        if written is None:
            kept = before + naming.group(0)
            continue

        is_a_working = naming.re is _A_WORKING_AND_A_UNIT
        whole = dated(written) if is_a_working else written
        # The word after it stays where it is not the figure's own unit, and
        # is the prose's from there on.
        after = (naming["after"] or "") if _with_its_unit_once(whole, naming["after"]) != whole \
            else ""
        before, figure = _said_once(before, whole, after + prose[passed:])
        kept = before + figure + after

    kept += prose[passed:]

    return as_a_sentence_opens(kept) if opens_with_one else kept


def _said_once(before: str, written: str, after: str) -> tuple[str, str]:
    """The prose up to the figure, and `written` as it goes in after it: the
    figure less its qualifier in front - "at least" - where the prose says it
    just before, and less its qualifier behind - "so far" - where the
    figure's own clause says it anywhere. Each whole or not at all, and never
    the figure itself.

    The prose may say the floor in other words than the figure does - "no less
    than {customer_loss}" read "no less than at least 6,370.09 USD" - and they
    are kept as its own "at least" is. "More than" is not a floor but a claim
    past one, which nobody measured, so it gives way to the figure's.

    Shown a floor's tile, a model writes "at least {duration}", and the duration
    as prose says it carries its own "at least": written in whole, it read "at
    least at least 7 days". The prose's own words are the ones kept, so a
    sentence it opens with "At least" keeps its capital. Whole, because a word
    of the qualifier alone is the prose's own: "the lost takings at
    {customer_loss}" lost its "at" to the figure's, and read "takings at least".
    Kept, the prose's "at" would read "at at least", so a floor after it is
    said "no less than" - the same floor in other words. And where the prose
    wrote the "at at least" itself, its "at least" is read as the figure's: the
    one place the prose's words give way, because keeping them is the doubled
    word.

    "So far" is looked for across the clause rather than beside the name: "the
    lost takings so far at {customer_loss}" says it two words before, and a
    clause says a thing once whichever end it says it at. Only the clause - a
    "so far" a sentence away is about something else. Behind is what follows
    the figure's unit, the unit measured by its longest spelling: "2.5
    percentage points" has nothing behind it.
    """
    words = written.split(" ")
    figured = [place for place, word in enumerate(words) if any(map(str.isdigit, word))]
    if not figured:
        return before, written

    # Before the first number; and after the last one and the unit it is in.
    in_front = figured[0]
    behind = len(words) - figured[-1] - 1 - _the_unit_s_words(words[figured[-1] + 1:])
    qualifier = " ".join(words[:in_front])
    is_a_floor = qualifier.lower() == _AT_LEAST
    if is_a_floor and re.search(rf"(?:^|\W)at {_AT_LEAST} $", before, re.IGNORECASE):
        before = before[:-len(f"{_AT_LEAST} ")]
    if is_a_floor and (more_than := _MORE_THAN.search(before)):
        before = before[:more_than.start()]
        if more_than.group()[0].isupper():
            words[0] = words[0].capitalize()
    sayings = "|".join(map(re.escape, _SAYINGS_OF_A_FLOOR if is_a_floor else (qualifier,)))
    lead = in_front if in_front and re.search(
        rf"(?:^|\W)(?:{sayings}) $", before, re.IGNORECASE) else 0
    if (not lead and is_a_floor
            and re.search(r"(?:^|\W)at $", before, re.IGNORECASE)):
        words = [*_NO_LESS_THAN.split(" "), *words[in_front:]]
    rest = words[lead:]
    tail = behind if behind > 0 and re.search(
        rf"(?:^|\W){re.escape(' '.join(rest[-behind:]))}(?:\W|$)",
        _the_clause_around(before, after), re.IGNORECASE) else 0

    return before, " ".join(rest[:len(rest) - tail])


def _the_unit_s_words(following: Sequence[str]) -> int:
    """How many of the words after a figure's last number are its unit: a
    unit's longest spelling they open with, or the one word otherwise - a
    currency's code, say - or none where nothing follows."""
    said = " ".join(following).lower()
    for spelling in _SPELLINGS_LONGEST_FIRST:
        if said == spelling or said.startswith(f"{spelling} "):
            return len(spelling.split(" "))

    return min(len(following), 1)


def _the_clause_around(before: str, after: str) -> str:
    """The prose's words on either side of a figure, as far as the clause it is
    in reaches each way.

    A clause ends at punctuation followed by a space or by nothing, so the
    comma and the point inside "1,840.01 USD", already written in, end nothing.
    """
    return (re.split(_A_CLAUSE_ENDS, before)[-1] + " "
            + re.split(_A_CLAUSE_ENDS, after)[0])


def units_against_their_figures(prose: str,
                                figures: Mapping[str, Figure],
                                *,
                                kinds: Mapping[str, FigureKind],
                                day: date | None) -> list[tuple[str, str]]:
    """Each figure's name or working a sentence follows with a unit that
    measures what the one it is written in with does, but is another - as
    written, and with the unit the figure is written in with - in the order the
    sentence says them.

    "{series_before} seconds" on a figure written "215 ms" misreads its scale,
    and nothing here can tell which the sentence meant. A unit said again is
    not one (`written_in` writes it once), nor is a word after a
    figure written with no unit: that word is the writer's own.
    """
    written_in = [
        *((said, result) for said in _A_WORKING_AND_A_UNIT.finditer(prose)
          if (result := _worked_out(said, figures, kinds, day)) is not None),
        *((said, figures[said.group(1)].written) for said in _A_NAME_AND_A_UNIT.finditer(prose)
          if said.group(1) in figures)
    ]

    return [(said.group(0).strip(), _the_unit_ending(written))
            for said, written in sorted(written_in, key=lambda each: each[0].start())
            if _contradicts(written, said["after"])]


def _with_its_unit_once(written: str, after: str | None) -> str:
    """A figure written in, and what the sentence said after its name - left
    out where it is the unit the figure is written with: the word it ends in,
    or another spelling of that unit."""
    if after is None:
        return written

    said = _spelled(after)
    ends_in = _the_unit_of(written)
    if said == written.split()[-1].lower() or (ends_in is not None
                                               and ends_in == _UNITS.get(said)):
        return written

    return written + after


def _contradicts(written: str, after: str | None) -> bool:
    """Whether a unit said after a figure measures what the figure's own
    measures, but is another."""
    ends_in = _the_unit_of(written)
    said = _UNITS.get(_spelled(after)) if after is not None else None
    if ends_in is None or said is None:
        return False

    return said[1] == ends_in[1] and said[0] != ends_in[0]


def _the_unit_of(written: str) -> tuple[str, _Measure] | None:
    """The unit a figure is written in with, and what it measures - `None`
    where it ends in none this knows."""
    ending = _the_unit_ending(written)

    return _UNITS[ending] if ending else None


def _the_unit_ending(written: str) -> str:
    """The spelling a figure's written form ends in, as it spells it, before
    whatever it says in brackets that it counts - nothing where it ends in no
    unit."""
    lowered = _WHAT_IT_COUNTS.sub("", written.lower())

    for spelling in _SPELLINGS_LONGEST_FIRST:
        if (lowered.endswith(spelling) if spelling == "%"
                else lowered.endswith(f" {spelling}")):
            return spelling

    return ""


def _spelled(after: str) -> str:
    """A unit as said after a name, as `_UNITS` spells it."""
    return " ".join(after.split()).lower()


def workings_that_make_no_sense(prose: str,
                                figures: Mapping[str, Figure],
                                *,
                                kinds: Mapping[str, FigureKind]) -> list[tuple[str, str]]:
    """Each working a sentence asks for that works out to nothing, as written
    and with why, in the order it asks for them.

    Three of the reasons are this run's rather than the answer's: a figure
    that is no number (a level Prometheus answered `+Inf` or `NaN` for), a
    difference below nothing and a division by nothing are read from `figures`. A working
    from a figure `figures` lacks is the name check's to refuse, not this.
    """
    return [(working.group(0), why)
            for working in _A_WORKING.finditer(prose)
            if (why := _why_it_makes_no_sense(working.group(1), working.group(2),
                                              working.group(3), figures, kinds)) is not None]


def _why_it_makes_no_sense(first: str, operation: str, second: str,
                           figures: Mapping[str, Figure],
                           kinds: Mapping[str, FigureKind]) -> str | None:
    pair = (kind_of(first, figures, kinds), kind_of(second, figures, kinds))

    if (pair[0], operation, pair[1]) not in _WORKINGS:
        what_can_be = ", ".join(f"{one} {_OPERATIONS[asked]} {other}"
                                for one, asked, other in _WORKINGS)

        return (f"{_said_as_a_kind(first, pair[0])} {_OPERATIONS[operation]} "
                f"{_said_as_a_kind(second, pair[1])} works out to nothing - what can be "
                f"worked out is {what_can_be}")

    if pair[0] is None or pair[1] is None or first not in figures or second not in figures:
        return None

    for name, kind in ((first, pair[0]), (second, pair[1])):
        if not _magnitude_shown(figures[name], kind).is_finite():
            return f"{{{name}}} is no number, and nothing can be worked out from it"

    if operation == "/" and _magnitude_shown(figures[second], pair[1]) == 0:
        return f"{{{second}}} is nothing, and nothing divides by it"

    if (operation == "-" and pair[0] == pair[1]
            and _magnitude_shown(figures[first], pair[0])
            < _magnitude_shown(figures[second], pair[1])):
        return (f"{{{first}}} is less than {{{second}}}, so it comes out below nothing - "
                f"put the larger first and let the sentence say which way it went")

    return None


def _magnitude_shown(figure: Figure, kind: FigureKind) -> Decimal:
    """A figure as the model was shown it, as one number two of its kind can be
    compared by: an instant in seconds since the epoch, a span in seconds."""
    match kind:
        case FigureKind.INSTANT:
            return Decimal(str(parse_iso(figure.given).timestamp()))
        case FigureKind.SPAN:
            return _seconds_shown(figure)
        case FigureKind.SHARE:
            return _percent_shown(figure)
        case FigureKind.LEVEL:
            return _level_shown(figure)


def _said_as_a_kind(name: str, kind: FigureKind | None) -> str:
    return str(kind) if kind is not None else f"{{{name}}}, which cannot be worked with,"


def _worked_out(working: re.Match[str],
                figures: Mapping[str, Figure],
                kinds: Mapping[str, FigureKind],
                day: date | None) -> str | None:
    """A working as the page writes its result, or `None` where it has none.

    From each figure as the model was shown it rather than as it was measured,
    so the result never disagrees with the figures written beside it.
    """
    first, operation, second = working.group(1, 2, 3)

    if (first not in figures or second not in figures
            or _why_it_makes_no_sense(first, operation, second, figures, kinds) is not None):
        return None

    pair = (kind_of(first, figures, kinds), kind_of(second, figures, kinds))

    if pair[0] is None or pair[1] is None:
        return None

    return _WORKINGS[(pair[0], operation, pair[1])](figures[first], figures[second], day)


def _level_shown(level: Figure) -> Decimal:
    """A level as the model was shown it, without the unit it was shown in."""
    shown = _A_LEVEL_SHOWN.match(level.given)

    return Decimal(shown["number"]) if shown is not None else Decimal(level.given)


def _a_difference_of_levels(first: Figure, second: Figure) -> str:
    """One level less another, in their unit - two percentages differing by
    points, as two shares of traffic do."""
    said = said_as_a_level(float(_level_shown(first) - _level_shown(second)))
    shown = _A_LEVEL_SHOWN.match(first.given)
    unit = shown["unit"] if shown is not None else ""

    if unit == _PERCENT_SHOWN:
        return f"{said} percentage points"

    return f"{said}{unit}"


def _percent_shown(share: Figure) -> Decimal:
    """A share as the model was shown it, in percent and to the digit shown."""
    return Decimal(share.given.removesuffix("%"))


def _span_shown(span: Figure) -> timedelta:
    """A span as the model was shown it, read back out of its words."""
    return sum((timedelta(**{f"{unit}s": int(count)})
                for count, unit in _A_COUNT_OF_A_UNIT.findall(span.given)),
               timedelta())


def _seconds_shown(span: Figure) -> Decimal:
    return Decimal(_span_shown(span) // timedelta(seconds=1))


def _how_many_times(ratio: Decimal) -> str:
    """A ratio as a sentence says one, to a tenth."""
    return f"{ratio.quantize(_A_TENTH, rounding=ROUND_HALF_UP)} times"
