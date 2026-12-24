"""Every write the walk makes to the incident record.

Moving the incident, the candidates it forms and what came of each, the fix
Code-Fix claimed, what an interrupted step will say again taken back, the
write-ups, what the Investigator made of a lead, and what putting a change back did. The action
claimed for a candidate, and how far it got, is the attempt's to write
(`attempt_ledger`).

On a unit of work its caller holds and commits, and nothing else: each of these
is written in it with the line that accounts for it, published beside it in
the same unit - so the caller opens the unit, writes here, publishes, and
commits once. A role that committed for itself would split the decision from
its account.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from conversation_contract import Weighing
from core.models import IncidentStatus, Reference
from fix_contract import ClaimedFix
from investigation_contract import Hypothesis
from mitigation_contract import Undone
from postgres import UnitOfWork
from postgres.driver import driver_of
from postmortem_contract import ExecutiveSynopsisDocument, PostmortemDocument

from incident_record.repository import (
    conversation,
    events,
    fix_claims,
    hypotheses,
    incidents,
    postmortems,
    synopses,
    taken_actions,
)


class TheWalksWrites(Protocol):
    """The walk's writes to the incident record."""

    def walk_in_shape(self, incident_id: str, shape: int, /) -> int:
        """Marks the incident as walked by a release that saves a walk's state
        in `shape`, and answers the newest shape it has been walked in."""
        ...

    def transition(self, incident_id: str, to_status: IncidentStatus, /, *,
                   at: datetime) -> bool:
        """Moves the incident, where no person's ending stands in the way, and
        says whether it moved."""
        ...

    def hypothesis(self, hypothesis: Hypothesis, /) -> None:
        """Writes a candidate the Investigator formed."""
        ...

    def outcome(self, hypothesis_id: str, /, *, tested: bool, result: str) -> None:
        """Fills in what the walk found out about a candidate it reached."""
        ...

    def take_back_step(self, incident_id: str, step: int, /) -> int:
        """Takes back the lines one step of the walk will say again and every
        candidate it formed, and answers how many rows it had written, kept or
        not."""
        ...

    def record_undone(self, action_id: str, undone: Undone, /, *,
                      reconciliation_put_back: bool | None) -> None:
        """Records what putting an action's change back did, and whether it
        left the reconciliation Argus suspended as Argus found it - `None`
        where nobody could say."""
        ...

    def claim_fix(self, incident_id: str, fix: ClaimedFix, /, *,
                  at: datetime) -> ClaimedFix:
        """Claims the fix Code-Fix is about to write, where the incident has
        none claimed, and answers the claim that stands."""
        ...

    def postmortem(self, incident_id: str, document: PostmortemDocument, /, *,
                   at: datetime) -> None:
        """Stores the incident's write-up, replacing any it had."""
        ...

    def synopsis(self, incident_id: str, synopsis: ExecutiveSynopsisDocument, /, *,
                 at: datetime) -> None:
        """Stores the incident's executive synopsis, replacing any it had."""
        ...

    def weighed(self, message: Reference, weighing: Weighing, /) -> None:
        """Keeps what the Investigator made of a lead."""
        ...


class _OnAConnection:
    """The walk's writes, on a connection somebody else holds and commits."""

    def __init__(self, work: UnitOfWork) -> None:
        self._conn = driver_of(work)

    def walk_in_shape(self, incident_id: str, shape: int, /) -> int:
        return incidents.walk_in_shape(self._conn, incident_id, shape)

    def transition(self, incident_id: str, to_status: IncidentStatus, /, *,
                   at: datetime) -> bool:
        return incidents.transition(self._conn, incident_id, to_status, at=at)

    def hypothesis(self, hypothesis: Hypothesis, /) -> None:
        hypotheses.record(self._conn, hypothesis)

    def outcome(self, hypothesis_id: str, /, *, tested: bool, result: str) -> None:
        hypotheses.record_outcome(self._conn, hypothesis_id, tested=tested, result=result)

    def take_back_step(self, incident_id: str, step: int, /) -> int:
        lines_said = events.count_by_step(self._conn, incident_id, step)
        events.delete_by_step(self._conn, incident_id, step)

        return lines_said + hypotheses.delete_by_step(self._conn, incident_id, step)

    def record_undone(self, action_id: str, undone: Undone, /, *,
                      reconciliation_put_back: bool | None) -> None:
        taken_actions.record_undone(self._conn, action_id, undone,
                                    reconciliation_put_back=reconciliation_put_back)

    def claim_fix(self, incident_id: str, fix: ClaimedFix, /, *,
                  at: datetime) -> ClaimedFix:
        return fix_claims.claim(self._conn, incident_id, fix, at=at)

    def postmortem(self, incident_id: str, document: PostmortemDocument, /, *,
                   at: datetime) -> None:
        postmortems.record(self._conn, incident_id, document, at=at)

    def synopsis(self, incident_id: str, synopsis: ExecutiveSynopsisDocument, /, *,
                 at: datetime) -> None:
        synopses.record(self._conn, incident_id, synopsis, at=at)

    def weighed(self, message: Reference, weighing: Weighing, /) -> None:
        conversation.weighed(self._conn, message, weighing)


def the_walks_writes_on(work: UnitOfWork) -> TheWalksWrites:
    """The walk's writes, on `work`, which the caller holds and commits with the
    line it publishes beside each."""
    return _OnAConnection(work)
