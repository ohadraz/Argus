"""What a service's log holds before anybody reads it.

The seed both adapters in the port's suite are built from: the double answers
from it directly, and the suite has the Target Service's world serve the same
entries as lines, each with its time first. Frozen, and its entries a tuple, so a
seed is the same seed however many sources are built from it.
"""

from __future__ import annotations

from dataclasses import dataclass

from evidence_contract import LogEntry


@dataclass(frozen=True)
class LogsState:
    """What `service` logged, in the order it logged it."""

    service: str
    entries: tuple[LogEntry, ...] = ()
