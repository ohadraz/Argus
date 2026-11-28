"""What an on-call platform holds before anybody asks it anything.

The seed both adapters in the port's suite are built from: the double reads it
directly, and the suite stages it on the PagerDuty stand-in through its control
seam. Every value is frozen and every collection a tuple, so a seed is the same
seed whoever holds it and however many platforms are built from it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Responder:
    """Somebody who can take an incident: the platform's id for them, and the
    title it holds for them - `None` where it holds none. Held on the person
    rather than on each acknowledgement, as a platform holds it, so one person
    is called one thing however many incidents they took."""

    id: str
    job_title: str | None


@dataclass(frozen=True)
class HeldAcknowledgement:
    """One person taking an incident: when, and who."""

    at: datetime
    responder_id: str


@dataclass(frozen=True)
class HeldIncident:
    """One of the platform's incidents, as it holds it.

    `ended_at` is `None` for one still open. `keys` are what its senders
    stamped on it, which is what it is found by. `acknowledgements` are each
    person taking it. `resolution_note` is what the person who resolved it
    wrote, `None` where they wrote nothing.
    """

    id: str
    began_at: datetime
    ended_at: datetime | None = None
    keys: tuple[str, ...] = ()
    acknowledgements: tuple[HeldAcknowledgement, ...] = ()
    resolution_note: str | None = None


@dataclass(frozen=True)
class OnCallState:
    """Everything the platform holds: its name as people know it, its
    incidents - each under an id of its own - and the people who take them."""

    name: str
    incidents: tuple[HeldIncident, ...] = ()
    responders: tuple[Responder, ...] = ()
