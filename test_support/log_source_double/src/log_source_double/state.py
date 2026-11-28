"""What a service's log holds before anybody reads it.

The seed both adapters in the port's suite are built from: the double answers
from it directly, and the suite has the Target Service's world serve the same
lines. Frozen, and its lines a tuple, so a seed is the same seed however many
sources are built from it.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LogsState:
    """The lines the service wrote, in the order it wrote them."""

    lines: tuple[str, ...] = ()
