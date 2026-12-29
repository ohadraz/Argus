"""What a caller holds of Argus's database, and what it is told when the database
fails it.

A caller outside the record holds a `UnitOfWork`: it may commit it or roll it
back, and the statements are the record's to make (`incident_record`, and the
repositories `incident_memory.filing`, `repository_index.records` and
`postmortem_sources.exchange_rates`). So the driver stays behind those few - a
caller cannot make a statement, and does not catch the driver's errors by name,
because what reaches it is the store's word for a failure (`StoreUnavailable`,
`StoreError`), said as the database's work leaves a block this package opened.

A protocol rather than a class wrapping the connection: the driver's own
connection keeps it, so a pool hands its connections out as they are and a
suite hands in the one it opened, and the narrowing is the type's alone. The
record reaches the driver back through `postgres.driver`, which refuses anything
that is not a connection rather than trusting a cast.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Final, Protocol, override

import psycopg
from core import RunLost
from psycopg_pool import ConnectionPool

# The SQLSTATE a write is refused with when the run it was made for is another
# claim's now. Our own, in a class Postgres leaves unused; `AR002`, a worker
# writing for no run, is a bug rather than a lost run and is not answered here.
RUN_LOST_SQLSTATE: Final = "AR001"


class UnitOfWork(Protocol):
    """A connection's worth of work on Argus's database, as a caller outside
    the record holds it: committed or rolled back by whoever holds it, and
    written to by the record alone."""

    def commit(self) -> None: ...

    def rollback(self) -> None: ...


class StoreError(Exception):
    """The database failed what was asked of it.

    Carries the database's SQLSTATE where it gave one: the state is the
    database's own word, whichever driver carried it. The driver's error is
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
    `StoreUnavailable`; any other of its errors is `StoreError`. A write refused
    because the run it was made for was taken back is neither: it is `RunLost`,
    said here and nowhere else in the database's half.

    Said as the error leaves the block, so a handler written inside one meets the
    driver's own error, an ordinary failure, whatever it was refused for.
    """
    try:
        yield
    except psycopg.Error as failed:
        if _refused_for_a_lost_run(failed):
            raise RunLost(str(failed)) from failed

        if isinstance(failed, psycopg.OperationalError):
            raise StoreUnavailable(str(failed), failed.sqlstate) from failed

        raise StoreError(str(failed), failed.sqlstate) from failed


def _refused_for_a_lost_run(failed: psycopg.Error) -> bool:
    """Whether the database refused this for a lost run - said by the error, or by
    one of the driver's beneath it: a pipeline cut short raises its own failure
    over the refusal that cut it."""
    reached: BaseException | None = failed

    while isinstance(reached, psycopg.Error):
        if reached.sqlstate == RUN_LOST_SQLSTATE:
            return True

        reached = reached.__cause__ or reached.__context__

    return False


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
    @override
    def connection(self, timeout: float | None = None) -> Iterator[Any]:
        with translated(), super().connection(timeout) as conn:
            yield conn


