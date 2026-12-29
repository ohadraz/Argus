"""The incident record, for what saying a line asks of it.

A line is said from more than its event: which conversation the incident is told
in, which offers still show a button, how a revision it names is said, what the
synopsis says. All of it is on the incident record, and so is what saying it
leaves behind. The role here is that and no more, so a destination is built over
what it uses, and the database is its root's to know.
"""

from __future__ import annotations

from typing import Protocol

from core.models import Reference, the_place_of
from incident_events import CommunicationFailed, IncidentEvent
from incident_record import events_into, incident_names_over, incident_reads_over
from postgres import Connections


class SayingRecord(Protocol):
    """The incident record, for what saying a line asks of it.

    Each raises `postgres.StoreError` where the database fails, which fails the
    pass."""

    def messages(self, incident_id: str, kind: str, channel: str, /) -> list[str]:
        """Every message of one kind the incident is known by in this channel, as
        the platform named each - the thread it is told in, the offers it made, or
        the briefing it was sent."""
        ...

    def know_it_as(self, incident_id: str, message: Reference, /) -> None:
        """Has the incident known by a message Argus posted about it, so that a
        later pass finds it. A second thread in one channel is not taken."""
        ...

    def readable_account(self, incident_id: str, /) -> list[IncidentEvent]:
        """What the incident's account says so far, without the rows nobody can
        read."""
        ...

    def synopsis_overview(self, incident_id: str, /) -> str | None:
        """What the executive synopsis says first, or `None` where the incident has
        none. Raises where one is stored and cannot be read."""
        ...

    def never_arrived(self, failed: CommunicationFailed, /) -> None:
        """Writes down that one line of the incident's account never arrived."""
        ...


def saying_record_over(connections: Connections) -> SayingRecord:
    """The role over `connections`, each call on a connection of its own. Opens
    nothing until asked."""
    return _OverConnections(connections)


class _OverConnections:
    """Each call alone, because none of them joins a decision: what is written is
    that something was said, or was not."""

    def __init__(self, connections: Connections) -> None:
        self._names = incident_names_over(connections)
        self._reads = incident_reads_over(connections)
        self._publish = events_into(connections)

    def messages(self, incident_id: str, kind: str, channel: str, /) -> list[str]:
        places = (the_place_of(value) for value in self._names.values_for(incident_id, kind))

        return [message for in_channel, message in places if in_channel == channel]

    def know_it_as(self, incident_id: str, message: Reference, /) -> None:
        self._names.give(incident_id, [message])

    def readable_account(self, incident_id: str, /) -> list[IncidentEvent]:
        return self._reads.readable_account(incident_id)

    def synopsis_overview(self, incident_id: str, /) -> str | None:
        synopsis = self._reads.synopsis(incident_id)

        return synopsis.overview if synopsis is not None else None

    def never_arrived(self, failed: CommunicationFailed, /) -> None:
        self._publish(failed)
