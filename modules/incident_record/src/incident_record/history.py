"""An incident's history, off the record that keeps it.

What the Postmortem Writer and the executive synopsis each ask for through a
port of their own, answered here because reading every part of an incident once,
at one moment, is the record's to do. What any of it means to a write-up is the
writer's.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass

from postgres import Connections, UnitOfWork, at_one_moment
from postmortem_contract import IncidentSnapshot, WrittenUpIncident

from incident_record.incident_reads import incident_reads_on, incident_reads_over
from incident_record.snapshot import the_snapshot_of

# How the incident is read whole: one connection, every read on it at one moment
# (`postgres.at_one_moment`). A parameter so a suite can see that it was.
type ReadingAt = Callable[[Connections], AbstractContextManager[UnitOfWork]]


@dataclass(frozen=True)
class HistoryOnRecord:
    """The history of any incident on record, over `connections`."""

    connections: Connections
    reading_at: ReadingAt = at_one_moment

    def whole(self, incident_id: str, /) -> IncidentSnapshot | None:
        """The incident with every part read once, at one moment, or `None`
        where there is no such incident."""
        with self.reading_at(self.connections) as work:
            return the_snapshot_of(work, incident_id)

    def written_up(self, incident_id: str, /) -> WrittenUpIncident | None:
        """The incident with its stored postmortem and its account, read at one
        moment, or `None` where there is no such incident or no postmortem of
        it."""
        with self.reading_at(self.connections) as work:
            reads = incident_reads_on(work)
            incident = reads.incident(incident_id)
            postmortem = reads.postmortem(incident_id)
            account = reads.account(incident_id)

        if incident is None or postmortem is None:
            return None

        return WrittenUpIncident(alert=incident.alert, postmortem=postmortem, account=account)

    def tokens_spent(self, incident_id: str, /) -> int:
        """What the incident has spent on the model by now, on a connection of
        its own: whatever was spent since `whole` was read is counted."""
        return incident_reads_over(self.connections).tokens_spent(incident_id)
