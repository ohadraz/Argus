"""Writes on a unit of work that land together or not at all.

One name for psycopg's one behaviour, whose effect depends on where the block
opens. On a unit with no transaction open, the block is the transaction: it
begins with the block and commits where the block ends. Inside an open one it is
a savepoint, and what it keeps commits with the rest of the unit, whenever
that is.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import NoReturn

import psycopg

from postgres.driver import driver_of
from postgres.store import UnitOfWork, translated


class Atomic:
    """A block of writes on a unit of work that can be given up whole."""

    def __init__(self, held: psycopg.Transaction) -> None:
        self._held = held

    def abandon(self) -> NoReturn:
        """Gives up everything written in this block, and leaves it.

        The unit is as it was before the block began, and goes on from the end
        of the block.
        """
        raise psycopg.Rollback(self._held)


@contextmanager
def atomic(work: UnitOfWork) -> Iterator[Atomic]:
    """A block of writes on `work` that ends with the block: kept where it
    ends, and given up where it raises or is abandoned.

    Kept means committed where `work` had no transaction open - the block is
    then the transaction - and kept for the unit's own commit where it had one,
    the block then being a savepoint within it.

    A failure of the database inside it is said in the store's words as it
    leaves, so a caller that settles inside one asks the store whether a run
    was lost, never the driver.
    """
    with translated(), driver_of(work).transaction() as held:
        yield Atomic(held)
