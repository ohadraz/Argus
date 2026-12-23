"""When an action was taken, as every reader of an incident says it.

Beside the lines it is read off, because two readers say it - the postmortem
and the incident's pages - and what both install is the events. Said by each
in its own way, the page dates an action by its row and the postmortem by its
announcement, and the one action stands in two different seconds.

Internal to `incident_events`, which re-exports what a caller outside the
package names.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from mitigation_contract import TakenAction

from incident_events.mitigation import ActionTaken, VerdictReached
from incident_events.stream import IncidentEvent


def when_it_was_taken(taken_action: TakenAction, account: Sequence[IncidentEvent]) -> datetime:
    """The moment the incident's account says the action was taken, or its
    row's where the account says nothing of it.

    The announcement rather than the row, because the row is a claim written
    before anything happens - before even the agent taking the action is called
    in - and dated by it the action comes before the agent that took it. The
    last announcement, where an account holds more than one.

    An attempt that ended before its write is announced by nothing - the
    announcement is made only once a change is - so its verdict saying it was
    not performed is the line that dates it. Never a performed action's
    verdict, which comes once the service has been watched, minutes after the
    change. The row stands for an action an older walk never announced.
    """
    def for_it(hypothesis_id: str | None) -> bool:
        return hypothesis_id is not None and hypothesis_id == taken_action.hypothesis_id

    announced = [event.at for event in account
                 if isinstance(event, ActionTaken) and for_it(event.hypothesis_id)]
    not_performed = [event.at for event in account
                     if isinstance(event, VerdictReached) and not event.performed
                     and for_it(event.hypothesis_id)]

    return (announced or not_performed or [taken_action.taken_at])[-1]
