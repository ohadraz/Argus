"""Who applies Argus's schema, and what a process that finds none does about it.

The schema is Alembic's, in `migrations/versions/` - `001` is every table there
is, and the alters will be `002` onwards. Applied from here and from nowhere
else: no process that serves requests or drains work touches DDL, so the order
the stack comes up in is nobody's promise to keep.

Two ways in, and only one of them destroys anything. `apply_schema` runs the
chain from wherever the database is - what a deployment that keeps its data
runs. `reset_schema` drops the schema first and runs the chain against nothing,
which is what a development stack and every suite run: while `001` is the
whole chain it can still be edited as though the schema had always said what it
now says, and a database applied by dropping is one that edit reaches. That
licence lasts exactly as long as no deployment outlives a restart, and no
longer.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Final

import psycopg
from psycopg import sql
from psycopg.rows import tuple_row

from postgres.driver import driver_of
from postgres.store import UnitOfWork


def _upgrade_to_head() -> None:
    """Runs the chain, from wherever the database is to wherever it ends.

    Takes no connection and opens its own. Alembic wants a SQLAlchemy connection
    where every caller here holds a psycopg one, and the wrapping that would
    bridge them buys nothing: `env.py` reads the same `DatabaseSettings` those
    connections are opened from, so the two cannot be different databases.

    The configuration is built here rather than read from `alembic.ini`, so that
    the chain is found by the package's own location. A deployment that
    installed `postgres` and never checked this repo out still has its
    migrations; `alembic.ini` exists for the command line, which does not.

    Alembic is imported here rather than at the top of the module, because it is
    an extra: `argus-postgres[migrations]`. Everything else in this file - and
    `require_schema` in particular, which every service reaches on the way up -
    asks the database how far it was taken, which needs no migration tool.
    Imported at module level it would be every service declaring a dependency on
    Alembic in order to check that somebody else had already run it.
    """
    from alembic import command
    from alembic.config import Config

    config = Config()
    config.set_main_option("script_location", str(_THE_MIGRATIONS))
    command.upgrade(config, _THE_LATEST_REVISION)


class SchemaNotApplied(Exception):
    """What a process raises rather than run against a database nobody prepared."""


type RevisionApplied = Callable[[psycopg.Connection], str | None]


def revision_applied(conn: psycopg.Connection) -> str | None:
    """How far down the chain this database has been taken: the revision it was
    left at, or `None` where the chain never ran.

    Alembic's own record of it, written in the transaction that applied the
    revision, so a revision it names is one whose every table is there. Asked of
    that and not of a table: a table says that some revision ran and never which,
    and a release that needs the next one would start on the one before it.

    `to_regclass` before the record is read, because a name that resolves to
    nothing is an answer here and an error there - and an error would have to be
    caught by class and matched by message to be told apart from the database
    being unreachable, which is not the same problem at all.

    Read as a tuple whatever rows the connection hands out: a pool asks on one
    of its own, and the checkpointer's hand out rows by column name.
    """
    with conn.cursor(row_factory=tuple_row) as cursor:
        cursor.execute(f"SELECT to_regclass('{_THE_CHAINS_RECORD}') IS NOT NULL")
        there = cursor.fetchone()

        if there is None or not there[0]:
            return None

        cursor.execute(f"SELECT version_num FROM {_THE_CHAINS_RECORD}")
        row = cursor.fetchone()

    return str(row[0]) if row is not None else None


def require_schema(conn: psycopg.Connection,
                   applied: RevisionApplied = revision_applied) -> None:
    """Refuses to go on against a database without the schema this release needs,
    naming the fix.

    What every service reaches before it serves or drains anything - through
    `open_pool`, which asks before it hands a pool back, or `require_schema_at`
    where there is no pool. Argus applies its schema from a job of its own, so a
    process that finds none, or an older one, has been started out of order
    rather than found a fault - and the useful thing to say is the command, not
    the condition. `no such table: incident`, arriving on whatever route is hit
    first, sends a reader to the schema instead of to the job.

    A database further on than this release needs is accepted: the job runs
    before the new release's processes start, and one of the old release's that
    is restarted in between has to come back.

    The asking is injected because how far a database was taken is a question
    for a database and whether the answer is fatal is not. Only the first needs a
    container.
    """
    found = applied(conn)

    if found is None:
        raise SchemaNotApplied(f"this database has no Argus schema - {_WHAT_APPLIES_IT}")

    if not _reaches(found, THE_REVISION_NEEDED):
        raise SchemaNotApplied(
            f"this database's schema is at revision {found}, and this release needs "
            f"{THE_REVISION_NEEDED} - {_WHAT_APPLIES_IT}"
        )


def _reaches(found: str, needed: str) -> bool:
    """Whether a chain left at `found` has run `needed`. Argus numbers its
    revisions in the order they run, so a revision that is no number is none of
    its own: the database is another application's."""
    return found.isdecimal() and int(found) >= int(needed)


def apply_schema(work: UnitOfWork) -> None:
    """Runs the chain from wherever the database is to its head, dropping
    nothing.

    What the job does unless told to destroy (`apps.schema`), and the only
    thing a database somebody minds losing may have done to it: an empty
    database gets every table, and one already at the head is left as it is,
    rows and all.

    `work` is the database being applied to, asked nothing: the chain opens a
    connection of its own (`_upgrade_to_head`), to the database the same
    `DatabaseSettings` name. Taken all the same, so the two ways in are called alike
    and a caller cannot tell from the signature which one destroys.
    """
    _upgrade_to_head()


def reset_schema(work: UnitOfWork) -> None:
    """Throws the schema away and runs the chain against what is left.

    What a development stack applies the schema with - the job, told to
    destroy (`apps.schema --destroy`) - and what every suite does on its way
    in. The drop goes first while `001` is still the whole chain: a revision
    that has only ever run against an empty database is one that can be
    edited, and the drop is what keeps that true. It goes when the first `002`
    lands, and the development stack applies as a deployment does.

    Dropping takes `alembic_version` with it, which is the point: the chain is
    then applied from nothing rather than found to be already at head.

    It empties the tables as a consequence, which is the other half. Emptying
    between tests happens *after* each test, so that a failure leaves its rows
    to be read - which means a run that was killed leaves its last test's rows
    for the next run's first test to find. Starting from nothing is what makes
    the manner of the previous run's death stop mattering.

    Here rather than in a conftest because naming the schema is exactly what
    this exists to spare its callers, and four suites naming it would be four
    places to fix on the day it is no longer `public`.

    Bounded by a lock timeout, because the drop waits for whatever holds a
    table rather than failing on it. Anything still connected to an adopted
    container - a worker a killed run left behind, a suite someone started in
    another terminal - would otherwise stop this at the first statement of a
    session-scoped fixture, before pytest has printed a line, and a run hung
    with no output is the hardest kind of failure to place. Given a bound it
    says which statement waited and for how long.
    """
    conn = driver_of(work)

    with conn.cursor() as cursor:
        cursor.execute(sql.SQL("SET LOCAL lock_timeout = {}").format(
            sql.Literal(f"{_SECONDS_TO_WAIT_FOR_A_LOCK}s")
        ))
        cursor.execute("DROP SCHEMA public CASCADE")
        cursor.execute("CREATE SCHEMA public")
    conn.commit()

    _upgrade_to_head()


# How long the reset waits for a table somebody else is holding. Long enough
# to outlast a connection on its way out - a process that has just been killed
# still holds its locks until the server notices - and short enough that a
# suite blocked behind a live one reports it while somebody is still watching.
_SECONDS_TO_WAIT_FOR_A_LOCK: Final = 10

# The revision this release's statements need: the last of the chain it ships.
# Raised in the change that adds a revision, and a case holds it to the chain's
# end. Spelled here rather than read from the chain, which needs Alembic to read
# and which no service installs.
THE_REVISION_NEEDED: Final = "001"

# Where Alembic writes down how far a database was taken, by its own name for it.
_THE_CHAINS_RECORD: Final = "alembic_version"

# Where the chain lives, found from this package rather than from a checkout -
# `alembic.ini` says the same thing for the command line's benefit, and is the
# copy that goes stale if these ever disagree.
_THE_MIGRATIONS: Final = Path(__file__).parent / "migrations"

# As far as the chain goes. Alembic's own word for it, named because it is the
# vocabulary of a tool rather than a sentence of ours.
_THE_LATEST_REVISION: Final = "head"

# How a process tells somebody to apply the schema. Named here because every
# process that refuses would otherwise write its own version of one sentence,
# and the sentence is the whole value of the refusal. The job itself, which drops
# nothing: the session of that name drops the schema first, and the database a
# process is refused by may be somebody else's.
_THE_JOB: Final = "apps.schema"
_WHAT_APPLIES_IT: Final = f"apply it with `uv run python -m {_THE_JOB}`"
