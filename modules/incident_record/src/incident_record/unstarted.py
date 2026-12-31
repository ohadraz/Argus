"""Telling an incident's account that nobody has started on it.

Its alert was received and said to be, and a worker takes one incident at a time: the
next waits, and where no worker is up every one does. Told by a process that is not the
worker, since the worker may be what is down.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from core.telemetry import ARGUS_INCIDENT_ID
from incident_events import NobodyHasStarted
from postgres import Connections, unit_of_work
from postgres.driver import driver_of

from incident_record.publishing import PublisherFor, publish_beside
from incident_record.repository import runs

logger = logging.getLogger(__name__)


def tell_of_the_unstarted(connections: Connections,
                          *,
                          longer_than: timedelta,
                          publisher_for: PublisherFor) -> None:
    """Publishes, once for each incident whose walk no worker has taken up within
    `longer_than`, that nobody has started on it.

    Once by what the account holds, so a process started again says nothing twice. For
    one caller at a time: two at once would each find it untold. A line that could not be
    written is tried again at the next call.
    """
    with unit_of_work(connections) as work:
        waiting = runs.nobody_has_started(driver_of(work), longer_than,
                                          and_nobody_was_told_by=NobodyHasStarted.KIND)

        for each in waiting:
            logger.warning("nobody has started on an incident",
                           extra={ARGUS_INCIDENT_ID: each.incident_id})
            publish_beside(work,
                           NobodyHasStarted(incident_id=each.incident_id, since=each.since),
                           publisher_for(work))
