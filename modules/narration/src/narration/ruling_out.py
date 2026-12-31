"""What a read of Argus's own rules out by having found none of it."""

from __future__ import annotations

from collections.abc import Collection
from typing import Final

from core.stored import known
from evidence_contract import FLAG_KINDS, ChangeKind
from incident_events import (
    ChangesRetrieved,
    FlagChangesRetrieved,
    IncidentEvent,
    PlacementRecorded,
    RolloutRead,
)

# What a read of Argus's own found none of, as a document leads a rule-out with
# it: the class of change, named by what came back empty. A changes read takes
# in deploys - a release is one - and flag changes together, so its class is
# whichever of the two it found none of.
NO_CHANGE_OF_ANY_KIND: Final = "A deploy, release or flag change on the service"
NO_DEPLOY: Final = "A deploy or release on the service"
NO_FLAG_CHANGE: Final = "A flag change on the service"
# The flag provider's read counts every change but Argus's own, so that is the
# class it rules out - and only over a window it says.
NO_FLAG_CHANGE_BY_ANYONE_ELSE: Final = "A flag change by anyone but Argus"
# A rollout read showing one revision on every replica.
NO_ROLLOUT_UNDER_WAY: Final = "A rollout still under way"
# A placement whose every replica started after the onset: none ran from
# before it, so no restart of them set it off.
NO_RESTART: Final = "A restart of the replicas"


def what_it_rules_out(event: IncidentEvent) -> str:
    """The class of change a read of Argus's own found none of, said as a
    document leads a rule-out with it - or nothing, where the read found what
    it looked for or the event is no such read.

    By what the read found, not by what it was: a changes read that came back
    with the flag that caused the incident rules out a deploy, and said as
    ruling out "a deploy, release or flag change" it would rule out the cause.
    A verdict is never one - a revert judged refuted that never reached the
    service left its flag the cause.
    """
    match event:
        case ChangesRetrieved():
            found = {change.kind for change in event.changes}
            return _no_change_among(found)
        case FlagChangesRetrieved() if (not event.changes
                                        and known(event.window_start) is not None
                                        and known(event.window_end) is not None):
            return NO_FLAG_CHANGE_BY_ANYONE_ELSE
        case RolloutRead() if event.account.progress.has_converged:
            return NO_ROLLOUT_UNDER_WAY
        case PlacementRecorded() if (event.placement.pods
                                     and not event.placement.against_the_alarm
                                     and len(event.placement.started_after_the_onset())
                                     == len(event.placement.pods)):
            return NO_RESTART
        case _:
            return ""


def _no_change_among(found: Collection[ChangeKind]) -> str:
    """The class of change that `found`, the kinds a changes read came back with, holds
    none of - a flag's switch and a change to who gets it being one class - or nothing
    where it holds of both."""
    if not found:
        return NO_CHANGE_OF_ANY_KIND

    if ChangeKind.DEPLOY not in found:
        return NO_DEPLOY

    return NO_FLAG_CHANGE if FLAG_KINDS.isdisjoint(found) else ""
