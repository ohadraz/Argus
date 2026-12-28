"""Writes on a unit of work that land together or not at all.

Where the unit has no transaction open, the block is the transaction, and is
committed where it ends - the worker settles a run so, on a connection whose
claim and fence have each committed already. Inside an open one it is a
savepoint: given up, it takes only its own writes; kept, it commits with the
rest of the unit, or is rolled back with it. Either way a failure of the
database inside it is said in the store's words.
"""

from __future__ import annotations

from contextlib import suppress

import psycopg
import pytest
from argus_testkit import Assertion, Scenario, all_of, an_error_was_raised, attempting
from postgres import StoreError, atomic, connect_from_env


@pytest.mark.integration
def test_an_atomic_block_on_a_unit_with_nothing_open_is_committed_where_it_ends(
        a_clean_database: None) -> None:
    # The unit is rolled back after the block, and the block's write stands: it
    # was the transaction, and committed, with no commit of the caller's.
    a_reader = "kept-alone"

    Scenario() \
        .when(
            lambda: _a_unit_rolled_back_after_an_atomic_block_alone(a_reader)
        ) \
        .then(
            _the_readers_committed_are([a_reader])
        )


@pytest.mark.integration
def test_an_atomic_block_inside_an_open_unit_is_rolled_back_with_it(
        a_clean_database: None) -> None:
    # A savepoint there: what it keeps waits for the unit's own commit, and a
    # unit rolled back takes it too.
    dont_care_before, dont_care_inside = "written-before", "kept-inside"

    Scenario() \
        .when(
            lambda: _an_open_unit_rolled_back_after_an_atomic_block(
                before=dont_care_before, inside=dont_care_inside
            )
        ) \
        .then(
            _the_readers_committed_are([])
        )


@pytest.mark.integration
def test_an_atomic_block_given_up_inside_an_open_unit_takes_only_its_own_writes(
        a_clean_database: None) -> None:
    before, inside, after = "kept-before", "given-up-inside", "kept-after"

    Scenario() \
        .when(
            lambda: _an_open_unit_with_an_atomic_block_given_up(
                before=before, inside=inside, after=after
            )
        ) \
        .then(
            _the_readers_committed_are([after, before])
        )


@pytest.mark.integration
def test_an_atomic_block_the_database_failed_is_said_as_the_store_failing(
        a_clean_database: None) -> None:
    # Said where the block ends: a caller that settles inside one asks the
    # store's word whether the run was lost, never the driver's.
    Scenario() \
        .when(
            attempting(_an_atomic_block_the_database_refused)
        ) \
        .then(all_of(
            an_error_was_raised(StoreError),
            _caused_by_a(psycopg.errors.UndefinedTable)
        ))


def _a_unit_rolled_back_after_an_atomic_block_alone(reader: str) -> None:
    """A unit of work with nothing open whose one write is an atomic block's -
    and which is rolled back once the block has ended."""
    with connect_from_env() as conn:
        with atomic(conn):
            _a_cursor_kept_by(conn, reader)

        conn.rollback()


def _an_open_unit_rolled_back_after_an_atomic_block(*, before: str, inside: str) -> None:
    """A unit of work that writes `before`, keeps `inside` in an atomic block -
    and is rolled back."""
    with connect_from_env() as conn:
        _a_cursor_kept_by(conn, before)

        with atomic(conn):
            _a_cursor_kept_by(conn, inside)

        conn.rollback()


def _an_open_unit_with_an_atomic_block_given_up(*, before: str, inside: str, after: str) -> None:
    """A unit of work that keeps a cursor for `before`, keeps one for `inside`
    in an atomic block that raises, then keeps one for `after` - and is
    committed."""
    with connect_from_env() as conn:
        _a_cursor_kept_by(conn, before)

        with suppress(RuntimeError), atomic(conn):
            _a_cursor_kept_by(conn, inside)
            raise RuntimeError("what gives the block up")

        _a_cursor_kept_by(conn, after)
        conn.commit()


def _an_atomic_block_the_database_refused() -> None:
    with connect_from_env() as conn, atomic(conn):
        conn.execute("SELECT * FROM a_table_nobody_made")


def _a_cursor_kept_by(conn: psycopg.Connection, reader: str) -> None:
    """A row in a table nothing else in these tests writes."""
    conn.execute("INSERT INTO event_cursor (reader, seq) VALUES (%s, 0)", (reader,))


def _the_readers_committed_are(expected: list[str]) -> Assertion[object]:
    """Who keeps a cursor, asked on a connection of its own - so only what was
    committed can be seen."""
    def assertion(_result: object) -> bool:
        with connect_from_env() as conn, conn.cursor() as cursor:
            cursor.execute("SELECT reader FROM event_cursor ORDER BY reader")
            seen = [reader for (reader,) in cursor.fetchall()]

        if seen != expected:
            raise AssertionError(
                f"Expected the unit to commit the cursors kept by {expected}, and "
                f"another connection sees {seen}."
            )

        return True

    return assertion


def _caused_by_a(expected: type[Exception]) -> Assertion[BaseException | None]:
    def assertion(error: BaseException | None) -> bool:
        cause = error.__cause__ if error is not None else None

        if not isinstance(cause, expected):
            raise AssertionError(
                f"Expected the store's error to keep a [{expected.__name__}] from the "
                f"driver as its cause, and it keeps [{cause!r}]."
            )

        return True

    return assertion
