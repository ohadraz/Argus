"""Several loops in one process, which ends with the first of them to end."""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from typing import NoReturn


def side_by_side(*running: Callable[[], NoReturn]) -> NoReturn:
    """Runs each of `running` on a thread of its own, and raises what the first
    to stop raised.

    None of them returns, so one that stops has failed, and the process goes
    down with it rather than living on doing half its work - a process that
    understands and no longer answers says nothing about the questions it
    leaves unanswered. The threads are daemons, so the ones still running do
    not hold the process up as it exits.
    """
    stopped: queue.Queue[BaseException] = queue.Queue()

    def until_it_stops(run: Callable[[], NoReturn]) -> None:
        try:
            run()
        except BaseException as failure:
            stopped.put(failure)

    for run in running:
        threading.Thread(target=until_it_stops, args=(run,), daemon=True).start()

    raise stopped.get()
