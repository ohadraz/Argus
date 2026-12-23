"""What of a turn's results the model is sent, so the next request stays inside
the run's token bound.

The bound is charged after a turn is paid for, so without this one oversized
answer - a log window of long lines, a whole file - is sent unexamined and
billed in full, past the bound it was meant to respect. Here the results are
weighed before they go: what would not fit is withheld, largest first, and the
model is told only that an answer was too large to send now, never the figure
it was measured against - a bound it could argue with is not a bound.

Only what was read is ever withheld. Argus's own words to the model - an answer
sent back, a weighing, a correction, the notice - and the postscript riding on
the reply are sent whatever their size, so their room is taken first: what they say
is lost if they are withheld, and "ask for less of it" is the wrong thing to say
in their place.

Weighed rather than counted. A request is counted exactly only by asking the
provider, which is a call per turn no recording holds. Assumed instead, since
the provider does not publish its tokenizer: that a token covers at least one
byte of UTF-8, so a text's bytes are at least its tokens' worth and the estimate
never says a result is smaller than it is. That bounds the reply's own text; the few
tokens of framing around each result are not counted, and the dearest output
kept in reserve (`Budget.room_after`) is slack enough to take them.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Final, NamedTuple

from agent_runtime.transcript import ToolResult

# What a withheld result says in its place. No figure: the model is told what
# to do about it, not how much room the run has.
TOO_LARGE_TO_SEND: Final = (
    "this answer was not sent: it is too large to send now. Ask for less of it - "
    "a narrower window, or one file - or answer from what you have."
)


class Sent(NamedTuple):
    """A turn's results as the model is sent them, the calls whose answers were
    withheld in the order the results came, and what was weighed with them:
    the postscript, which rides on the last result, and the notice, which
    follows the results as an entry of its own (`told_next`).

    Named for where each goes, not what it says: what rides on the last result
    is an agent's to fill - the news from the thread, and for an agent whose
    warning has not moved behind an eval, that warning too."""

    results: list[ToolResult]
    withheld: list[str]
    postscript: str
    notice: str


def tokens_at_most(text: str) -> int:
    """No fewer tokens than `text` can take, on the assumption that a token
    covers at least one byte: one per byte of its UTF-8."""
    return len(text.encode("utf-8"))


def within_room(results: Sequence[ToolResult],
                room: int,
                *,
                weighed: Collection[str],
                postscript: str,
                notice: str) -> Sent:
    """`results`, with the largest of those answering the calls in `weighed`
    withheld until the reply, `postscript` and `notice` included, fits in
    `room` tokens.

    `weighed` names the calls that read something. Every other result, the
    postscript and the notice are sent as they are and take their room first: a last
    turn told nothing of being the last does not answer.

    Largest first, because one oversized answer is the case this exists for,
    and withholding it alone keeps every other answer the turn asked for. A
    result no larger than what is said in its place is never withheld, since
    that would make the reply larger - so where even the turn's small answers
    do not fit, every large one is withheld and the rest are sent: a call
    needs a result whatever the room, and the bound ends the run on the turn
    after.
    """
    in_its_place = tokens_at_most(TOO_LARGE_TO_SEND)
    sizes = {result.call_id: tokens_at_most(result.content) for result in results}
    reads = [result for result in results if result.call_id in weighed]
    room_for_the_reads = (room - tokens_at_most(postscript) - tokens_at_most(notice)
                          - sum(sizes[result.call_id] for result in results
                                if result.call_id not in weighed))
    left = sum(sizes[result.call_id] for result in reads)
    withheld: set[str] = set()

    for result in sorted(reads, key=lambda result: sizes[result.call_id], reverse=True):
        if left <= room_for_the_reads or sizes[result.call_id] <= in_its_place:
            break

        withheld.add(result.call_id)
        left -= sizes[result.call_id] - in_its_place

    return Sent(
        results=[ToolResult(call_id=result.call_id, content=TOO_LARGE_TO_SEND, failed=True)
                 if result.call_id in withheld else result
                 for result in results],
        withheld=[result.call_id for result in results if result.call_id in withheld],
        postscript=postscript,
        notice=notice
    )
