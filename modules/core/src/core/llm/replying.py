"""What a model driving a loop is told before its next turn.

The results of what it asked for, with anything due riding on the last of them
- news from the thread, a warning that this is its last turn - since that is
the condition the whole reply is to be read under, not a thing apart. A turn
that asked for nothing still has to be answered, or the conversation holds two
turns from the model in a row and no thread to continue; the agent says in
words of its own what such a turn is told, and the postscript rides on that.

The results and the postscript arrive as `within_room` sent them, never as a
bare list and a string: a reply built here has been weighed against the run's
token bound, postscript and all, whichever agent builds it. Weighed before the
postscript rides on, so the postscript is never withheld with an answer too
large to send.
"""

from __future__ import annotations

from core.llm.withholding import Sent
from core.models.transcript import Ask, Exchange, ToolResult, ToolResults


def told_next(sent: Sent, /, *, nothing_asked: str) -> Exchange:
    """What `within_room` sent, with its postscript on the last of it - or,
    where the turn asked for nothing, `nothing_asked` with the postscript on
    it."""
    results = sent.results

    if not results:
        return Ask(text=nothing_asked + sent.postscript)

    last = results[-1]

    return ToolResults(results=[
        *results[:-1],
        ToolResult(call_id=last.call_id, content=last.content + sent.postscript,
                   failed=last.failed)
    ])
