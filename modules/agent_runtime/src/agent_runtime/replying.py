"""What a model driving a loop is told before its next turn.

The results of what it asked for, with a postscript riding on the last of them:
news from the thread - people's words, which arrive between two turns and are
read as what came back - and whatever else an agent still sends that way.
Argus's own notice to it - that this is its last turn - is not: it follows as
an entry of its own (`Notice`), so the transcript holds it as Argus speaking
rather than as words in a tool result, where text from outside Argus arrives;
where it reaches the model is the provider's adapter's to say. A turn that
asked for nothing still has to be answered, or the conversation holds two turns
from the model in a row and no thread to continue; the agent says in words of
its own what such a turn is told, and the postscript rides on that.

The results, the postscript and the notice arrive as `within_room` sent them,
never as a bare list and strings: a reply built here has been weighed against
the run's token bound, postscript and notice and all, whichever agent builds it.
Weighed before the postscript rides on, so the postscript is never withheld
with an answer too large to send.
"""

from __future__ import annotations

from agent_runtime.transcript import Ask, Exchange, Notice, ToolResult, ToolResults
from agent_runtime.withholding import Sent


def told_next(sent: Sent, /, *, nothing_asked: str) -> list[Exchange]:
    """What `within_room` sent, with its postscript on the last of it - or,
    where the turn asked for nothing, `nothing_asked` with the postscript on it
    - and then the notice, where there is one."""
    results = sent.results
    notice: list[Exchange] = [Notice(text=sent.notice)] if sent.notice else []

    if not results:
        return [Ask(text=nothing_asked + sent.postscript), *notice]

    last = results[-1]

    return [ToolResults(results=[
        *results[:-1],
        ToolResult(call_id=last.call_id, content=last.content + sent.postscript,
                   failed=last.failed)
    ]), *notice]
