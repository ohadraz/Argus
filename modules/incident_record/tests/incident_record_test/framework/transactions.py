"""An account written inside a transaction, as seen from within it and from
outside it.

The operations above the repositories write a change and its account in one
transaction, and this is how a suite holds them to that: what the account's
writer could see when it wrote, and an account that fails on the connection it
was handed.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.models import IncidentStatus
from incident_events import IncidentEvent, Publisher
from incident_record import PublisherFor
from incident_record.repository import incidents
from postgres import UnitOfWork, connect_from_env
from postgres.driver import driver_of


@dataclass(frozen=True)
class Seen:
    """An incident's status at the moment its account was written: on the
    connection writing it, and on one of its own."""

    inside: IncidentStatus | None
    outside: IncidentStatus | None


def seen_from_both_sides(seen: list[Seen], incident_id: str) -> PublisherFor:
    """A publisher that, as each account is written, notes the incident's
    status where it is written and from a connection of its own.

    Both are plain reads, so the one from outside cannot wait behind the change
    it is looking past.
    """
    def publisher_for(work: UnitOfWork) -> Publisher:
        def publisher(_event: IncidentEvent) -> None:
            inside = incidents.get(driver_of(work), incident_id)

            with connect_from_env() as elsewhere:
                outside = incidents.get(elsewhere, incident_id)

            seen.append(Seen(inside=inside.status if inside is not None else None,
                             outside=outside.status if outside is not None else None))

        return publisher

    return publisher_for


def failing_on_its_connection(work: UnitOfWork) -> Publisher:
    """A publisher whose every account fails on the connection it was handed -
    which, without a savepoint around it, aborts whatever that connection was
    in the middle of."""
    def publisher(_event: IncidentEvent) -> None:
        driver_of(work).execute("SELECT 1/0")

    return publisher
