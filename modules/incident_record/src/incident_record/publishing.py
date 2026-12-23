"""The one subscriber the event stream has.

`core` defines what an event is and how it is published; it cannot know
where an event goes, because knowing would make the shared library depend on
the module that owns the tables - which is this one. So the wiring lives here,
and the process that holds the connections builds it and hands it to every
component it invokes.

In-process and synchronous, which is what makes the recorded order the real
order: an event published before a decision is written before it, rather than
usually-before-it. A broker would implement the same `Publisher` and change
nothing about who publishes or who reads.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from core.models import Alert
from core.replay import Recorder, ReplayEntry
from incident_events import AlertAcknowledged, IncidentEvent, Publisher, publish
from postgres import Connections, UnitOfWork, atomic, unit_of_work
from postgres.driver import driver_of

from incident_record.repository import events, replay

# How a caller that already holds a connection gets a subscriber that writes on
# it. A seam rather than a call, so what files an event stays injectable in the
# one place it matters - the paired write, where a failing subscriber must be
# provable not to take the decision down with it.
type PublisherFor = Callable[[UnitOfWork], Publisher]


def events_into_connection(work: UnitOfWork) -> Publisher:
    """The subscriber that files events onto a connection somebody else holds.

    What makes a decision and its account one write: the event goes onto the
    connection the decision was written on, so both commit together or neither
    does. `events_into` below is the same subscriber for a caller that has
    nothing to join - the walk's own publisher (`apps.worker.assembling`).
    """

    conn = driver_of(work)

    def record_event(event: IncidentEvent) -> None:
        events.record(conn, event)

    return record_event


def publish_beside(work: UnitOfWork,
                   event: IncidentEvent,
                   publisher: Publisher) -> None:
    """Writes the account of what was just done, and cannot fail the doing but
    for a lost run.

    Both halves at once, which is the whole point. The event is written on the
    caller's connection, so it commits with the fact it narrates and a crash
    between the two cannot leave one without the other. And it is written
    inside a savepoint, so a subscriber having a bad day rolls back its own row
    and nothing else - without one, a failed insert leaves the transaction
    aborted, and the mitigation it was describing would go down with the
    sentence about it (spec §4 principle 8).

    The savepoint is inside the try, the swallowing outside it: the roll back
    has to happen before anybody decides to carry on, or carrying on is the
    thing that fails.
    """
    def within_a_savepoint(narration: IncidentEvent) -> None:
        with atomic(work):
            publisher(narration)

    publish(event, within_a_savepoint)


def events_into(connections: Connections) -> Publisher:
    """The subscriber that files events, against the connections it is given.

    A function returning one rather than a function taking both, because what
    publishes is a `Publisher` - one argument, one event - and the database has
    no business appearing in the signature every component in this system is
    handed. Where the connections come from is settled once, by the process that
    has them.

    The subscriber it returns is free to raise. `incident_events.publish` is
    where a failure here is caught and dropped, and that seam is what makes
    raising harmless.
    """

    def record_event(event: IncidentEvent) -> None:
        with connections() as work:
            events.record(driver_of(work), event)

    return record_event


def calls_into(connections: Connections) -> Recorder:
    """The replay log's subscriber, and the same arrangement as `events_into`.

    `core` says what an entry is and how it is handed over; this side is
    the only thing that knows where it goes.

    Called only through `core.replay.record`, which catches and drops a
    failure here, and lets a lost run by. So this is free to raise: a receipt
    that could not be filed must not take down the investigation it was
    describing.
    """

    def record_call(entry: ReplayEntry) -> None:
        with unit_of_work(connections) as work:
            replay.record(driver_of(work), entry)

    return record_call


def acknowledge_alert(work: UnitOfWork,
                      incident_id: str,
                      alert: Alert,
                      publisher_for: PublisherFor,
                      *,
                      at: datetime) -> None:
    """Says that Argus has the alert and has looked at nothing yet.

    The first line of every incident's story, and the only one the graph cannot
    write: by the time a node runs, the alert has already been received. It is
    published from the entrypoint instead, on the connection that created the
    row and before that connection commits - so a crash between the two cannot
    leave the incident without the sentence that opens its account.

    An event and not a status. The status machine (spec §10) says where an
    incident can go next, and acknowledging adds nowhere to go - so making it a
    status would rewrite the one assertion every lifecycle test makes, for the
    sake of a label.

    Its own function rather than three lines inside `start_incident` because
    that function creates a row and queues a walk: the seam that makes this
    checkable is a function whose entire job is the sentence it publishes.

    `at` is the moment the row was opened at: the sentence that opens the
    account and the row it accounts for are one instant.
    """
    publish_beside(
        work,
        AlertAcknowledged(incident_id=incident_id, alert=alert, at=at),
        publisher_for(work)
    )
