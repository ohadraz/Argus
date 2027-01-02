"""Where a connection to Argus's own database comes from.

Two things live here, for two kinds of caller. A process that runs for a while -
the web application, the worker - owns a pool and hands out connections from it,
because an incident opens dozens and the handshake is the part worth not paying
for. Something that owns its own short life - a script, a suite setting up a row
- opens one connection and closes it.

Neither is reached for. What a component needs is a way to get a connection, and
it is given one: `Connections` is that, and both a pool's `connection` and the
bare `connect` below satisfy it. Nothing below the process edge knows which it
was handed, which is what keeps `psycopg_pool` out of every module that happens
to write a row - and what it is handed is a `UnitOfWork`, which keeps the driver
out of them too.

A failure of the database inside a block opened here - a pool's connection, a
unit of work, a moment - is said in the store's words as it leaves
(`postgres.store`), and so is one of asking after the schema. A bare `connect` is
the driver's, for the scripts and suites that hold the driver anyway.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from typing import Any, Final, cast

import psycopg
from core import Holding
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

from postgres.driver import driver_of
from postgres.fencing import FencedPool
from postgres.schema import require_schema
from postgres.settings import DatabaseSettings
from postgres.store import TranslatingPool, UnitOfWork, translated

# How anything gets a connection: ask, use it for a block, and let go. The
# narrowest thing a caller can depend on, and deliberately not `ConnectionPool` -
# a repository that took a pool would be a repository that cannot be handed a
# single connection.
type Connections = Callable[[], AbstractContextManager[UnitOfWork]]

# What the two openers below hand back, by name: a root that opens one can say
# what it holds without naming the driver.
type Pool = ConnectionPool
type CheckpointPool = ConnectionPool[psycopg.Connection[DictRow]]

# One connection is the resting state - a worker between runs, a web process
# nobody is asking anything of - and the ceiling is what a single walk holds at
# once: the repository call inside a node, the event that call publishes, and the
# renewal of the run's claim, with room left over for a second walker.
_MIN_CONNECTIONS: Final = 1
_MAX_CONNECTIONS: Final = 10

# What a transaction read at one moment is: one snapshot, taken at its first
# read, and nothing written under it.
_ONE_MOMENT: Final = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"

# How long, in seconds, a process asking after the schema waits for the
# database to take its connection, at each address its host resolves to. The
# database answers in milliseconds or not at all, and whoever asks asks again:
# left to the driver, one that takes a connection and says nothing is waited
# for over two minutes, with no line logged to say so.
_LONG_ENOUGH_TO_CONNECT: Final = 5

# What a walk's checkpointer needs its connections to be, which is LangGraph's
# to say: the settings its own `PostgresSaver.from_conn_string` opens a
# connection with.
_CHECKPOINT_CONNECTIONS: Final[Mapping[str, Any]] = {
    "autocommit": True,
    "prepare_threshold": 0,
    "row_factory": dict_row
}


def open_pool(settings: DatabaseSettings,
              *,
              holding: Holding | None,
              connection: Mapping[str, Any] | None = None) -> Pool:
    """A pool, open and ready, for a process that will own it.

    Returned open rather than left to the caller, so that a process holding one
    cannot be a process that forgot to open it. Closing is the owner's, at the
    end of the lifespan that opened it.

    Every connection is checked on the way out, which a bare `connect` never had
    to be: a pooled connection outlives the server restarting, and the one thing
    worse than paying for a handshake is handing out a socket to a Postgres that
    is no longer on the other end of it.

    A process that walks runs hands over what it is `holding`, and every
    connection is fenced with it as it goes out (`postgres.fencing`). One that
    walks none says `None`, and nothing it writes is fenced - said rather than
    defaulted to, so a process that walks runs cannot write unfenced by
    forgetting. What a `connection` must be like - the checkpointer's commit as
    they go - is the caller's to say, and applies to every one; left out, each
    is as the driver opens it.

    Refused where the database has no schema (`SchemaNotApplied`), asked on one
    of the pool's own connections before the pool is handed back. Every
    process that holds a pool opens it on the way up, so here the check is
    made for all of them, and a process added later cannot forget it. The pool
    is closed on the way out of any failure to ask - a refusal, or a database
    that never answered: nobody owns a pool that was not handed back, and one
    left open would go on holding its connections.
    """
    pool: dict[str, Any] = {"min_size": _MIN_CONNECTIONS,
                            "max_size": _MAX_CONNECTIONS,
                            "check": ConnectionPool.check_connection,
                            "kwargs": dict(connection or {}),
                            "open": True}

    opened = (TranslatingPool(settings.database_url, **pool) if holding is None
              else FencedPool(settings.database_url, holding, **pool))

    try:
        with opened.connection() as conn:
            require_schema(conn)
    except BaseException:
        opened.close()
        raise

    return opened


def open_checkpoint_pool(
    settings: DatabaseSettings,
    *,
    holding: Holding
) -> CheckpointPool:
    """A pool for a walk's checkpointer, open and ready, as `open_pool` opens
    one.

    Its connections are as `_CHECKPOINT_CONNECTIONS` says, which is what the
    checkpointer asks of them - and typed as reading rows of dicts, which the
    pool's own type cannot see from the settings it was opened with. Here so
    that the root that builds the checkpointer hands it a pool without naming
    the driver.
    """
    opened = open_pool(settings, holding=holding, connection=_CHECKPOINT_CONNECTIONS)

    return cast(CheckpointPool, opened)


def translating(connect: Callable[[], AbstractContextManager[psycopg.Connection]]) -> Connections:
    """`connect`'s connections as a pool's `connection()` hands them out: a
    failure of the database inside each block said in the store's words.

    For a caller holding single connections that hands a component what a
    process would - a suite, whose bare `connect_from_env` is the driver's.
    """
    @contextmanager
    def connection() -> Iterator[UnitOfWork]:
        with translated(), connect() as conn:
            yield conn

    return connection


@contextmanager
def unit_of_work(connections: Connections) -> Iterator[UnitOfWork]:
    """One connection holding one transaction, committed when the block ends
    and rolled back if it raises.

    The caller's, never a repository's. A repository function writes and
    leaves committing alone, so several of them can be one operation - an
    incident and the run that walks it, a status and the line saying so - and
    a failure part-way through undoes all of it rather than the half that came
    after the last commit.

    A transaction rather than the connection's own commit on leaving the block,
    because inside one a `commit()` is refused: a write that tried to commit on
    its own would make part of the unit permanent whatever became of the rest,
    and the refusal says so at the first call rather than in production.
    """
    with translated(), connections() as work, driver_of(work).transaction():
        yield work


@contextmanager
def at_one_moment(connections: Connections) -> Iterator[UnitOfWork]:
    """One connection holding one read-only transaction, in which every read
    sees the database as it was at the first of them.

    For a reader that composes one answer of several reads - the postmortem's
    evidence, a page - and would otherwise compose it of several moments: at
    READ COMMITTED each read sees whatever was committed when it ran, so an
    account read after the actions can tell of an action the actions did not
    hold.

    The isolation is said inside the transaction this opens, as its first
    statement, rather than set on the connection: a setting on the connection
    outlives the block and goes back to the pool with it, and the next borrower
    would read at a moment it never asked for. Said outside a transaction, on a
    connection that commits as it goes, it would be warned about and ignored.

    Read-only, so that a write made in here is refused rather than made under a
    snapshot that cannot see what it races. The transaction ends with the
    block, and the connection leaves it with none open.
    """
    with translated(), connections() as work, driver_of(work).transaction() as held:
        held.connection.execute(_ONE_MOMENT)
        yield work


def connect(settings: DatabaseSettings,
            connection: Mapping[str, Any] | None = None) -> psycopg.Connection:
    """One connection, opened now and closed by whoever asked for it.

    For a caller whose whole life is shorter than a pool would be worth: a
    migration script, a suite arranging a row, a one-shot command - or one whose
    closing is the point, as a run held for a change is let go by closing the
    connection that held it. A long-lived process wants `open_pool` instead.

    What the `connection` must be like is the caller's to say, as `open_pool`'s
    is.
    """
    return psycopg.connect(settings.database_url, **dict(connection or {}))


def require_schema_at(
    settings: DatabaseSettings,
    *,
    opening: Callable[[DatabaseSettings, Mapping[str, Any]], psycopg.Connection] = connect
) -> None:
    """Refuses to go on against a database with no schema, asked on a
    connection opened for the question and closed after it.

    For a process that holds no pool, and so is not checked by opening one: the
    write tier opens a connection per change, and would otherwise learn of a
    missing schema at its first change, in the middle of an incident. And for one
    whose pool opens later than it can wait for a database, as the web process's
    does.

    What the database fails is said in the store's words, so that a caller waits
    for one out of reach (`StoreUnavailable`) and for nothing else. One that
    takes longer than `_LONG_ENOUGH_TO_CONNECT` to let the question in is out of
    reach too, and the caller is told so rather than left waiting.
    """
    with translated(), opening(settings, {"connect_timeout": _LONG_ENOUGH_TO_CONNECT}) as conn:
        require_schema(conn)


def connect_from_env() -> psycopg.Connection:
    """One connection, to whichever database the environment names.

    The ambient read, spelled out. A script, a suite or a one-shot command has
    no composition root to be handed its settings by, and pretending otherwise would
    only hide the read inside `connect` where nothing could find it. Named so
    that grepping for who reads the environment finds every one of them.
    """
    return connect(DatabaseSettings())
