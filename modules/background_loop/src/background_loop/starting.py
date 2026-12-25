"""Waiting, as a process starts, for what it cannot start without.

A process that ended because the database was down for a moment would be
started again, and the number of times it is started again is limited. An outage
would use that up, and leave the process down once the database was back.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

logger = logging.getLogger(__name__)


def once_it_answers[T](ask: Callable[[], T],
                       *,
                       called: str,
                       pause: float,
                       transient: tuple[type[Exception], ...],
                       sleep: Callable[[float], None] = time.sleep) -> T:
    """What `ask` answers, asked again every `pause` seconds for as long as it
    fails with one of `transient`.

    A warning each time, saying what was asked for as `called`. Anything else
    `ask` raises is raised at once: a database that is there and holds no
    schema will hold none a minute later.

    For a process that runs for as long as it can. A job that makes one pass
    and exits is to fail with its one failure, and calls `ask` itself.
    """
    while True:
        try:
            return ask()
        except transient:
            logger.warning("not answered yet", exc_info=True, extra={"waiting_for": called})

        sleep(pause)
