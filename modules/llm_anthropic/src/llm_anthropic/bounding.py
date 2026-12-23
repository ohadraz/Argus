"""One attempt at the model, waited for no longer than the agent has.

The SDK's timeouts bound the silence between two reads, not the call: a stream
that keeps sending runs to its end, and one that stalls part way runs on for a
whole timeout more. So the attempt runs in a thread of its own and the agent
waits for it at most the time it has, which no socket can stretch.

When the wait ends first the agent is told it is out of time, and the attempt
is told so too, through the flag it was handed: closing a stream is the
stream's own thread's business, since the transport takes no lock for it, and a
stream that opens only after the wait ended has nobody else to close it.

The thread is a daemon's. An abandoned attempt is one nobody is waiting for,
and a stopping process must not wait for it either - up to Code-Fix's whole
bound.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

from agent_runtime import OutOfTime


def within_the_time[T](attempt: Callable[[threading.Event], T], seconds: float) -> T:
    """What `attempt` returned or raised, once it has ended inside `seconds`.

    `attempt` is handed a flag set when the wait ends first: it looks at it as
    its stream opens and between events, and leaves its stream when it is set.
    Raises `OutOfTime` once the wait is over, having set the flag.
    """
    overrun = threading.Event()
    ended = threading.Event()
    outcome: list[T] = []
    failure: list[BaseException] = []

    def run() -> None:
        try:
            outcome.append(attempt(overrun))
        except BaseException as raised:
            failure.append(raised)
        finally:
            ended.set()

    threading.Thread(target=run, name="model-attempt", daemon=True).start()

    if not ended.wait(max(seconds, 0.0)):
        overrun.set()
        raise OutOfTime(f"the model had not answered within the {seconds:.1f} seconds left")

    if failure:
        raise failure[0]

    return outcome[0]
