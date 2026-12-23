"""What a caller holds of Argus's database, and what it is told when the database
fails it.

A caller outside the record holds a unit of work, which it may commit or roll
back and nothing else: the statements are the record's to make. What it is told
of a failure is the store's word rather than the driver's - unavailable for now,
which a loop sleeps off, or failed - with the driver's own error kept beneath it
as its cause, and the database's SQLSTATE carried up. A write refused because its
run was taken back is no failure of the store's: it is said as the run lost,
however the driver raised it.
"""

from __future__ import annotations

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_same_error_reached_the_caller,
)
from core import RunLost
from postgres import StoreError, StoreUnavailable
from postgres.store import translated

# What the schema refuses a write with when the run it was made for is another
# claim's now. Stated rather than imported, for the reason `test_fencing` gives.
RUN_LOST = "AR001"

# Postgres's own word for a row that is there already.
UNIQUE_VIOLATION = "23505"


class _ARefusalForALostRun(psycopg.DatabaseError):
    """The database refusing a write for a run that was taken back, as the
    driver raises it: by the schema's own SQLSTATE, which is in no class
    Postgres defines, and so as no narrower an error than this."""

    sqlstate = RUN_LOST


@pytest.mark.unit
def test_a_database_that_cannot_answer_for_now_is_said_as_the_store_unavailable() -> None:
    # A lost connection, a deadlock, a server restarting: what a loop sleeps
    # off, and the driver's own error is kept for whoever reads the log.
    some_lost_connection = psycopg.errors.AdminShutdown("terminating connection")

    Scenario() \
        .when(
            attempting(lambda: _raised_inside_a_translation(some_lost_connection))
        ) \
        .then(all_of(
            an_error_was_raised(StoreUnavailable),
            _caused_by(some_lost_connection)
        ))


@pytest.mark.unit
def test_any_other_failure_of_the_database_is_said_as_the_store_failing() -> None:
    # Failed, and not unavailable: a statement the database refused is refused
    # again a minute later, and a loop that slept it off would never stop.
    some_refusal = psycopg.errors.UniqueViolation("duplicate key")

    Scenario() \
        .when(
            attempting(lambda: _raised_inside_a_translation(some_refusal))
        ) \
        .then(all_of(
            an_error_was_raised(StoreError),
            _not_said_as_unavailable(),
            _the_state_carried_is(UNIQUE_VIOLATION),
            _caused_by(some_refusal)
        ))


@pytest.mark.unit
def test_a_write_refused_for_a_run_taken_back_is_said_as_the_run_lost() -> None:
    a_refusal_for_a_lost_run = _ARefusalForALostRun("the run was taken back")

    Scenario() \
        .when(
            attempting(lambda: _raised_inside_a_translation(a_refusal_for_a_lost_run),
                       even=RunLost)
        ) \
        .then(all_of(
            an_error_was_raised(RunLost),
            _caused_by(a_refusal_for_a_lost_run)
        ))


@pytest.mark.unit
def test_a_pipeline_cut_short_by_that_refusal_is_said_as_the_run_lost_too() -> None:
    # Sent through a pipeline, the refusal can arrive while the driver is still
    # sending, and the driver raises that the pipeline was aborted over it - an
    # error of the kind a loop sleeps off, for a run that is not coming back.
    a_pipeline_cut_short = psycopg.errors.PipelineAborted("pipeline aborted")
    a_pipeline_cut_short.__context__ = _ARefusalForALostRun("the run was taken back")

    Scenario() \
        .when(
            attempting(lambda: _raised_inside_a_translation(a_pipeline_cut_short), even=RunLost)
        ) \
        .then(all_of(
            an_error_was_raised(RunLost),
            _caused_by(a_pipeline_cut_short)
        ))


@pytest.mark.unit
def test_a_failure_that_is_not_the_databases_reaches_the_caller_as_it_was() -> None:
    some_failure = RuntimeError("not the database")

    Scenario() \
        .when(
            attempting(lambda: _raised_inside_a_translation(some_failure))
        ) \
        .then(
            the_same_error_reached_the_caller(some_failure)
        )


def _raised_inside_a_translation(failure: Exception) -> None:
    with translated():
        raise failure


def _caused_by(expected: Exception) -> Assertion[BaseException | None]:
    def assertion(error: BaseException | None) -> bool:
        if error is None or error.__cause__ is not expected:
            raise AssertionError(
                f"Expected the store's error to keep the driver's [{expected!r}] as its "
                f"cause, and it keeps "
                f"[{error.__cause__ if error is not None else None!r}]."
            )

        return True

    return assertion


def _not_said_as_unavailable() -> Assertion[BaseException | None]:
    def assertion(error: BaseException | None) -> bool:
        if isinstance(error, StoreUnavailable):
            raise AssertionError(
                f"Expected a refusal said as the store failing, and it was said as the "
                f"store unavailable for now: [{error!r}]."
            )

        return True

    return assertion


def _the_state_carried_is(expected: str) -> Assertion[BaseException | None]:
    def assertion(error: BaseException | None) -> bool:
        carried = error.sqlstate if isinstance(error, StoreError) else None

        if carried != expected:
            raise AssertionError(
                f"Expected the store's error to carry the database's SQLSTATE "
                f"[{expected}], and it carries [{carried}]."
            )

        return True

    return assertion
