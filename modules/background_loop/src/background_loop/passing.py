"""One pass after another, for as long as the process lives.

Two kinds of failure end a pass. A transient one - a database restarting, a
store out of reach - is nobody's fault here: it is slept off for as long as it
lasts, since the work the pass did not do is still there for the next. Anything
else is a fault, and may still be of one moment, so it is tried a few times more
and then ends the process, where somebody will see it.

Which failures are transient is the caller's to say, because only it knows what
its pass reaches.

The loop holds nothing for a pass and knows of no connection, so a pass takes
its own. Handed one that was held round the loop, a pass would fail as the
database's driver says it and not as the store does: an outage would be counted
as a fault, and a run taken back would be tried again instead of stopping.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Final, NoReturn

logger = logging.getLogger(__name__)

# How many passes in a row may fail of something nobody named as transient before
# the process ends. In passes and not in time: a pass that walks an incident
# takes minutes and one that finds nothing takes none, and each is one try.
TRIES: Final = 5


def pass_forever(pass_once: Callable[[], bool],
                 *,
                 called: str,
                 pause: float,
                 transient: tuple[type[Exception], ...],
                 sleep: Callable[[float], None] = time.sleep) -> NoReturn:
    """Makes passes until one fails for good, and raises what it failed with.

    `pass_once` answers whether to look again at once. A pass that did
    something usually says yes, so that a backlog is not made to wait `pause`
    seconds between two things already waiting; one that found nothing says no.

    A failure in `transient` is a warning, slept off, however many come in a
    row. It is no try: it neither counts nor clears the count. Any other
    failure is an error, saying which try it was, and is slept off as well
    until `TRIES` passes have failed so with none completed between them. The
    last is raised as it came.

    `transient` has no default, so that a caller which forgot to say is told so
    by its types. It takes no `BaseException`: a run taken back, an interrupt
    and an exit go by here with nothing logged and nothing slept.

    `called` says which loop a line is about, since one process may run two.
    `sleep` is how the pause is spent, injected so that a test can end a loop
    that never returns.
    """
    failed = 0

    while True:
        again = False

        try:
            again = pass_once()
            failed = 0
        except transient:
            logger.warning("pass failed for now", exc_info=True, extra={"loop": called})
        except Exception:
            failed += 1
            logger.exception("pass failed", extra={"loop": called,
                                                   "consecutive_failures": failed,
                                                   "max_failures": TRIES})

            if failed == TRIES:
                raise

        if not again:
            sleep(pause)
