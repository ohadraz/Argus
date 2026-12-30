"""The database, waited for by a process that cannot start without it."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Final

from background_loop import once_it_answers
from core import Sleep
from postgres import StoreUnavailable

# How long a server waits between two asks, in seconds. One that makes one pass
# after another has a pause of its own, and waits that.
BETWEEN_ASKS: Final = 5.0


def once_the_database_answers[T](ask: Callable[[], T],
                                 *,
                                 pause: float,
                                 called: str = "opening the database",
                                 sleep: Sleep = time.sleep) -> T:
    """What `ask` answers of the database - a pool opened over it, or nothing but
    that its schema is there - asked again every `pause` seconds while the database
    is out of reach.

    Nothing else is waited for: a database with no schema ends the process as it
    starts. `called` says on the log what is waited for, where it is not a process's
    one pool.
    """
    return once_it_answers(ask, called=called, pause=pause, transient=(StoreUnavailable,),
                           sleep=sleep)
