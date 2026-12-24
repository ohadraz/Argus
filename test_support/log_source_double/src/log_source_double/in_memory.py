"""The log source's port, answered from memory.

Built from a `LogsState`. Everything it says is what the port promises and the
port's suite pins over both adapters: every line, as written and in order; a
service that wrote nothing an empty log, and only that; and a source nothing
reaches `LogSourceUnavailable`, never an empty log.
"""

from __future__ import annotations

from typing import Final

from log_source import LogSourceUnavailable

from log_source_double.state import LogsState

# What ends a line, and so can never be inside one.
_LINE_BREAKS: Final = ("\n", "\r")


class InMemoryLogs:
    """A service's log held in memory: `LogSource`.

    `unreachable` builds a source nothing reaches: every read is
    `LogSourceUnavailable`.

    Refuses, as it is built, a line holding a line break - a service writes one
    record a line, so such a line is two no source could answer as one.
    """

    def __init__(self, state: LogsState, *, unreachable: bool = False) -> None:
        for line in state.lines:
            if any(brk in line for brk in _LINE_BREAKS):
                raise ValueError(f"the line {line!r} holds a line break")

        self._lines = state.lines
        self._unreachable = unreachable

    def __call__(self) -> list[str]:
        """Every line, as a list of its own: what a caller does to it never
        reaches the next read."""
        if self._unreachable:
            raise LogSourceUnavailable("the log source is not reachable")

        return list(self._lines)
