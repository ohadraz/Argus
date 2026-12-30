"""Which incidents there are to show: the history, the one somebody opening
Argus is looking for, and the others beside it that are open or being finished.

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

from incident_record.incident import HistoryPage, Incident
from incident_record.repository import incidents


class IncidentsOnShow(Protocol):
    """The incidents a page shows."""

    def recent(self, limit: int, before: str | None) -> HistoryPage:
        """The newest `limit` incidents where `before` is `None`, else the newest of
        those the history lists after it: the `older` of the page above."""
        ...

    def current(self) -> Incident | None:
        """The newest incident being worked on, else the newest waiting to be,
        else the newest there is - or `None` where there has never been one.

        Raises `CurrentIncidentUnreadable` where there is one and its row
        cannot be read. Its account is not read here."""
        ...

    def open_besides(self, incident_id: str) -> list[Incident]:
        """Every other incident still open, newest first."""
        ...

    def being_finished_besides(self, incident_id: str) -> list[Incident]:
        """Every other incident that is over and that Argus is still at work on,
        newest first."""
        ...


class _OnAConnection:
    """The incidents on show, read on a connection somebody else holds."""

    def __init__(self, work: UnitOfWork) -> None:
        self._conn = driver_of(work)

    def recent(self, limit: int, before: str | None) -> HistoryPage:
        return incidents.get_recent(self._conn, limit, before)

    def current(self) -> Incident | None:
        return incidents.get_current(self._conn)

    def open_besides(self, incident_id: str) -> list[Incident]:
        return incidents.get_open_besides(self._conn, incident_id)

    def being_finished_besides(self, incident_id: str) -> list[Incident]:
        return incidents.get_being_finished_besides(self._conn, incident_id)


def incidents_on_show_on(work: UnitOfWork) -> IncidentsOnShow:
    """The incidents on show, read on `work`, which the caller holds."""
    return _OnAConnection(work)
