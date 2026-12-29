"""Waiting for a change to reach the service: the looks, and what ends them.

A change made and a change put back are waited for alike, and each caller says what
the ending means for it - `watching.py` for the change an attempt is judging,
`putting_back.py` for a refuted one put back.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from enum import Enum, auto
from typing import Final

from core.still_wanted import StillWanted

from mitigation.tools import Arrival, Clock, HasArrived, Sleeper

__all__ = ["NotArrived", "when_it_arrived"]

logger = logging.getLogger(__name__)

# How often the platform is asked again while a change is on its way. A rollout takes
# minutes, so a tighter interval learns nothing sooner that anybody would act on.
_BETWEEN_LOOKS: Final = timedelta(seconds=10)


class NotArrived(Enum):
    """Why the looks ended with the change not known to be in force.

    `STOPPED` is the platform saying it will not apply it, `RAN_OUT` a change still
    arriving when the time allowed passed, `NOT_READ` a last look then that nobody
    answered, and `NOBODY_WANTS_IT` a person having ended the incident.
    """

    STOPPED = auto()
    RAN_OUT = auto()
    NOT_READ = auto()
    NOBODY_WANTS_IT = auto()


def when_it_arrived(has_arrived: HasArrived,
                    *,
                    now: Clock,
                    sleep: Sleeper,
                    still_wanted: StillWanted,
                    started_at: datetime,
                    no_later_than: datetime) -> datetime | NotArrived:
    """The moment the change was in force, or why that is not known.

    A look at once, then one every ten seconds. The moment answered is the one its look
    was made at, and the first look's is `started_at` rather than a second reading of
    the clock: a change in force on the first ask was in force when it was made, so
    reading the clock again would date it later than it happened.

    The platform saying it has stopped is what ends this before `no_later_than`. A
    rollout stopped part way satisfies no count and never will, so a loop that only
    asked "arrived yet" would spend all the time it is given to say what the platform
    said at the start. A rollout stopped after it finished is an arrival like any other.

    A read of the platform that fails costs its look and nothing more: raised, it would
    end the walk over a question nobody could answer.

    The bound is asked before the sleep, so that a wait whose time has run out does not
    buy another interval, and whether anybody still wants it after the bound.
    """
    moment = started_at

    while True:
        arrival = _asked(has_arrived)

        if arrival is Arrival.ARRIVED:
            return moment

        if arrival is Arrival.WILL_NOT_ARRIVE:
            return NotArrived.STOPPED

        if moment >= no_later_than:
            return NotArrived.NOT_READ if arrival is None else NotArrived.RAN_OUT

        if not still_wanted():
            return NotArrived.NOBODY_WANTS_IT

        sleep(_BETWEEN_LOOKS.total_seconds())
        moment = now()


def _asked(has_arrived: HasArrived) -> Arrival | None:
    """One look, or `None` where nobody could answer it."""
    try:
        return has_arrived()
    except Exception:
        logger.warning("arrival could not be read", exc_info=True)

        return None
