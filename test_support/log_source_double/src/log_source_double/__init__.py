"""The log source, held in memory: a double of the port, for suites.

A second adapter of `log_source.LogSource`, and never one a process runs: a line
read from memory would have Argus investigate an outage from a log nobody wrote,
so it lives where nothing that ships can install it. It is held to the port by
the port's own suite, which runs it beside the Target Service's adapter over one
seed and asks both the same questions.

`LogsState` is the seed - whose log it is, and what it logged, in order - and
`InMemoryLogs` answers the port from it.
"""

from __future__ import annotations

from log_source_double.in_memory import InMemoryLogs
from log_source_double.state import LogsState

__all__ = [
    "InMemoryLogs",
    "LogsState"
]
