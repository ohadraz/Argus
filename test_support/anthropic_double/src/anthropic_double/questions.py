"""Whether a recorded answer was given to the question now asked, and which
parts of it differ where it was not.

Public, rather than inside the server, because two readers apply it: the
double, as it serves an answer, and `scripts/check_question_matching.py`, which
applies the mask of today to the questions a replay's report carries - so a
mask change is read against the questions an earlier run asked, not only
against the next run's.

Two parts, compared two ways, because a replay never asks exactly the question
its recording answered. The brief carries the run's own instants, incident id
and measured figures, so a run that changed nothing still asks with different
numbers in it - and a comparison that counted those would report every
recording stale on every run.

So everything but the conversation - the instructions, the tools, the model,
its budget and its effort - is compared exactly: those differ only where the
code changed. Every field rather than a list of them, so a field the adapter
starts sending tomorrow shows as a difference instead of passing unread; only
what says how a question travels, and cannot change its answer, is left out.

The conversation is compared through `masked`: what is left is the wording of
the brief and which lines it holds, which differ where a sentence changed or
the run took a different branch - and either is a different question.
"""

from __future__ import annotations

import json
import re
from typing import Any, Final

# The field of a Messages API request that holds the conversation.
THE_CONVERSATION: Final = "messages"

# The fields that say how a question travels and cannot change its answer:
# streamed or not, and where the cache breakpoints sit.
HOW_IT_TRAVELS: Final = frozenset({"stream", "cache_control"})

# The two parts a question can differ by, as `the_parts_that_differ` names them.
INSTRUCTIONS: Final = "instructions"
CONVERSATION: Final = "conversation"

# What a run writes into a question differently every time it runs, masked out
# of the conversation before it is compared: an id - a uuid, whose groups can be
# all letters, or a run of hex long enough to be a commit - and any number, which
# takes an instant, a measured figure, a count and a port with it. A number with
# decimals is one number: a figure said "12%" by one run and "12.5%" by the next
# is the same figure measured twice, and masking its digits alone would leave
# the point behind to tell them apart.
_RUN_SPECIFIC: Final = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"|\b[0-9a-f]{7,40}\b(?!\.\d)"
    r"|\d+(?:\.\d+)?"
)

# A span of time, masked whole before its digits are: which units it names, and
# whether each is said in the singular, are run timing as much as its digits are
# - a span landing on a whole minute drops its seconds, one landing on a single
# second says "second", and one under a second says neither.
_A_SPAN: Final = re.compile(
    r"\b\d+ (?:day|hour|minute|second)s?(?: \d+ (?:day|hour|minute|second)s?)*\b"
    r"|\bless than a second\b"
)

# A day as a reader says one - "Oct 16" - masked whole before its digits are:
# the shift follows the day a replay runs, so its month moves as its digits
# do. Only beside a day number, so "May" as a word is still compared.
_A_DAY: Final = re.compile(
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{1,2}\b"
)

# A run of rows that are nothing but masked figures - a metrics table, one
# minute a line - said as one row, after the digits are masked. How many
# minutes a read covers is run timing too: a walk reading one minute later
# than its recording holds one more row, and the question is the same one.
# Matched in the dumped text, where a line ends in an escaped newline, and
# only from a line's start: a line that merely ends in figures is not a row.
_A_RUN_OF_ROWS: Final = re.compile(r"(?<=\\n)(?:[-.,:TZ ]*#[-#.,:TZ ]*\\n)+")

# A figure's tag, as a brief writes one beside the figure it names -
# "{T1.2}" - once its digits are masked.
_A_TAG: Final = r"\{[^{}\\]*\}"

# A span whose figures carry their tags - "# {T#} minutes # {T#} seconds" -
# masked whole, as `_A_SPAN` masks one without: the tag sits between a number
# and its unit, where `_A_SPAN` cannot see past it. Only the tag inside a span
# goes with it; every other tag is compared, so a figure renamed or offered in
# another's place still shows.
_A_TAGGED_SPAN: Final = re.compile(
    rf"# (?:{_A_TAG} )?(?:day|hour|minute|second)s?"
    rf"(?: # (?:{_A_TAG} )?(?:day|hour|minute|second)s?)*"
)

# A time of day, said "#:#" on a whole minute and "#:#:#" otherwise, with the
# masked day before it where it has one: which of the two shapes a time takes
# is run timing. Never a part of an instant written whole ("#-#-#T#:#:#Z"),
# which `_RUN_SPECIFIC` has already masked to figures alike on every run.
_A_TIME_OF_DAY: Final = re.compile(r"(?:(?<=[ (\[])# )?(?<![#\-T:])#:#(?::#)?(?![:#Z])")

# What a span and a time of day are each masked to. Spelled so no brief writes
# either once its digits are masked, so a line carrying the time's token is a
# line carrying a time of day.
_SPAN_TOKEN: Final = "#:span"
_TIME_TOKEN: Final = "#:time-of-day"

# A string of the dumped conversation, escapes and all.
_A_TEXT: Final = re.compile(r'"((?:[^"\\]|\\.)*)"')

# A line break as the dumped conversation writes one.
_A_LINE_BREAK: Final = "\\n"


def the_parts_that_differ(recorded: dict[str, Any], asked: dict[str, Any]) -> list[str]:
    """Each part of the question `recorded` answered that differs from the
    question now `asked` - `INSTRUCTIONS`, `CONVERSATION`, both in that order,
    or none.

    Every part is looked at whatever the one before it found, so a recording
    stale by both is said to be stale by both.
    """
    def all_but_the_conversation(body: dict[str, Any]) -> dict[str, Any]:
        return {field: value for field, value in body.items()
                if field != THE_CONVERSATION and field not in HOW_IT_TRAVELS}

    parts = []

    if all_but_the_conversation(recorded) != all_but_the_conversation(asked):
        parts.append(INSTRUCTIONS)

    if masked(recorded.get(THE_CONVERSATION)) != masked(asked.get(THE_CONVERSATION)):
        parts.append(CONVERSATION)

    return parts


def masked(conversation: Any) -> str:
    """A conversation as one canonical text, with everything a run writes
    differently each time masked out: its ids and figures, its days, its spans
    and times of day said whichever way the run's timing said them, and the
    order of consecutive rows that each carry a time of day.

    The order of rows is masked only within a run of consecutive lines of one
    text that each carry a time of day: rows ordered by when they happened and
    then by rank swap where two share a minute. A line anywhere else keeps its
    place, so a line moved within a text or from one text to another still
    shows.
    """
    said = json.dumps(conversation, sort_keys=True)
    said = _RUN_SPECIFIC.sub("#", _A_SPAN.sub("#", _A_DAY.sub("#", said)))
    said = _A_RUN_OF_ROWS.sub(r"#\\n", said)
    said = _A_TAGGED_SPAN.sub(_SPAN_TOKEN, said)
    said = _A_TIME_OF_DAY.sub(_TIME_TOKEN, said)
    return _A_TEXT.sub(lambda text: f'"{_timed_runs_sorted(text.group(1))}"', said)


def _timed_runs_sorted(text: str) -> str:
    """`text` with each run of consecutive lines carrying a time of day sorted,
    and every other line where it was."""
    lines: list[str] = []
    run: list[str] = []

    for line in text.split(_A_LINE_BREAK):
        if _TIME_TOKEN in line:
            run.append(line)
            continue

        lines.extend(sorted(run))
        run = []
        lines.append(line)

    lines.extend(sorted(run))
    return _A_LINE_BREAK.join(lines)
