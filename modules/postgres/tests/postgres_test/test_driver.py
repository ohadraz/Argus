"""The driver's connection beneath a unit of work: the record's to reach, and
only a connection is one."""

from __future__ import annotations

from unittest.mock import create_autospec

import psycopg
import pytest
from argus_testkit import Assertion, Scenario, an_error_was_raised, attempting
from postgres import UnitOfWork
from postgres.driver import driver_of


@pytest.mark.unit
def test_the_driver_of_a_connection_is_the_connection_itself() -> None:
    Scenario() \
        .given(
            a_connection := create_autospec(psycopg.Connection, instance=True)
        ) \
        .when(
            lambda: driver_of(a_connection)
        ) \
        .then(
            _the_very(a_connection)
        )


@pytest.mark.unit
def test_nothing_but_a_connection_is_reached_as_the_driver() -> None:
    # Refused rather than cast: a stand-in handed to the record would otherwise
    # fail at its first statement, as whatever attribute it happened to lack.
    Scenario() \
        .given(
            something_else := create_autospec(UnitOfWork, instance=True)
        ) \
        .when(
            attempting(lambda: driver_of(something_else))
        ) \
        .then(
            an_error_was_raised(TypeError)
        )


def _the_very(expected: object) -> Assertion[object]:
    def assertion(reached: object) -> bool:
        if reached is not expected:
            raise AssertionError(
                f"Expected the driver reached to be the connection handed in, and it "
                f"was [{reached!r}]."
            )

        return True

    return assertion
