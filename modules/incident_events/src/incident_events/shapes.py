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
from incident_events.mitigation import ActionRefused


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


def with_no_record_unread(raw: Stored) -> Stored:
    """A refusal stored before one could be that a record had gone unread. It stands
    as it was written: every reason it could give is one still. The step is for the
    reader of the release before, which cannot read the new ones."""
    return raw


def with_no_metrics_unread(raw: Stored) -> Stored:
    """A refusal stored before one could be that the metrics had gone unread. It stands
    as it was written: every reason it could give is one still. The step is for the
    reader of the release before, which cannot read the new one."""
    return raw


# By the event rather than by the name of its kind, so a step cannot be kept
# under a name no event has.
STEPS_TAKEN: Final[Mapping[type[Event], tuple[Upcaster, ...]]] = {
    RetrievalRequested: (read_whole,),
    LogsRetrieved: (read_whole,),
    RolloutRead: (looked_at, with_none_unavailable, with_none_replaced_alike),
    ActionRefused: (with_no_record_unread, with_no_metrics_unread)
}

# What each kind of event can hold, as one word that changes when that does
# (`argus_testkit.digests`), beside the shape it was written down at. A case compares
# both with the events as they are, so one that comes to hold something new cannot go
# out without its step.
HELD_AT: Final[Mapping[str, tuple[int, str]]] = {
    "alert-acknowledged": (1, "65a640272c58"),
    "agent-invoked": (1, "7406616bc981"),
    "awaiting-recovery": (1, "301505eeff8d"),
    "recovery-checked": (1, "3d6e84de8477"),
    "status-changed": (1, "1435a6bbcfd9"),
    "retrieval-requested": (2, "96fe716b993b"),
    "metrics-retrieved": (1, "2fc12a06d8b3"),
    "logs-retrieved": (2, "dfa5bdb8a9dc"),
    "changes-retrieved": (1, "809c2d171942"),
    "deployment-changes-read": (1, "4945de4fde23"),
    "rollout-read": (4, "8e0da19d6278"),
    "service-register-read": (1, "40a178ded5ec"),
    "channels-unread": (1, "35ede8a66c10"),
    "flag-changes-retrieved": (1, "a6b800117ca5"),
    "placement-recorded": (1, "a3f737680739"),
    "onset-detected": (1, "455f3f83e755"),
    "anchored-on-the-alarm": (1, "45ff7c27091a"),
    "hypothesis-formed": (1, "1e131eb28580"),
    "candidate-selected": (1, "92abd192bbba"),
    "action-refused": (3, "aba9056fc04d"),
    "action-recommended": (1, "18d0f2bb30b1"),
    "alarm-disproven": (1, "ed9955cd5eff"),
    "platform-unavailable": (1, "8973ea529199"),
    "retrieval-unanswered": (1, "4de2959fad69"),
    "result-withheld": (1, "cf3cd5d54ca8"),
    "action-taken": (1, "8e8a18efea5f"),
    "verdict-reached": (1, "58178be466e6"),
    "mitigation-resumed": (1, "9416906d272c"),
    "change-undone": (1, "174e4bffe81d"),
    "fix-attempted": (1, "ba92c325dba9"),
    "postmortem-written": (1, "1a5c9e29142f"),
    "executive-synopsis-written": (1, "04cdcf67498f"),
    "executive-synopsis-withheld": (1, "14070d42125f"),
    "similar-incidents-recalled": (1, "0eded39f2b31"),
    "candidates-reordered": (1, "5f2a1c7229a0"),
    "incident-remembered": (1, "9c8aea0586c9"),
    "remembering-failed": (1, "72df52b61758"),
    "step-run-again": (1, "c2b75b86a5b3"),
    "communication-failed": (1, "b334a27c8ba1"),
    "person-wrote": (1, "4a0b9eabf3f5"),
    "message-understood": (1, "cd45e98343d3"),
    "resolution-offered": (1, "26760d59d52d"),
    "withdrawal-offered": (1, "d49f6d129a5a"),
    "offer-expired": (1, "4bb11d20567c"),
    "lead-weighed": (1, "b43a73be44cc"),
    "question-answered": (1, "efa22f3706a9")
}
