"""Waiting on a process's main thread, where a signal is still answered.

A signal is answered on that thread alone, and between two steps of its own. A wait
with no end is one step: on Windows nothing ends it but what it waits for, so a
process told to stop would hear nothing until it was killed.
"""

from __future__ import annotations

from queue import Empty, SimpleQueue
from typing import Final

# How often, in seconds, the main thread comes back from waiting to let a signal be
# answered.
_LISTENS_EVERY: Final = 0.1


def the_first_put_on[T](queue: SimpleQueue[T]) -> T:
    """What is next put on `queue`, waited for as long as it takes, with every signal
    answered meanwhile."""
    while True:
        try:
            return queue.get(timeout=_LISTENS_EVERY)
        except Empty:
            continue
