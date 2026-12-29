"""Which incidents there are to show: the history, the one somebody opening
Argus is looking for, and the others open beside it.

A role of its own rather than part of `IncidentReads`, because these choose
among incidents rather than reading one: which incidents the history lists and
which one counts as current are questions about the rows, and answered anywhere
but here they would be a page deciding what counts as an incident.

On a unit of work its caller holds, as the pages that ask it read.
"""

from __future__ import annotations

from typing import Protocol

from postgres import UnitOfWork
from postgres.driver import driver_of

from incident_record.incident import Incident
from incident_record.repository import incidents


class IncidentsOnShow(Protocol):
    """The incidents a page shows."""

    def recent(self) -> list[Incident]:
        """Every incident, in the order the history lists them."""
        ...

    def current(self) -> Incident | None:
        """The newest incident still running, else the newest there is - or
        `None` where there has never been one.

        Raises `CurrentIncidentUnreadable` where there is one and its row
        cannot be read. Its account is not read here."""
        ...

    def open_besides(self, incident_id: str) -> list[Incident]:
        """Every other incident still running, newest first."""
        ...


class _OnAConnection:
    """The incidents on show, read on a connection somebody else holds."""

    def __init__(self, work: UnitOfWork) -> None:
        self._conn = driver_of(work)

    def recent(self) -> list[Incident]:
        return incidents.get_recent(self._conn)

    def current(self) -> Incident | None:
        return incidents.get_current(self._conn)

    def open_besides(self, incident_id: str) -> list[Incident]:
        return incidents.get_open_besides(self._conn, incident_id)


def incidents_on_show_on(work: UnitOfWork) -> IncidentsOnShow:
    """The incidents on show, read on `work`, which the caller holds."""
    return _OnAConnection(work)
