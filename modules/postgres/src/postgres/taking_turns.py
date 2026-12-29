"""Making a pass alone, whichever copy of a process makes it.

A rolling update starts the new copy of a process before it stops the old one,
and two passes made at once over the same rows repeat what they do or undo it.
So a pass is made holding a lock in the database, which either copy can ask for
and one of them has.

The lock is the session's and not a transaction's: a pass commits as it goes, and
a transaction's lock would go with the first of its commits. Postgres frees it
when the session ends, so a process that died holds nothing.
"""

from __future__ import annotations

import logging
from collections.abc import Generator
from contextlib import contextmanager
from enum import IntEnum, unique
from typing import Final

import psycopg

from postgres.driver import driver_of
from postgres.store import UnitOfWork

logger = logging.getLogger(__name__)

# How the database tells that a holder is gone where its host or its network went
# without a goodbye: it asks after this many quiet seconds, again this many apart,
# and ends the session once this many went unanswered. Left to the system it asks
# after two hours, and nobody else makes a pass until then.
_QUIET_SECONDS: Final = 10
_SECONDS_BETWEEN_ASKING: Final = 10
_UNANSWERED: Final = 3


@unique
class Alone(IntEnum):
    """What is done by one process at a time, by the number of its lock.

    Fixed, since a new copy and the old one it replaces must ask for the same.
    One key each, so none meets a lock of the incident record's, which have two
    (`incident_record.repository.advisory_locks`).
    """

    DELIVERING = 7_111_002
    RELAYING = 7_111_003
    INDEXING = 7_111_004


@contextmanager
def alone(work: UnitOfWork, which: Alone) -> Generator[bool]:
    """Whether the block has `which` to itself. Where it has, this connection
    holds it until the block ends, however it ends.

    Asked for and never waited on: whoever finds it taken has nothing to do that
    the holder is not already doing, and looks again at its next interval.

    A block that raises has what it left open rolled back, and its own failure is
    what is raised, even where the connection failed too. Raises the database's
    failure where the block ended well and the lock could not be given back. A
    connection that could not give it back is closed, or it would go back to its
    pool holding the lock.

    One overlap is accepted. A holder whose connection is lost while its process
    lives has lost the lock and does not learn of it before its block ends: until
    then, a block that works on other connections may have another beside it.
    """
    conn = driver_of(work)
    _end_the_session_of_a_holder_gone(conn)

    with _given_back(conn, which, ours=_taken_at_once(conn, which)) as ours:
        yield ours


@contextmanager
def alone_in_turn(work: UnitOfWork, which: Alone) -> Generator[None]:
    """The block, once it has `which` to itself, which it waits for as long as it
    takes. The rest is as `alone` has it.

    For a caller that cannot leave the work to the holder, whose pass may have
    begun before what the caller needs done was there to do.
    """
    conn = driver_of(work)
    _end_the_session_of_a_holder_gone(conn)

    if not _taken_at_once(conn, which):
        logger.info("waiting for another pass to end", extra={"pass": which.name.lower()})
        conn.execute("SELECT pg_advisory_lock(%s)", (which,))
        conn.commit()

    with _given_back(conn, which, ours=True):
        yield


def _end_the_session_of_a_holder_gone(conn: psycopg.Connection) -> None:
    """Has the database notice within a minute that this connection's other end is
    gone. For the session, and harmless to whoever borrows the connection next."""
    conn.execute("SELECT set_config('tcp_keepalives_idle', %s, false), "
                 "       set_config('tcp_keepalives_interval', %s, false), "
                 "       set_config('tcp_keepalives_count', %s, false)",
                 (str(_QUIET_SECONDS), str(_SECONDS_BETWEEN_ASKING), str(_UNANSWERED)))
    conn.commit()


def _taken_at_once(conn: psycopg.Connection, which: Alone) -> bool:
    """Whether the lock is this connection's now. Committed, so that nothing the
    block does shares the asking's transaction, and none is left open under it."""
    held = conn.execute("SELECT pg_try_advisory_lock(%s)", (which,)).fetchone()
    conn.commit()

    return held is not None and bool(held[0])


@contextmanager
def _given_back(conn: psycopg.Connection, which: Alone, *, ours: bool) -> Generator[bool]:
    """The block, and then the lock given back where it is `ours`.

    Rolled back first where the block raised: a statement the database refused
    aborts its transaction, and an unlock asked inside one is refused too. The
    lock outlives the rollback.
    """
    try:
        yield ours
    except BaseException:
        try:
            conn.rollback()
            _give_back(conn, which, ours=ours)
        except psycopg.Error:
            # The pass's own failure is what is raised, so nobody hears this one.
            logger.warning("a pass's turn could not be given back, so its connection is closed",
                           exc_info=True, extra={"pass": which.name.lower()})
            conn.close()

        raise

    try:
        _give_back(conn, which, ours=ours)
    except psycopg.Error:
        conn.close()
        raise


def _give_back(conn: psycopg.Connection, which: Alone, *, ours: bool) -> None:
    if ours:
        conn.execute("SELECT pg_advisory_unlock(%s)", (which,))
        conn.commit()
