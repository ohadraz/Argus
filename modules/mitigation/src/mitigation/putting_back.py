"""Waiting for a refuted change's put-back to reach the service (spec §7.3).

Until it has, the service is still served under the change just refuted, and whatever
is tried next would be judged on those minutes.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Final, assert_never

from core import Now, Sleep
from core.still_wanted import StillWanted

from mitigation.arriving import HasArrived, NotArrived, when_it_arrived

__all__ = ["why_the_put_back_is_not_in_force"]

logger = logging.getLogger(__name__)

# What a person reading the incident is told, one for each way the wait can end short.
_THE_PLATFORM_STOPPED: Final = (
    "the change did not help and was put back, but the platform stopped applying the "
    "put-back before it reached the service - so nothing tried next could be judged"
)
_SOMETHING_UNDID_IT: Final = (
    "the change did not help and was put back, but the put-back was itself undone before it "
    "reached the service - so nothing tried next could be judged"
)
_THE_TIME_RAN_OUT: Final = (
    "the change did not help and was put back, but the put-back had not reached the "
    "service before the time allowed ran out - so nothing tried next could be judged"
)
_NOBODY_COULD_READ_IT: Final = (
    "the change did not help and was put back, but whether the put-back had reached the "
    "service could not be read before the time allowed ran out - so nothing tried next "
    "could be judged"
)


def why_the_put_back_is_not_in_force(has_arrived: HasArrived,
                                     *,
                                     now: Now,
                                     sleep: Sleep,
                                     still_wanted: StillWanted,
                                     no_longer_than: timedelta) -> str | None:
    """Waits for the put-back, and answers `None` once it is in force - or why it is
    not, in the sentence a person reads.

    `None` too where a person ended the incident meanwhile: nothing is tried next, so
    there is nothing the put-back could spoil, and the walk's own question stops it.
    """
    started_at = now()
    ended = when_it_arrived(has_arrived, now=now, sleep=sleep, still_wanted=still_wanted,
                            started_at=started_at, no_later_than=started_at + no_longer_than)

    if not isinstance(ended, NotArrived) or ended is NotArrived.NOBODY_WANTS_IT:
        return None

    logger.warning("a put-back is not known to be in force", extra={"ended": ended.name})

    match ended:
        case NotArrived.STOPPED:
            return _THE_PLATFORM_STOPPED
        case NotArrived.TAKEN_BACK:
            return _SOMETHING_UNDID_IT
        case NotArrived.RAN_OUT:
            return _THE_TIME_RAN_OUT
        case NotArrived.NOT_READ:
            return _NOBODY_COULD_READ_IT
        case _:
            assert_never(ended)
