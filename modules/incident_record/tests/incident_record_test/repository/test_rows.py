"""What every repository does with a row it was answered with.

An `INSERT ... RETURNING`, an aggregate and a row just written read back each
answer with a row, and psycopg types every fetch as possibly none. A `None`
there is a broken database or a broken statement, and is said by name rather
than asserted, since an `assert` is gone under `python -O`.

A row that is there and cannot be read is said to be one, whatever stopped it,
so whoever asked can tell it from a database that did not answer - and one a
newer Argus wrote stays told apart from one nobody can read.
"""

from __future__ import annotations

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_error_mentioned,
    the_same_error_reached_the_caller,
)
from core.stored import NewerShape, RowUnreadable
from incident_record.repository.rows import (
    RowNotReturned,
    reading_what_was_stored,
    the_row_returned,
)

SOME_ROW = ("some-id", 42)


@pytest.mark.unit
def test_a_row_returned_is_handed_back_as_it_came() -> None:
    Scenario() \
        .given(
            a_row := SOME_ROW
        ) \
        .when(
            lambda: the_row_returned(a_row)
        ) \
        .then(
            _the_row_is(SOME_ROW)
        )


@pytest.mark.unit
def test_no_row_where_one_is_always_returned_is_said_by_name() -> None:
    Scenario() \
        .given(
            no_row := None
        ) \
        .when(
            attempting(lambda: the_row_returned(no_row))
        ) \
        .then(
            an_error_was_raised(RowNotReturned)
        )


@pytest.mark.unit
def test_whatever_stops_a_stored_row_being_read_is_said_to_be_the_row() -> None:
    # What a step written for an older release's rows raises over one it was
    # not written for is not known in advance, so no list of failures is.
    some_failure = KeyError("createdAt")

    Scenario() \
        .when(
            attempting(lambda: _a_reading_stopped_by(some_failure))
        ) \
        .then(all_of(
            an_error_was_raised(RowUnreadable),
            the_error_mentioned(type(some_failure).__name__),
            the_error_mentioned(str(some_failure))
        ))


@pytest.mark.unit
@pytest.mark.parametrize("failure", [
    NewerShape("shape 2 of [some-kind], and this reader knows up to 1"),
    RowUnreadable("KeyError: 'createdAt'")
], ids=["a-newer-argus-wrote-it", "already-said"])
def test_a_row_already_said_to_be_unreadable_is_raised_as_it_stands(
    failure: RowUnreadable
) -> None:
    # A row a newer Argus wrote is waited for, so it has to stay told apart.
    Scenario() \
        .when(
            attempting(lambda: _a_reading_stopped_by(failure))
        ) \
        .then(
            the_same_error_reached_the_caller(failure)
        )


def _a_reading_stopped_by(failure: Exception) -> None:
    with reading_what_was_stored():
        raise failure


def _the_row_is(expected: tuple[str, int]) -> Assertion[tuple[str, int]]:
    def assertion(row: tuple[str, int]) -> bool:
        if row != expected:
            raise AssertionError(f"Expected the row {expected}, got {row}.")

        return True

    return assertion
