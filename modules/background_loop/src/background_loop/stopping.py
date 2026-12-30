"""A loop whose process may be told to stop in the middle of a pass.

A signal is answered on the interpreter's main thread alone, and only between two
steps of its own: one that waits for a model's answer hears nothing until the answer
comes, on Windows at least. So the loop runs on a thread of its own here, and the main
one does nothing but listen.
"""

from __future__ import annotations

import signal
import threading
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from queue import SimpleQueue
from types import FrameType
from typing import NoReturn

from background_loop.listening import the_first_put_on


def run_until_told_to_stop(run: Callable[[], NoReturn],
                           *,
                           told_by: Sequence[signal.Signals],
                           before_it_ends: Callable[[], None]) -> None:
    """Runs `run` until the process is sent one of `told_by`, then calls
    `before_it_ends` and returns, `run` still going. Raises what `run` raised,
    where it ends first.

    `run` is not stopped: it may be waiting for an answer that takes minutes, and
    nothing can be thrown into it. The caller ends the process, at once, and not by
    returning from its `main`: closing what `run` still uses would have it fail as
    though something had gone wrong.

    A second signal while `before_it_ends` works is answered by nothing. Whatever
    answered `told_by` before answers it again once this returns or raises.

    Called on the main thread, the only one a signal can be answered on. The thread
    `run` is given is a daemon, so it does not hold the process up as it ends.
    """
    # What `run` raised, or `None` for a signal.
    heard: SimpleQueue[BaseException | None] = SimpleQueue()

    def until_it_ends() -> None:
        try:
            run()
        except BaseException as failure:
            heard.put(failure)

    with _answered_by(told_by, lambda: heard.put(None)):
        threading.Thread(target=until_it_ends, name="run", daemon=True).start()
        failure = the_first_put_on(heard)

        if failure is not None:
            raise failure

        before_it_ends()


@contextmanager
def _answered_by(told_by: Sequence[signal.Signals],
                 answer: Callable[[], None]) -> Generator[None]:
    """`answer` called for each of `told_by` while the block runs, and what answered
    each before put back after.

    `answer` runs between two steps of the main thread, whatever locks that thread
    holds, so it may take none: `SimpleQueue.put` is the one way of handing something
    over that is safe there."""
    def answering(_signal_number: int, _frame: FrameType | None) -> None:
        answer()

    before = {told: signal.signal(told, answering) for told in told_by}

    try:
        yield
    finally:
        for told, answered in before.items():
            # `None` is a handler installed by something other than Python, which
            # cannot be put back from here.
            signal.signal(told, signal.SIG_DFL if answered is None else answered)
