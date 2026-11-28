"""What a cache store holds before anybody asks it to let go of anything.

The seed both adapters in the port's suite are built from: the double holds it
directly, and the suite writes the same keys into the Redis it runs beside.
Frozen, and its keys a tuple, so a seed is the same seed however many stores are
built from it.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CacheState:
    """Where the store is dialled, and the keys it holds an entry under."""

    endpoint: str
    keys: tuple[str, ...] = ()
