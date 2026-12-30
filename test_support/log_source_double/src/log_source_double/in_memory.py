"""The log source's port, answered from memory.

Built from a `LogsState`. Everything it says is what the port promises and the
port's suite pins over both adapters: what the service logged in the window, both
ends included, as written but for the time it opened with and in the order logged;
an entry with no time whatever the window; a service that logged nothing in it an
empty answer, and only that; and a source nothing reaches, or one asked about a
service whose log it does not hold, `LogSourceUnavailable`, never an empty answer.
"""

from __future__ import annotations

from datetime import datetime

from evidence_contract import LogEntry
from log_source import LogSourceUnavailable

from log_source_double.state import LogsState


class InMemoryLogs:
    """One service's log held in memory: `LogSource`.

    `unreachable` builds a source nothing reaches: every read is
    `LogSourceUnavailable`.
    """

    def __init__(self, state: LogsState, *, unreachable: bool = False) -> None:
        self._state = state
        self._unreachable = unreachable

    def __call__(self, service: str, started_at: datetime, ended_at: datetime,
                 /) -> list[LogEntry]:
        """What `service` logged in the window, as a list of its own: what a
        caller does to it never reaches the next read."""
        if self._unreachable:
            raise LogSourceUnavailable("the log source is not reachable")

        if service != self._state.service:
            raise LogSourceUnavailable(
                f"the log held here is [{self._state.service}]'s, and not [{service}]'s"
            )

        return [entry for entry in self._state.entries
                if entry.at is None or started_at <= entry.at <= ended_at]
