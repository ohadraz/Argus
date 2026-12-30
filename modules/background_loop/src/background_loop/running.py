"""Several loops in one process, which ends with the first of them to end."""

from __future__ import annotations

import threading
from collections.abc import Callable
from queue import SimpleQueue
from typing import NoReturn

from background_loop.listening import the_first_put_on


def side_by_side(*running: Callable[[], NoReturn]) -> NoReturn:
    """Runs each of `running` on a thread of its own, and raises what the first
    to stop raised.

    None of them returns, so one that stops has failed, and the process goes
    down with it rather than living on doing half its work - a process that
    understands and no longer answers says nothing about the questions it
    leaves unanswered. The threads are daemons, so the ones still running do
    not hold the process up as it exits.

    A signal sent to the process is answered meanwhile, where this is called on the
    main thread, as a process's `main` calls it.
    """
    stopped: SimpleQueue[BaseException] = SimpleQueue()

    def until_it_stops(run: Callable[[], NoReturn]) -> None:
        try:
            run()
        except BaseException as failure:
            stopped.put(failure)

    for run in running:
        threading.Thread(target=until_it_stops, args=(run,), daemon=True).start()

    raise the_first_put_on(stopped)
