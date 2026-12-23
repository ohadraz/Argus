"""The process that watches the event log and keeps the chat up to date.

It does one thing in a loop: look at the log, say what is new, move on. Nothing
calls it and it calls nothing in the walk - the two share a table and no code,
which is what lets an incident be reported by a process that was restarted
halfway through it.

A process of its own rather than a thread inside the worker: a worker walking
an incident is busy for minutes at a time, and a relay sharing that process
would go quiet exactly while an incident was most worth hearing about.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from incident_record import Backlog, Place
from postgres import StoreUnavailable

from communication.relaying import Destination, relay_once

logger = logging.getLogger(__name__)


def watch_forever(backlog: Backlog,
                  place: Place,
                  say: Destination,
                  pause: float,
                  *,
                  sleep: Callable[[float], None] = time.sleep) -> None:
    """Says what is new for as long as the process lives.

    Looks again immediately after saying anything and waits only when it found
    nothing: the pause is the delay between something happening and a person
    hearing about it, and paying it between two lines that were already waiting
    would add it to every one of them.

    A pass the database failed - a deadlock, a restart under the relay - is
    logged and slept off, and the next starts from the place the last one
    kept: from the last line anybody saw, saying at worst one line twice. A
    relay that died of one would leave every incident after it unheard of
    until something restarted it, and in the e2e stack nothing does. A
    warning, because nobody has to act. Only the database failing to answer
    for now (`StoreUnavailable`): anything else is a fault, and ends
    the process where somebody will see it.

    `sleep` is how the pause is spent, injected so that a test can end a loop
    that never returns.
    """
    while True:
        try:
            said = relay_once(backlog, place, say)
        except StoreUnavailable:
            logger.warning("relaying failed", exc_info=True)
            said = False

        if not said:
            sleep(pause)
