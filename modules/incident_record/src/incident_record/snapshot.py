"""One incident, every part of it read once.

A reader that composes one answer of the whole incident - the postmortem's
evidence - reads its row, its account, its candidates, its actions, its leads and
its thread together. Read part by part as each is wanted, two reads of the
account could disagree.

What is read is `postmortem_contract.IncidentSnapshot`, the shape its reader
installs; reading it is here, in the context that owns the rows.
"""

from __future__ import annotations

from core.models import CHAT_THREAD
from postgres import UnitOfWork
from postmortem_contract import IncidentSnapshot

from incident_record.incident_names import incident_names_on
from incident_record.incident_reads import incident_reads_on


def the_snapshot_of(work: UnitOfWork, incident_id: str) -> IncidentSnapshot | None:
    """The incident read whole on `work`, which the caller holds - or `None`
    where there is no such incident.

    One moment only where `work` is inside `postgres.at_one_moment`. On a
    connection alone each part sees what was committed when it was read.
    """
    reads = incident_reads_on(work)
    incident = reads.incident(incident_id)
    if incident is None:
        return None

    return IncidentSnapshot(
        alert=incident.alert,
        status=incident.status,
        created_at=incident.created_at,
        ended_at=incident.ended_at,
        account=reads.account(incident_id),
        candidates=reads.candidates(incident_id),
        actions=reads.actions(incident_id),
        leads=reads.leads(incident_id),
        chat_thread=incident_names_on(work).first_of_kind(incident_id, CHAT_THREAD)
    )
