"""What every event carries, whatever it is about.

The base is internal to `incident_events`: each context's events are built on it, and a
caller names the events, never the base. What is offered is the word a kind of event is
stored under (`stored_kind_of`).
"""

from __future__ import annotations

from datetime import datetime

from core import UuidStr, new_id, utc_now
from pydantic import BaseModel, Field


class Event(BaseModel):
    """What every event carries, whatever it is about.

    `at` is the moment of the thing that happened, because a narration ordered
    by when rows reached the database is a narration of the database's day
    rather than the incident's. Taken here by default, which is that moment for
    everything Argus does itself; an event reporting something another party
    stamped - a message, written when its platform says - is handed that
    moment instead.
    """

    id: UuidStr = Field(default_factory=new_id)
    incident_id: UuidStr
    at: datetime = Field(default_factory=utc_now)


def stored_kind_of(event: type[Event]) -> str:
    """The word an event's kind is stored under, which is what a stored row is read
    back by: "action-taken" of `ActionTaken`.

    Read off the type, so that whoever tells one kind of line from another names the
    event and never spells its word. Raises `KeyError` for a type that has none - the
    base, which nothing is stored as.
    """
    return str(event.model_fields["kind"].default)
