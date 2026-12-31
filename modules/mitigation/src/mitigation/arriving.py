"""Waiting for a change to reach the service: the looks, and what ends them.

A change made and a change put back are waited for alike, and each caller says what
the ending means for it - `watching.py` for the change an attempt is judging,
`putting_back.py` for a refuted one put back. What a look answers (`Arrival`), and what
is asked for one (`HasArrived`), are here too; which one a kind of action waits for is
`kinds.py`'s to say.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from enum import Enum, StrEnum, auto
from typing import Final, Protocol

from core import Now, Sleep
from core.still_wanted import StillWanted
from mitigation_contract import Action, UndoDescriptor

__all__ = [
    "Arrival",
    "ArrivalFor",
    "HasArrived",
    "NotArrived",
    "PutBackArrivalFor",
    "an_action_in_force_at_once",
    "when_it_arrived"
]

logger = logging.getLogger(__name__)


class Arrival(StrEnum):
    """Whether the change an action made has taken effect on the service yet.

    `ARRIVED` says the change is in force and the minutes from here describe it.
    `STILL_ARRIVING` says the platform is working on it, so the minutes so far
    describe the code being replaced and judging them would judge the wrong
    deployment. `WILL_NOT_ARRIVE` says the platform has stopped - a rolling update
    it is holding, or a Deployment it reports failed - and `TAKEN_BACK` that
    something else wrote over the change before it was in force, as an autoscaler
    does with a count above its ceiling. Nothing changes by waiting longer on either.

    Those two are what ends the wait before the time it is given. A rollout
    stopped part way never converges, so a loop holding only "arrived or not"
    would spend the whole of that time to say what the platform said at the
    start. A failed Deployment ends the wait for any change made; a pause ends only
    one for pods to be replaced - a rollback's, a restart's, a pin's to a card -
    because the platform goes on scaling a paused Deployment.

    Whether the platform has looked at the change yet is asked first, because until
    it has, everything else it reports is of the rollout before. Then the counts: a
    rollout stopped *after* it finished has arrived, and neither state says anything
    about a change already in force on every replica. Both are states the platform
    reports, not lengths of time somebody judged, which is why they can be read here
    at all - spec §16 keeps the "has this taken too long" judgement away from the
    channel precisely because a replica count and a timestamp cannot support it.

    Not every action has anything to wait for: each kind that has nothing says why on
    its `arrival` (`kinds.py`). Those arrive on acknowledgement, and
    `an_action_in_force_at_once` is what says so.
    """

    ARRIVED = "arrived"
    STILL_ARRIVING = "still-arriving"
    WILL_NOT_ARRIVE = "will-not-arrive"
    TAKEN_BACK = "taken-back"


class HasArrived(Protocol):
    """What the wait needs from whatever can say the change took effect.

    A `Protocol` rather than a `Callable` alias for the reason the other seams
    here are: a test stands one in, and a named port says what it is standing in
    for. Nothing is passed - which change is being waited on was decided when the
    action was performed, and a port that took the action again would let the two
    disagree about what is being waited for.
    """

    def __call__(self) -> Arrival: ...


def an_action_in_force_at_once() -> Arrival:
    """The arrival of a change that is in force as soon as it is acknowledged.

    Each kind of action that is one says why on its `arrival` (`kinds.py`), for a
    reason of its own that comes to the same thing. A flag is of this kind only where
    `mitigation_flag_in_force_after_seconds` is nothing, which it is unless a
    deployment says otherwise.

    Named rather than written as a lambda at each call site, because "this action
    has nothing to wait for" is a claim about the action and deserves somewhere a
    reader can find the argument for it.
    """
    return Arrival.ARRIVED


class ArrivalFor(Protocol):
    """Which arrival a given action has to wait for, handed what its write left behind.

    A seam of its own because the choice depends on the action and the binding
    does not: a walk binds this once over its read tier, and the kind is only
    known when an action is taken.
    """

    def __call__(self, action: Action, left_behind: UndoDescriptor | None, /) -> HasArrived: ...


class PutBackArrivalFor(Protocol):
    """Which arrival the put-back of a given change has to wait for.

    `ArrivalFor`'s seam, asked with what put the change back rather than with the action
    that made it: that is what a walk resumed on a settled claim still holds.
    """

    def __call__(self, descriptor: UndoDescriptor, /) -> HasArrived: ...


# How often the platform is asked again while a change is on its way. A rollout takes
# minutes, so a tighter interval learns nothing sooner that anybody would act on.
_BETWEEN_LOOKS: Final = timedelta(seconds=10)


class NotArrived(Enum):
    """Why the looks ended with the change not known to be in force.

    `STOPPED` is the platform saying it will not apply it, `TAKEN_BACK` something else
    having written over it, `RAN_OUT` a change still arriving when the time allowed
    passed, `NOT_READ` a last look then that nobody answered, and `NOBODY_WANTS_IT` a
    person having ended the incident.
    """

    STOPPED = auto()
    TAKEN_BACK = auto()
    RAN_OUT = auto()
    NOT_READ = auto()
    NOBODY_WANTS_IT = auto()


def when_it_arrived(has_arrived: HasArrived,
                    *,
                    now: Now,
                    sleep: Sleep,
                    still_wanted: StillWanted,
                    started_at: datetime,
                    no_later_than: datetime) -> datetime | NotArrived:
    """The moment the change was in force, or why that is not known.

    A look at once, then one every ten seconds. The moment answered is the one its look
    was made at, and the first look's is `started_at` rather than a second reading of
    the clock: a change in force on the first ask was in force when it was made, so
    reading the clock again would date it later than it happened.

    The platform saying it has stopped is what ends this before `no_later_than`, and a
    change taken back is the other. A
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

        if arrival is Arrival.TAKEN_BACK:
            return NotArrived.TAKEN_BACK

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
