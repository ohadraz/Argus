"""A run given back by a worker told to stop, on the queue it was claimed from."""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from contextlib import AbstractContextManager
from datetime import timedelta
from typing import Any, Final

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    calling,
    nothing_was_collected,
    one_record_was_logged,
)
from core import utc_now
from core.models import Alert
from incident_record import Run
from incident_record.repository import incidents, runs
from orchestrator.giving_back import Claims, give_back
from postgres import Connections, RunState, StoreUnavailable, connect_from_env

# Where giving a run back logs from.
THE_GIVER: Final = "orchestrator.giving_back"

# Long enough that nothing here runs out on its own.
A_GENEROUS_LEASE: Final = timedelta(minutes=5)

# How long, in seconds, a database that never answers is waited for here.
A_MOMENT: Final = 0.01

# How long, in seconds, a thread that was let go is waited for: it has one line left to
# write.
LONG_ENOUGH_TO_END: Final = 5.0


@pytest.fixture
def released() -> Iterator[threading.Event]:
    """What lets a connection that never comes be given up on once the test is done,
    and waits for the thread that was waiting for it: one that outlived its test would
    write its last line into the log of the next."""
    there_before = set(threading.enumerate())
    release = threading.Event()

    yield release

    release.set()

    for started in set(threading.enumerate()) - there_before:
        started.join(LONG_ENOUGH_TO_END)


@pytest.mark.component
def test_a_run_being_worked_is_given_back(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, THE_GIVER)

    with connect_from_env() as conn:
        claims = Claims()

        Scenario() \
            .given(
                held := _claimed_through(claims, conn)
            ) \
            .when(
                lambda: give_back(claims, connect_from_env)
            ) \
            .then(all_of(
                _the_run_is(conn, held.id, RunState.QUEUED, handed_back=1),
                one_record_was_logged(caplog, THE_GIVER, logging.INFO, "run given back",
                                      values={"run_id": held.id, "epoch": held.epoch})
            ))


@pytest.mark.component
def test_a_run_that_settled_is_left_settled(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # A worker told to stop between two runs: the last one it claimed is done.
    caplog.set_level(logging.INFO, THE_GIVER)

    with connect_from_env() as conn:
        claims = Claims()

        Scenario() \
            .given(
                held := _claimed_through(claims, conn),
                calling(lambda: runs.finish(conn, held)),
                calling(conn.commit)
            ) \
            .when(
                lambda: give_back(claims, connect_from_env)
            ) \
            .then(all_of(
                _the_run_is(conn, held.id, RunState.DONE, handed_back=0),
                one_record_was_logged(
                    caplog, THE_GIVER, logging.INFO,
                    "run not given back: settled, another claim's, or held for a change",
                    values={"run_id": held.id, "epoch": held.epoch}
                )
            ))


@pytest.mark.component
def test_a_worker_that_never_claimed_a_run_asks_the_database_nothing() -> None:
    taken = Kept[str]()

    Scenario() \
        .given(claims := Claims()) \
        .when(lambda: give_back(claims, _connections_out_of_reach_noted_in(taken))) \
        .then(all_of(
            nothing_was_collected(taken),
            _no_more_claims_are_made(claims)
        ))


@pytest.mark.component
def test_a_database_that_never_answers_is_not_waited_for(
    a_clean_database: None, caplog: pytest.LogCaptureFixture, released: threading.Event
) -> None:
    # The process is killed a few seconds after it is told to stop, and what its
    # telemetry still holds is written out in what is left of them.
    with connect_from_env() as conn:
        claims = Claims()

        Scenario() \
            .given(
                held := _claimed_through(claims, conn)
            ) \
            .when(
                lambda: give_back(claims, _connections_that_never_come_until(released),
                                  within=A_MOMENT)
            ) \
            .then(all_of(
                _the_run_is(conn, held.id, RunState.RUNNING, handed_back=0),
                one_record_was_logged(caplog, THE_GIVER, logging.WARNING,
                                      "run not given back in time, leaving it to its lease")
            ))


@pytest.mark.component
def test_a_database_that_fails_leaves_the_run_to_its_lease(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # Nothing is raised: the process has its telemetry to write out and its signal to
    # end of, whatever became of the run.
    with connect_from_env() as conn:
        claims = Claims()

        Scenario() \
            .given(
                held := _claimed_through(claims, conn)
            ) \
            .when(
                lambda: give_back(claims, _connections_out_of_reach_noted_in(Kept()))
            ) \
            .then(all_of(
                _the_run_is(conn, held.id, RunState.RUNNING, handed_back=0),
                one_record_was_logged(caplog, THE_GIVER, logging.WARNING,
                                      "run could not be given back, leaving it to its lease",
                                      values={"run_id": held.id, "epoch": held.epoch},
                                      failure=StoreUnavailable)
            ))


def _claimed_through(claims: Claims, conn: psycopg.Connection) -> Run:
    """An incident's run, claimed through `claims` and committed, as a worker commits
    its claim."""
    incident_id = incidents.create(conn, Alert(service="kuki-service",
                                               alert_name="HighErrorRate"), at=utc_now())
    runs.enqueue(conn, incident_id)
    held = claims.make(lambda: runs.claim(conn, "worker-told-to-stop", A_GENEROUS_LEASE))
    assert held is not None
    conn.commit()

    return held


def _connections_out_of_reach_noted_in(taken: Kept[str]) -> Connections:
    """Connections to a database that is out of reach, each noted as it is asked for."""
    def connections() -> AbstractContextManager[psycopg.Connection]:
        taken.take("a connection")

        raise StoreUnavailable("the database could not be reached", sqlstate=None)

    return connections


def _connections_that_never_come_until(released: threading.Event) -> Connections:
    def connections() -> AbstractContextManager[psycopg.Connection]:
        released.wait()

        raise StoreUnavailable("the test is done", sqlstate=None)

    return connections


def _the_run_is(conn: psycopg.Connection,
                run_id: str,
                state: RunState,
                *,
                handed_back: int) -> Assertion[Any]:
    def assertion(_given_back: Any) -> bool:
        run = runs.get(conn, run_id)
        found = None if run is None else (run.state, run.handed_back)

        if found != (state, handed_back):
            raise AssertionError(
                f"Expected run [{run_id}] [{state}], given back [{handed_back}] times, got "
                f"(state, times) [{found}]."
            )

        return True

    return assertion


def _no_more_claims_are_made(claims: Claims) -> Assertion[Any]:
    def assertion(_given_back: Any) -> bool:
        def claim() -> Run | None:
            raise AssertionError("Expected no claim made once the worker was told to stop.")

        return claims.make(claim) is None

    return assertion
