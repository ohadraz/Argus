"""Making a pass alone: who has the lock, who is refused or waits, and when it is free
again.

Against a real Postgres, because each of these is the database's to keep: that a lock
one session holds is refused to another, that it outlives the holder's commits and
rollbacks, and that it is gone with the session. A stand-in would answer as its author
expected.

A pass gives the lock back however it ended. The connection it held it on goes back to a
pool and lives on, so a lock kept is one no later pass ever has.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any, Final

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    one_record_was_logged,
    the_answer_was,
    the_same_error_reached_the_caller,
)
from postgres import Alone, UnitOfWork, alone, alone_in_turn, connect_from_env

SOME_PASS = Alone.INDEXING
ANOTHER_PASS = Alone.RELAYING

# A statement Postgres refuses as it runs, aborting the transaction it is in.
A_STATEMENT_THE_DATABASE_REFUSES = "SELECT 1 / 0"

# A table a pass is making when it fails.
HALF_DONE: Final = "half_done"

# Another copy of the process looks again within seconds, and one that went without a
# goodbye may not keep it from its passes for much longer.
THE_LONGEST_A_HOLDER_GONE_MAY_BE_WAITED_FOR = 60

type _Hold = Callable[[UnitOfWork, Alone], AbstractContextManager[Any]]

EACH_HOLD = [
    pytest.param(alone, id="where-it-is-free"),
    pytest.param(alone_in_turn, id="in-its-turn")
]


@pytest.mark.integration
@pytest.mark.parametrize("hold", EACH_HOLD)
def test_a_pass_one_copy_is_making_is_refused_to_another_at_once(
        hold: _Hold, a_clean_database: None) -> None:
    # Refused and not made to wait: what it would do is being done, and its next
    # look is soon.
    with connect_from_env() as one, connect_from_env() as another, hold(one, SOME_PASS):
        Scenario() \
            .when(lambda: _has_it_to_itself(another, SOME_PASS)) \
            .then(the_answer_was(expected=False))


@pytest.mark.integration
@pytest.mark.parametrize("hold", EACH_HOLD)
def test_a_pass_that_ended_leaves_its_turn_to_another(
        hold: _Hold, a_clean_database: None) -> None:
    with connect_from_env() as one, connect_from_env() as another:
        Scenario() \
            .given(calling(lambda: _a_pass(one, hold))) \
            .when(lambda: _has_it_to_itself(another, SOME_PASS)) \
            .then(the_answer_was(expected=True))


@pytest.mark.integration
def test_one_pass_keeps_no_other_kind_from_being_made(a_clean_database: None) -> None:
    # The relay would say nothing for as long as an index is being built.
    with connect_from_env() as one, connect_from_env() as another, alone(one, SOME_PASS):
        Scenario() \
            .when(lambda: _has_it_to_itself(another, ANOTHER_PASS)) \
            .then(the_answer_was(expected=True))


@pytest.mark.integration
def test_a_pass_refused_its_turn_leaves_it_with_whoever_has_it(a_clean_database: None) -> None:
    # The refused one gives nothing back. One that did would free the lock of a pass
    # still being made.
    with (connect_from_env() as one, connect_from_env() as refused,
          connect_from_env() as a_third, alone(one, SOME_PASS)):
        Scenario() \
            .given(calling(lambda: _has_it_to_itself(refused, SOME_PASS))) \
            .when(lambda: _has_it_to_itself(a_third, SOME_PASS)) \
            .then(the_answer_was(expected=False))


@pytest.mark.integration
@pytest.mark.parametrize("hold", EACH_HOLD)
def test_a_pass_that_failed_in_the_database_gives_its_turn_back_and_says_why(
        hold: _Hold, a_clean_database: None) -> None:
    # A statement the database refused leaves the session's transaction aborted, and an
    # unlock asked inside it is refused as well. Then the error said is the unlock's
    # rather than the one that ended the pass, and the lock stays with a pooled
    # connection that goes on living.
    with connect_from_env() as one, connect_from_env() as another:
        Scenario() \
            .when(attempting(lambda: _a_pass(one, hold, doing=_what_the_database_refuses))) \
            .then(all_of(
                an_error_was_raised(psycopg.errors.DivisionByZero),
                _it_is_free_for(another)
            ))


@pytest.mark.integration
@pytest.mark.parametrize("hold", EACH_HOLD)
def test_a_pass_that_failed_as_its_connection_was_lost_says_why_it_failed(
        hold: _Hold, a_clean_database: None, caplog: pytest.LogCaptureFixture) -> None:
    # Giving the lock back fails too, and that failure says only that there was no
    # connection: whoever reads it would not learn what went wrong in the pass. So it is
    # logged and not raised.
    some_failure = RuntimeError("the pass failed")

    def lost_and_then_failing(conn: psycopg.Connection) -> None:
        conn.close()
        raise some_failure

    with connect_from_env() as one, connect_from_env() as another:
        Scenario() \
            .when(attempting(lambda: _a_pass(one, hold, doing=lost_and_then_failing))) \
            .then(all_of(
                the_same_error_reached_the_caller(some_failure),
                one_record_was_logged(
                    caplog, "postgres.taking_turns", logging.WARNING,
                    "a pass's turn could not be given back, so its connection is closed",
                    values={"pass": SOME_PASS.name.lower()}, failure=psycopg.Error
                ),
                _it_becomes_free_for(another)
            ))


@pytest.mark.integration
@pytest.mark.parametrize("hold", EACH_HOLD)
def test_what_a_failed_pass_had_half_done_is_not_kept_by_giving_its_turn_back(
        hold: _Hold, a_clean_database: None) -> None:
    # The unlock is committed, and so would be whatever the pass had written and not
    # committed when it failed.
    some_failure = RuntimeError("the pass failed")

    def failing_half_way(conn: psycopg.Connection) -> None:
        conn.execute(f"CREATE TEMPORARY TABLE {HALF_DONE} ()")
        raise some_failure

    with connect_from_env() as one:
        Scenario() \
            .when(attempting(lambda: _a_pass(one, hold, doing=failing_half_way))) \
            .then(all_of(
                the_same_error_reached_the_caller(some_failure),
                _nothing_half_done_was_kept(one)
            ))


@pytest.mark.integration
@pytest.mark.parametrize("hold", EACH_HOLD)
def test_a_connection_that_cannot_give_the_turn_back_is_closed(
        hold: _Hold, a_clean_database: None) -> None:
    # The pass ends well and leaves a refused statement behind it, so the unlock is
    # refused. Left open, the connection goes back to its pool with the lock held, and
    # nobody makes this pass again for as long as the process lives.
    def swallowing_a_refusal(conn: psycopg.Connection) -> None:
        attempting(lambda: _what_the_database_refuses(conn))()

    with connect_from_env() as one, connect_from_env() as another:
        Scenario() \
            .when(attempting(lambda: _a_pass(one, hold, doing=swallowing_a_refusal))) \
            .then(all_of(
                an_error_was_raised(psycopg.errors.InFailedSqlTransaction),
                _it_is_closed(one),
                _it_becomes_free_for(another)
            ))


@pytest.mark.integration
def test_whoever_waits_its_turn_is_not_let_in_while_another_has_it(
        a_clean_database: None, caplog: pytest.LogCaptureFixture) -> None:
    # The database is told to end a wait at once, so that waiting is an error here and
    # not a pause. The wait is said, or a process that is waiting looks like one that
    # hangs.
    caplog.set_level(logging.INFO)

    with (connect_from_env() as one, _a_connection_that_waits_for_nobody() as another,
          alone(one, SOME_PASS)):
        Scenario() \
            .when(attempting(lambda: _a_pass(another, alone_in_turn))) \
            .then(all_of(
                an_error_was_raised(psycopg.errors.LockNotAvailable),
                one_record_was_logged(caplog, "postgres.taking_turns", logging.INFO,
                                      "waiting for another pass to end",
                                      values={"pass": SOME_PASS.name.lower()})
            ))


@pytest.mark.integration
@pytest.mark.parametrize("hold", EACH_HOLD)
def test_a_holder_gone_without_a_goodbye_is_found_out_within_a_minute(
        hold: _Hold, a_clean_database: None) -> None:
    # A host that lost its power closes nothing. Left to the system, the database asks
    # after two hours, and nobody else makes the pass until then.
    with connect_from_env() as one, hold(one, SOME_PASS):
        Scenario() \
            .when(lambda: _seconds_until_it_is_taken_for_gone(one)) \
            .then(_it_is_no_longer_than(THE_LONGEST_A_HOLDER_GONE_MAY_BE_WAITED_FOR))


@pytest.mark.integration
def test_one_still_waiting_its_turn_is_found_out_as_soon(a_clean_database: None) -> None:
    # The database gives the lock to whoever is next, gone or not. So what tells it that
    # one is gone has to be set before the wait and not after it.
    with (connect_from_env() as one, _a_connection_that_waits_for_nobody() as another,
          alone(one, SOME_PASS)):
        Scenario() \
            .given(calling(attempting(lambda: _a_pass(another, alone_in_turn))),
                   calling(another.rollback)) \
            .when(lambda: _seconds_until_it_is_taken_for_gone(another)) \
            .then(_it_is_no_longer_than(THE_LONGEST_A_HOLDER_GONE_MAY_BE_WAITED_FOR))


def _nothing(_: psycopg.Connection) -> None:
    """What a pass does that found nothing to do."""


def _what_the_database_refuses(conn: psycopg.Connection) -> None:
    conn.execute(A_STATEMENT_THE_DATABASE_REFUSES)


def _a_pass(conn: psycopg.Connection,
            hold: _Hold,
            *,
            doing: Callable[[psycopg.Connection], None] = _nothing) -> None:
    """One pass made on `conn`, `doing` what the case says while it has its turn."""
    with hold(conn, SOME_PASS):
        doing(conn)


def _has_it_to_itself(conn: psycopg.Connection, which: Alone) -> bool:
    """What a copy asking for `which` on `conn` is told, given back at once."""
    with alone(conn, which) as ours:
        return ours


def _a_connection_that_waits_for_nobody() -> psycopg.Connection:
    """A connection on which a wait for a lock is refused as soon as it starts."""
    conn = connect_from_env()
    conn.execute("SET lock_timeout = '1ms'")
    conn.commit()

    return conn


def _it_is_free_for(conn: psycopg.Connection) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if not _has_it_to_itself(conn, SOME_PASS):
            raise AssertionError(
                "Expected another copy to have its turn once the pass was over, and it was "
                "refused - so no later pass is ever made."
            )

        return True

    return assertion


def _it_becomes_free_for(conn: psycopg.Connection) -> Assertion[object]:
    """That it is free once the database has ended the closed connection's session, which
    it does a moment after the connection is closed: so this waits, and not for good."""
    def assertion(_: object) -> bool:
        conn.execute("SET lock_timeout = '10s'")
        conn.commit()

        try:
            _a_pass(conn, alone_in_turn)
        except psycopg.errors.LockNotAvailable as still_held:
            raise AssertionError(
                "Expected another copy to have its turn once the connection was closed, and "
                "ten seconds later it was still held."
            ) from still_held

        return True

    return assertion


def _nothing_half_done_was_kept(conn: psycopg.Connection) -> Assertion[object]:
    def assertion(_: object) -> bool:
        found = conn.execute("SELECT to_regclass(%s) IS NOT NULL", (HALF_DONE,)).fetchone()
        conn.commit()

        if found != (False,):
            raise AssertionError(
                f"Expected what the failed pass had not committed to be undone, and the table "
                f"it was making, [{HALF_DONE}], was kept."
            )

        return True

    return assertion


def _it_is_closed(conn: psycopg.Connection) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if not conn.closed:
            raise AssertionError(
                "Expected the connection that could not give the lock back to be closed, and "
                "it is open."
            )

        return True

    return assertion


def _seconds_until_it_is_taken_for_gone(conn: psycopg.Connection) -> int:
    """How long the database lets the other end of `conn` be silent before it ends the
    session, as this session is set."""
    row = conn.execute("SELECT current_setting('tcp_keepalives_idle')::int, "
                       "       current_setting('tcp_keepalives_interval')::int, "
                       "       current_setting('tcp_keepalives_count')::int").fetchone()
    conn.commit()

    if row is None:
        raise AssertionError("Expected the session's keepalive settings, got no row.")

    quiet, between_asking, unanswered = row

    return int(quiet + between_asking * unanswered)


def _it_is_no_longer_than(seconds: int) -> Assertion[int]:
    def assertion(found: int) -> bool:
        if not 0 < found <= seconds:
            raise AssertionError(
                f"Expected a holder that is gone to be found out within [{seconds}] seconds, "
                f"and this session is ended after [{found}]."
            )

        return True

    return assertion
