"""The steps an event stored by an older release is brought up through, by the
event that took them (`core.stored`).

Internal to `incident_events`. Every other kind of event is at its first shape,
and `stream`, which knows them all, says so of each (`EVENT_SHAPES`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from core.stored import Stored, Upcaster

from incident_events.event import Event
from incident_events.investigation import LogsRetrieved, RetrievalRequested, RolloutRead


def read_whole(raw: Stored) -> Stored:
    """A log request or read stored before reads could be narrowed: every one
    of them was a read of the whole window. Anything but a mapping is passed
    on as it stands, for the model it is read as to refuse."""
    if not isinstance(raw, dict):
        return raw

    return {**raw, "containing": None}


def looked_at(raw: Stored) -> Stored:
    """A rollout read stored before one could say the platform had yet to look at
    the latest change. It stands as it was written: saying nothing of that is how
    a rollout the platform has looked at is written still."""
    return raw


def with_none_unavailable(raw: Stored) -> Stored:
    """A rollout read stored before one could say how many replicas were not
    available. It stands as it was written: saying nothing of that is how a rollout
    with none unavailable is written still."""
    return raw


def with_none_replaced_alike(raw: Stored) -> Stored:
    """A rollout read stored before one could say how many replicas were replaced by
    ones alike. It stands as it was written: saying nothing of that is how a rollout
    of another revision is written still."""
    return raw


# By the event rather than by the name of its kind, so a step cannot be kept
# under a name no event has.
STEPS_TAKEN: Final[Mapping[type[Event], tuple[Upcaster, ...]]] = {
    RetrievalRequested: (read_whole,),
    LogsRetrieved: (read_whole,),
    RolloutRead: (looked_at, with_none_unavailable, with_none_replaced_alike)
}
