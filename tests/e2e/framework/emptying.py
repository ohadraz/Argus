"""Argus's own record of earlier incidents, emptied before the next one.

The steps that put Argus back to a stack's first moment, shared by the suite's
teardown and the recorder, so a recording is captured in the world the case
replaying it starts in. Every table but the rates is emptied between two cases,
and a recording captured beside an earlier one's rows is captured in a world no
case arranges: a change the earlier walk made still reads as standing on its
subject, and the next walk is refused the same subject and escalates.

Each step waits for what is still writing before it removes anything, and says
so loudly when that never stops - the incident that pays for a skipped wait is
a later one, on evidence it never arranged.
"""

from __future__ import annotations

import time
from contextlib import closing

from code_host.github import GitHubReads, GitHubReadSettings
from core.embedding import collection_for
from incident_memory import IncidentMemorySettings, UnreadableRecord, get_undelivered
from mitigation import MitigationSettings
from postgres import connect_from_env
from psycopg import sql
from psycopg.errors import DeadlockDetected, LockNotAvailable
from repository_index import IndexSettings
from repository_index.records import get as the_index_recorded_for
from target_repository import CodeSearch, RepositorySettings
from vector_store_qdrant import QdrantSettings
from vector_store_qdrant.indexing import a_client_for_filling_at

from tests.e2e.framework.argus import INVESTIGATION_TIMEOUT_SECONDS, THE_INDEX_CATCHES_UP_SECONDS
from tests.framework.repository import the_shops_repository

# How long a withdrawn walk may still take to stop.
#
# Withdrawal is asked before a node runs, so the wait is one node's worth: the
# node already in flight when the button was pressed runs to its own end.
# Mitigation's verification is the longest of those by the clock, but it asks
# the question inside its own wait and stops within a poll of it - which leaves
# an investigation as the longest thing that cannot be interrupted, and the
# framework already derives that bound from the settings.
#
# Derived rather than chosen, so the day a setting moves this moves with it.
# Nothing is expected to come near it: under replay a withdrawn walk stops in
# under a second, and reaching this bound is what a wedged stack looks like.
SETTLING_TIMEOUT_SECONDS = max(
    INVESTIGATION_TIMEOUT_SECONDS,
    MitigationSettings().mitigation_verification_timeout_seconds
)
SETTLING_POLL_SECONDS = 0.5

# How many times the tables are emptied before a deadlock is let through. The
# stack's worker asks for a run on a poll of its own while they are emptied, and
# its claim and the emptying take their locks in opposite orders; Postgres ends
# one of the two, and the other goes through. Ended, the emptying is the same
# statement a moment later.
_TRIES_THROUGH_A_DEADLOCK = 3

# The tables that are not emptied. The rates are fetched from outside and cached
# here, and they do not change between incidents - emptying them would send the
# next incident back out to the source for the same figures. And how far the schema
# was taken, which every service asks as it starts: emptied, one started again in
# the middle of a run would refuse a database with every table in it.
_KEPT_TABLES = ("exchange_rate", "alembic_version")

# More records than one case's walks ever file, which is one per incident. Only
# whether any are waiting is asked, and which ones is what a failure names.
_AS_MANY_AS_A_CASE_FILES = 100

# Who the waiting is read as: a reader that parks nothing, so a record the
# stack's deliverer parked is waiting still to it - and one left behind fails
# loudly here rather than passing for delivered.
_A_READER_THAT_PARKS_NOTHING = "the e2e teardown"


def every_reader_caught_up() -> None:
    """Waits until every reader of the event log has reached its end.

    The worker is not the only long-lived process writing here. The relay and
    the intent reader each read the same incident on a poll loop of their own:
    a line the relay has read but not yet said is an `incident_reference`
    insert, and a message the intent reader has read but not yet understood is
    an event, that lands after the tables are emptied, against an incident that
    no longer exists. That is a foreign key violation, which no wait mends. The
    relay tries the line a few times more and then ends - so it does not merely
    lose a message, it is down for the rest of the run, and every later incident
    waits for messages nobody is left to post - and the intent reader keeps its place
    in front of one and tries it again on every look, so every later incident
    waits behind a message that can never be understood.
    """
    deadline = time.monotonic() + SETTLING_TIMEOUT_SECONDS

    while True:
        behind = _the_lines_the_slowest_reader_has_not_reached()

        if behind == 0:
            return

        if time.monotonic() >= deadline:
            raise AssertionError(
                f"A reader was still [{behind}] line(s) behind the event log "
                f"[{SETTLING_TIMEOUT_SECONDS}s] after every run stopped. "
                f"Emptying the tables now would kill it on a foreign key to an "
                f"incident about to be removed.\n{_what_the_database_is_doing()}"
            )

        time.sleep(SETTLING_POLL_SECONDS)


def every_record_was_delivered() -> None:
    """Waits until every record a walk filed is in long-term memory.

    The deliverer is the last long-lived process writing about an incident: it
    reads a filed record and then puts it in the store. One still on its way
    when the collection is dropped puts it back, holding the record of an
    incident that is over - and the next walk recalls it, from a store neither
    incident mentions. Before the tables are emptied rather than before the
    drop: the rows are what this reads, and emptying them first would make a
    record in flight look delivered.

    A record is marked delivered only once the store holds it, so nothing left
    waiting means nothing left in flight.
    """
    model = IncidentMemorySettings().incident_memory_embedding_model
    deadline = time.monotonic() + SETTLING_TIMEOUT_SECONDS

    while True:
        with connect_from_env() as conn:
            # One that cannot be read is waiting too, as its incident. Waiting
            # for the collection the stack's deliverer fills, which is the one
            # dropped by `long_term_memory_was_forgotten`.
            waiting = [filed.incident_id if isinstance(filed, UnreadableRecord)
                       else filed.record.incident_id
                       for filed in get_undelivered(conn, limit=_AS_MANY_AS_A_CASE_FILES,
                                                    deliverer=_A_READER_THAT_PARKS_NOTHING,
                                                    embedded_with=model)]

        if not waiting:
            return

        if time.monotonic() >= deadline:
            raise AssertionError(
                f"The records of {waiting} were still waiting to be delivered "
                f"[{SETTLING_TIMEOUT_SECONDS}s] after every run stopped. Dropping "
                f"the collection now would leave the deliverer to put them back, "
                f"for the next incident to recall.\n{_what_the_database_is_doing()}"
            )

        time.sleep(SETTLING_POLL_SECONDS)


def every_table_was_emptied() -> None:
    """Empties every table Argus keeps, the rates excepted.

    What to empty is asked of the database rather than listed here: a list
    would be a second statement of the schema, and the day a table is added
    the next incident would quietly read the last one's rows.

    Tried again where Postgres ended it to break a deadlock with the worker's
    claim (`_TRIES_THROUGH_A_DEADLOCK`). And never waiting on a lock longer
    than a stack takes to settle: one held that long is a transaction somebody
    left open, and an emptying that waited it out would hold every case after
    it - so it fails, saying who holds what.
    """
    for tried in range(1, _TRIES_THROUGH_A_DEADLOCK + 1):
        try:
            _every_table_emptied_once()
        except DeadlockDetected:
            if tried == _TRIES_THROUGH_A_DEADLOCK:
                raise

            time.sleep(SETTLING_POLL_SECONDS)
        except LockNotAvailable as refused:
            raise AssertionError(
                f"The tables could not be emptied: a lock they need was still held "
                f"[{SETTLING_TIMEOUT_SECONDS}s] after every run stopped.\n"
                f"{_what_the_database_is_doing()}"
            ) from refused
        else:
            return


def _every_table_emptied_once() -> None:
    with connect_from_env() as conn, conn.cursor() as cursor:
        cursor.execute(
            sql.SQL("SET lock_timeout = {}").format(
                sql.Literal(f"{SETTLING_TIMEOUT_SECONDS}s")
            )
        )
        cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        tables = [
            name for (name,) in cursor.fetchall() if name not in _KEPT_TABLES
        ]

        if tables:
            cursor.execute(
                sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(
                    sql.SQL(", ").join(sql.Identifier(table) for table in tables)
                )
            )

        conn.commit()


def long_term_memory_was_forgotten() -> None:
    """Drops the collection this stack remembers incidents in.

    The one piece of an incident's state that outlives Postgres. A record
    written for one incident is a record the next walk recalls, which would
    couple two incidents through a store neither of them mentions.

    Dropped rather than emptied: an absent collection reads as an empty corpus
    everywhere above the store, and the first write makes it again. Its marks
    go with the tables, emptied just before it - so no mark outlives the
    collection it says something about.
    """
    settings = IncidentMemorySettings()

    store = a_client_for_filling_at(QdrantSettings().qdrant_url)

    try:
        store.delete_collection(collection_for(settings.incident_memory_collection,
                                               settings.incident_memory_embedding_model))
    finally:
        store.close()


def the_index_describes_what_is_deployed() -> None:
    """Waits until the index's row says its passages describe the commit the
    deployed branch points at, and says so loudly if it never does.

    Emptying the tables took the row, and the catch-up loop rebuilds it in its
    own time - so the next Code-Fix would otherwise be told the index was never
    built, if it asked before the loop woke.

    The row is written only once a pass has finished (`index_repository`), so a
    row at that commit is an index that is whole. The commit is asked of the
    repository through the adapter the index reads it with, so a stack pointed
    at the real repository is waited for as one pointed at the double is.

    Not where the deployment keeps no index: under `CODE_SEARCH=grep` the loop
    records no row, and waiting for one would fail on a mechanism that stack
    does not have - as Code-Fix asks nothing of it there either.
    """
    if RepositorySettings().code_search is CodeSearch.GREP:
        return

    repository = the_shops_repository()

    with closing(GitHubReads(GitHubReadSettings())) as code_host:
        deployed = code_host.head_of(repository.deployed_branch, repository=repository.name)

    recipe = IndexSettings().recipe(repository)
    deadline = time.monotonic() + THE_INDEX_CATCHES_UP_SECONDS

    while True:
        with connect_from_env() as conn:
            recorded = the_index_recorded_for(conn, repository.name, recipe)

        indexed = recorded.indexed_sha if recorded is not None else None

        if indexed == deployed:
            return

        if time.monotonic() >= deadline:
            raise AssertionError(
                f"Expected the index to describe [{deployed}], where "
                f"[{repository.deployed_branch}] points, within "
                f"[{THE_INDEX_CATCHES_UP_SECONDS}s] of its row being emptied, and "
                f"it describes [{indexed!r}]. The next Code-Fix would be told the "
                f"index is not current, and answered differently from its recording."
            )

        time.sleep(SETTLING_POLL_SECONDS)


def _the_lines_the_slowest_reader_has_not_reached() -> int:
    """How far the slowest reader of the event log still is from its end.

    Counted against every cursor rather than the relay's own name, so a second
    reader added tomorrow is waited for without this being edited. A log with
    events and no cursor at all is fully behind: no reader has looked yet,
    which is not the same as having nothing to do.
    """
    with connect_from_env() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT COALESCE(MAX(seq), 0) FROM incident_event")
        (published,) = cursor.fetchone() or (0,)

        cursor.execute("SELECT COALESCE(MIN(seq), 0) FROM event_cursor")
        (read,) = cursor.fetchone() or (0,)

    return max(int(published) - int(read), 0)


def _what_the_database_is_doing() -> str:
    """Every other session on the database, as Postgres sees it: who it is, what
    it is waiting for, how long its transaction has been open and what it last
    ran - what a wait that gave up needs to say which process it waited on.

    Read on a connection of its own, and said rather than raised where it cannot
    be read: it explains a failure, and must not replace it.
    """
    try:
        with connect_from_env() as conn, conn.cursor() as cursor:
            cursor.execute(
                "SELECT pid, application_name, state, wait_event_type, wait_event, "
                "now() - xact_start, left(query, 200) "
                "FROM pg_stat_activity "
                "WHERE datname = current_database() AND pid <> pg_backend_pid() "
                "ORDER BY xact_start NULLS LAST"
            )
            sessions = cursor.fetchall()
    except Exception as unread:
        return f"What the database was doing could not be read: {unread!r}"

    return "What the database was doing:\n" + "\n".join(
        f"  pid [{pid}] [{application}] [{state}] waiting on [{kind}/{event}] "
        f"in a transaction open [{open_for}]: [{query}]"
        for pid, application, state, kind, event, open_for, query in sessions
    )
