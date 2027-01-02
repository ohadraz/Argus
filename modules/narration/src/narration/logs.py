"""One log entry as the service wrote it, read off into the columns a table shows.

The entry itself travels alongside whatever is made of it, because the entry is
the evidence: `when` and `message` are an arrangement for reading and never a
substitute for what came back. An entry announcing no level Argus recognises is
still shown, at no level - the log store belongs to the service, and one it
never labelled is still one Argus read.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Final

from core import to_iso
from evidence_contract import DatedEntry
from pydantic import BaseModel
from wording import said_as_a_list

from narration.clock import a_moment, is_a_moment

# What a log line's level token means, as the Target Service writes them. The
# page distinguishes warnings and errors from the rest; anything it cannot read
# a level from is the rest.
_LEVELS: Final = {"ERROR": "error", "WARN": "warn", "WARNING": "warn", "INFO": "info"}

# How far into what the service said to look for that token, past a time its text
# opens with. A level word appearing later is prose - an entry that mentions an
# error is not one at error level.
_LEVEL_IS_WITHIN_THE_FIRST: Final = 2

_PLAIN: Final = "plain"

# How much of a stamp, 2026-10-11T14:03:09Z, says which minute it is.
_UP_TO_THE_MINUTE: Final = len("2026-10-11T14:03")


class LogLine(BaseModel):
    """One log entry as it was read, split into the columns a table shows.

    `text` is the entry with its time first, level included, because the entry
    is the evidence. `stamp` is that time. `when` and `message` are the same
    entry arranged for reading, never a substitute for it: the page shows the
    arrangement and carries the original with it.
    """

    level: str
    text: str
    stamp: str
    when: str
    message: str

    @property
    def minute(self) -> str:
        """The stamp up to the minute, which a row is linked to by: the granularity a
        finding cites and a reader reads at."""
        return self.stamp[:_UP_TO_THE_MINUTE]


def a_log_line(entry: DatedEntry) -> LogLine:
    """One log entry, read off into the columns a table shows, at the time the
    entry says and whatever its text opens with.

    An entry announcing no level it recognises is still shown, at no level, and
    with its whole text as the message: the log store belongs to the service
    rather than to Argus, and one it never labelled is still one Argus read.
    The original travels alongside whatever is made of it, so what the page
    shows can always be checked against what came back.
    """
    stamp = to_iso(entry.at)
    level = _PLAIN
    words = entry.text.split()
    looked_from = 1 if words and is_a_moment(words[0]) else 0
    looked_until = looked_from + _LEVEL_IS_WITHIN_THE_FIRST

    for index, word in enumerate(words[looked_from:looked_until], start=looked_from):
        found = _LEVELS.get(word.strip(":").upper())

        if found is not None:
            level = found
            words = words[:index] + words[index + 1:]
            break

    return LogLine(
        level=level,
        text=str(entry),
        stamp=stamp,
        when=a_moment(stamp),
        message=" ".join(words)
    )


def what_narrowed_reads_leave_out(texts: Sequence[str]) -> str:
    """What reads narrowed to `texts` cannot say, as a sentence: a line they
    did not return may still have been logged.

    Said once, because the postmortem's brief and the document both say it,
    and must say it alike. `texts` is never empty: with no narrowed read there
    is nothing to say.
    """
    joined = said_as_a_list([f'"{text}"' for text in texts], joined_by="or")

    return (f"Some reads asked only for lines containing {joined}: a line they did not "
            f"return may still have been logged.")


def the_minutes_logged(logs: Iterable[LogLine]) -> list[str]:
    """Every minute the page holds log lines for, so a link lands on a row."""
    return sorted({log.minute for log in logs})
