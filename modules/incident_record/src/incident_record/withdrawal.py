"""How an incident is withdrawn - and nothing about how one is walked.

The Orchestrator's second entrypoint, beside `intake`, and in this package for
its reason rather than for tidiness: the web applications call this, and
anything they can import must reach nothing that walks a graph.

Marking is all this does. The walk that is running the incident finds out by
reading the status back, and unwinds what it had done itself - which is what
keeps one writer on an incident. A withdrawal that undid actions from here would
be a second writer racing the first for the same rows.
"""

from __future__ import annotations

import logging

from conversation_contract import Report
from core.models import IncidentStatus
from incident_events import StatusChanged
from postgres import Connections, unit_of_work
from postgres.driver import driver_of

from incident_record.publishing import PublisherFor, publish_beside
from incident_record.repository import incidents

logger = logging.getLogger(__name__)


def withdraw_incident(incident_id: str,
                      reported: Report,
                      connections: Connections,
                      publisher_for: PublisherFor) -> bool:
    """Stops Argus working on an incident, and says whether it took effect.

    `reported` is who withdrew it and through which door. It travels on the
    change itself, as a resolution's does: the account is what every reader of
    the incident reads, and the person is the one part of this ending Argus
    cannot derive.

    The publishing is what a page watching the incident finds out from. A
    withdrawal that only wrote the row would leave that page polling an
    incident that had already ended - and published only where the row actually
    moved, so a second press does not tell every watcher the incident ended
    twice.

    The change is built before the row is written, so the row ends at the
    moment the account says it ended.

    The account is written beside the change, on its connection and inside its
    transaction: the two commit together, so no crash leaves an incident
    withdrawn that nothing watching it is told of. And beside it rather than
    within it - in a savepoint of its own - so an account that cannot be written
    fails alone, and the person's withdrawal stands.
    """
    narrating = StatusChanged(incident_id=incident_id,
                              to_status=IncidentStatus.WITHDRAWN,
                              reported=reported)

    with unit_of_work(connections) as work:
        conn = driver_of(work)
        withdrawn = incidents.withdraw(conn, incident_id, at=narrating.at)

        if withdrawn:
            publish_beside(conn, narrating, publisher_for(conn))

    if withdrawn:
        # The channel and the platform and not the name, as for a resolution:
        # which door it came through is what an operator reading the log needs.
        logger.info("incident withdrawn",
                    extra={"channel": reported.channel, "platform": reported.platform})

    return withdrawn
