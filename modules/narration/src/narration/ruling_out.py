"""What a read of Argus's own rules out by having found none of it."""

from __future__ import annotations

from typing import Final

from evidence_contract import ChangeKind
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
_NONE_OF: Final = {
    frozenset(ChangeKind): NO_CHANGE_OF_ANY_KIND,
    frozenset({ChangeKind.DEPLOY}): NO_DEPLOY,
    frozenset({ChangeKind.FLAG_TOGGLE}): NO_FLAG_CHANGE
}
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
            return _NONE_OF.get(frozenset(ChangeKind) - found, "")
        case FlagChangesRetrieved() if (not event.changes and event.window_start is not None
                                        and event.window_end is not None):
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
