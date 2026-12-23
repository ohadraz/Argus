"""What a caller holds of Argus's database, and what it is told when the database
fails it.

A caller outside the record holds a `UnitOfWork`: it may commit it or roll it
back, and the statements are the record's to make (`incident_record`, and the
repositories `incident_memory.filing` and `repository_index.records`). So the
driver stays behind those few - a caller cannot make a statement, and does not
catch the driver's errors by name, because what reaches it is the store's word
for a failure (`StoreUnavailable`, `StoreError`), said as the database's work
leaves a block this package opened.

A protocol rather than a class wrapping the connection: the driver's own
connection keeps it, so a pool hands its connections out as they are and a
suite hands in the one it opened, and the narrowing is the type's alone. The
record reaches the driver back through `postgres.driver`, which refuses anything
that is not a connection rather than trusting a cast.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Protocol

import psycopg
from psycopg_pool import ConnectionPool


class UnitOfWork(Protocol):
    """A connection's worth of work on Argus's database, as a caller outside
    the record holds it: committed or rolled back by whoever holds it, and
    written to by the record alone."""

    def commit(self) -> None: ...

    def rollback(self) -> None: ...


class StoreError(Exception):
    """The database failed what was asked of it.

    Carries the database's SQLSTATE where it gave one: the state is the
    database's own word, whichever driver carried it, and it is how a write
    refused for a lost run is known (`core.was_lost`). The driver's error is
    kept beneath it as its cause.
    """

    def __init__(self, message: str, sqlstate: str | None) -> None:
        super().__init__(message)
        self.sqlstate = sqlstate


class StoreUnavailable(StoreError):
    """The database could not answer for now - a lost connection, a deadlock, a
    server restarting - and the same question later may be answered. What a
    loop sleeps off; any other `StoreError` it lets through, because a refusal
    is refused again a minute later."""


@contextmanager
def translated() -> Iterator[None]:
    """Says a failure of the database raised inside the block in the store's
    words, and lets every other failure through as it was.

    The driver's unavailable-for-now - its `OperationalError` - is
    `StoreUnavailable`; any other of its errors is `StoreError`.
    """
    try:
        yield
    except psycopg.OperationalError as unavailable:
        raise StoreUnavailable(str(unavailable), unavailable.sqlstate) from unavailable
    except psycopg.Error as failed:
        raise StoreError(str(failed), failed.sqlstate) from failed


class TranslatingPool(ConnectionPool):
    """A pool whose `connection()` says a failure of the database inside its
    block in the store's words.

    `connection()` alone, because it is the way everything Argus runs takes
    one - a component handed `Connections`, and the checkpointer, which
    catches none of the driver's errors and so passes the store's up the walk
    unchanged. `getconn` hands the driver's connection out bare, for a caller
    that manages it by hand.
    """

    @contextmanager
    def connection(self, timeout: float | None = None) -> Iterator[Any]:
        with translated(), super().connection(timeout) as conn:
            yield conn


