"""The row a statement that always answers with one answered with.

An `INSERT ... RETURNING`, an aggregate and a row just written read back each
answer with a row, and psycopg types every fetch as possibly none. A `None`
there is a broken database or a broken statement, and is said by name rather
than asserted, since an `assert` is gone under `python -O`.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, an_error_was_raised, attempting
from incident_record.repository.rows import RowNotReturned, the_row_returned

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


def _the_row_is(expected: tuple[str, int]) -> Assertion[tuple[str, int]]:
    def assertion(row: tuple[str, int]) -> bool:
        if row != expected:
            raise AssertionError(f"Expected the row {expected}, got {row}.")

        return True

    return assertion
