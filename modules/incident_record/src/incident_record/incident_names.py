"""What other tools call an incident, given and found again.

A chat platform's thread and offers, a paging tool's incident and keys, a
monitor's firings: each tool's later word about an incident arrives carrying
its own names for it and none of Argus's. This is the one role that gives an
incident those names and finds incidents by them, for every process that hears
from such a tool - the relay, a postmortem's sources and the web application alike.

Built two ways, as `IncidentReads` is: `incident_names_on` on a connection its
caller holds and commits, and `incident_names_over` for a caller holding only
where connections come from, each call its own unit of work. Neither opens
anything when it is built.
"""

from __future__ import annotations

from collections.abc import Iterable
from contextlib import nullcontext
from typing import Protocol

from core.models import RecordedReference, Reference
from postgres import Connections, UnitOfWork, unit_of_work
from postgres.driver import driver_of

from incident_record.incident import IncidentStanding
from incident_record.repository import references


class IncidentNames(Protocol):
    """What other tools call an incident."""

    def give(self, incident_id: str, names: Iterable[Reference], /) -> None:
        """Gives the incident these names, leaving any name already held where
        it is."""
        ...

    def values_for(self, incident_id: str, kind: str, /) -> list[str]:
        """Every name of this kind the incident is known by."""
        ...

    def first_of_kind(self, incident_id: str, kind: str, /) -> RecordedReference | None:
        """The first name of this kind the incident was given, and when."""
        ...

    def incidents_known_as(self, kind: str, values: Iterable[str], /) -> list[IncidentStanding]:
        """Every incident holding any of these names of this kind - from any
        source, since a paging tool cannot know which monitor stamped a key."""
        ...


class _Names:
    """The names, each found on what `reading` opens and given on what `writing`
    does. Two, neither with a default: a name given on a connection nobody
    commits would be lost with nothing said."""

    def __init__(self, *, reading: Connections, writing: Connections) -> None:
        self._reading = reading
        self._writing = writing

    def give(self, incident_id: str, names: Iterable[Reference], /) -> None:
        with self._writing() as work:
            references.add(driver_of(work), incident_id, names)

    def values_for(self, incident_id: str, kind: str, /) -> list[str]:
        with self._reading() as work:
            return references.get_values_for(driver_of(work), incident_id, kind)

    def first_of_kind(self, incident_id: str, kind: str, /) -> RecordedReference | None:
        with self._reading() as work:
            return references.get_first_by_kind(driver_of(work), incident_id, kind)

    def incidents_known_as(self, kind: str, values: Iterable[str], /) -> list[IncidentStanding]:
        with self._reading() as work:
            return references.get_incidents_by_values(driver_of(work), kind, values)


def incident_names_on(work: UnitOfWork) -> IncidentNames:
    """The incident's names, on `work`, which the caller holds and commits."""
    return _Names(reading=lambda: nullcontext(work), writing=lambda: nullcontext(work))


def incident_names_over(connections: Connections) -> IncidentNames:
    """The incident's names for a caller holding only where connections come
    from - each call on a connection of its own, none opened until asked."""
    return _Names(reading=connections, writing=lambda: unit_of_work(connections))
