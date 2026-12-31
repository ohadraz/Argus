"""The database a suite runs against, and its state between cases - one answer
for every suite that needs one, since several answers to that question would be
several ways for a suite to be dirty.

A pytest plugin, loaded wherever this kit is installed - which is where a
suite's `dev` group names it - and imposing nothing there: no fixture here is
autouse, so a suite's unit cases start no container. A suite that wants every
case on a clean database says so in its own conftest, with an autouse fixture of
its own that asks for `a_clean_database`.

A suite that asks for `postgres` names the nox session that gives it a compose
project of its own, as a session-scoped `this_suites_session` - the session the
refusal of the e2e stack's project tells a reader to run instead.

A kit of its own rather than part of `argus_testkit`, which depends on nothing in
this workspace: this one reaches `postgres` for the schema and the connection,
and the kit every suite is written in would otherwise install a database driver
and the kernel with it.
"""

from __future__ import annotations

import subprocess
from collections.abc import Iterator
from typing import Final

import pytest
from argus_testkit import refuse_the_e2e_stacks_project
from postgres import connect_from_env, reset_schema
from psycopg import sql

# The compose service a suite brings up, and what it takes down.
_POSTGRES: Final = "postgres"
# What postgres depends on in docker-compose.yml, so `up` starts it with
# postgres and the teardown names it too - or it outlives the suite.
_ITS_CLOCK: Final = "sim-clock"


@pytest.fixture(scope="session")
def postgres(this_suites_session: str) -> Iterator[None]:
    """The database, up for the whole suite with the schema applied, and taken
    down after it.

    Started from an empty schema rather than an adopted one: the container may
    be a previous run's, and a run that was killed left its rows behind - and a
    fresh clone's volume holds no schema at all, so a suite that assumed one
    would pass or fail on the history of the machine it ran on.

    Refused in the e2e stack's compose project, where the reset would empty the
    database a running stack's worker is attached to. Takes down only the
    database on the way out - removed, not just stopped, as a stopped container
    keeps its project's network and Docker has only so many to give - so a
    project shared by mistake still keeps its other services.
    """
    refuse_the_e2e_stacks_project(this_suites_session)
    subprocess.run(["docker", "compose", "up", "-d", "--wait", _POSTGRES], check=True)

    try:
        with connect_from_env() as conn:
            reset_schema(conn)

        yield
    finally:
        subprocess.run(["docker", "compose", "down", _POSTGRES, _ITS_CLOCK], check=True)


@pytest.fixture
def a_clean_database(postgres: None) -> Iterator[None]:
    """Empties every table after each test that asks for it.

    After rather than before, so that a test which failed leaves nothing behind
    for the next one to trip over - and so the rows are still there to look at
    while the failure is being read.

    What to empty is asked of the database instead of listed here. A list would
    be a second statement of the schema, and the day a table is added the suite
    would keep passing while quietly leaking its rows into the next test.

    All but the migration chain's own record of how far it has run: emptied, the
    database would be one no process starts on, with every table still in it.
    """
    yield

    with connect_from_env() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                       "AND tablename <> 'alembic_version'")
        tables = [name for (name,) in cursor.fetchall()]

        if tables:
            cursor.execute(
                sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(
                    sql.SQL(", ").join(sql.Identifier(table) for table in tables)
                )
            )

        conn.commit()
