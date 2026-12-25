"""A person's message as an agent is handed it: whole, or where it is very long,
its start and its end with what is missing between them said.

Argus bounds one nowhere else. A read has its caps and may be withheld when the room
left cannot hold it, but what people write is handed over whatever room is left
- so a log pasted into the thread would be resent whole on every turn. Said
once here, because two agents cutting a message apart would come to hold
different words from one person.

The record keeps every message whole, and so does every page: this is what a
model is handed, never what is stored.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

# The longest message handed over whole, in characters: what the chat platform
# advises one message stay within, so what a person types is whole and what is
# cut was most likely pasted. The platform itself cuts a message off only at
# 40,000. The longest in any recording is 81 (measured 2026-12-25 over the 832
# recorded requests), and fifteen this long are one log read at its cap.
LONGEST_KEPT_WHOLE: Final = 4_000

# How much of each end of a longer one is kept: the two alike, since a person
# writes what they think before what they paste as readily as after it.
KEPT_OF_EACH_END: Final = LONGEST_KEPT_WHOLE // 2


@dataclass(frozen=True, kw_only=True)
class CutMessage:
    """A person's words as an agent is handed them, and what was cut of them.

    `cut` is Argus's own account of it, to end the line the words come under,
    and empty where they are whole. Apart from the words, because a mark inside
    them is one the person could have written.
    """

    words: str
    cut: str = ""


def cut_to_fit(text: str) -> CutMessage:
    """`text` whole where it is no longer than `LONGEST_KEPT_WHOLE`, and
    otherwise its first and last `KEPT_OF_EACH_END` characters, with a mark on a
    line of its own where the rest was."""
    missing = len(text) - LONGEST_KEPT_WHOLE
    if missing <= 0:
        return CutMessage(words=text)

    start, end = text[:KEPT_OF_EACH_END], text[-KEPT_OF_EACH_END:]

    return CutMessage(
        words=f"{start}\n[... {missing:,} characters not shown ...]\n{end}",
        cut=(f", {len(text):,} characters long: only the first {KEPT_OF_EACH_END:,} and "
             f"the last {KEPT_OF_EACH_END:,} are shown, and the {missing:,} between them "
             f"are not")
    )
