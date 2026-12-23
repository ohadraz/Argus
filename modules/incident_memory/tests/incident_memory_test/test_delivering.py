"""The deliverer's hold on the delivery and the records it parks, and the loop
that runs its passes.

The integration cases are about what a pass asks of the database: that one
whose statement the database refused still gives the delivery back, and that a
record it parked is not marked delivered, so a deliverer started since finds it
waiting.

The loop never returns, and so is driven through its sleep. Its one decision is
a unit case: a pass that failed is said and slept off, because the records it
did not deliver are still waiting and the next pass is the retry.
"""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import create_autospec

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    a_sleep_that_ends_the_loop,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    dont_care_sleep,
    one_record_was_logged,
)
from incident_memory.delivering import Pass, deliver_forever, deliver_on, holding_the_delivery
from incident_memory.filing import file_a_memory, get_undelivered
from postgres import connect_from_env
from vector_store_qdrant.indexing import QdrantIndex

from incident_memory_test.framework.assertions import CANNOT_BE_READ, these_are_waiting
from incident_memory_test.framework.builders import (
    SOME_INCIDENT,
    a_keeper_in,
    a_remembered_incident,
)
from incident_memory_test.framework.database import an_incident_on_record, filed_unreadable

DONT_CARE_INTERVAL_SECONDS = 2.0

ENOUGH_ROOM_FOR_THEM_ALL = 10

# The deliverer making the passes, and one started since - by a later release,
# which may hold the step a record the first one parked needed.
SOME_DELIVERER = "a deliverer"
ANOTHER_DELIVERER = "a deliverer started since"

# The embedding model the deliverer builds its collection with.
SOME_EMBEDDING_MODEL = "some-embedding-model"

# A statement Postgres refuses as it runs, aborting the transaction it is in.
A_STATEMENT_THE_DATABASE_REFUSES = "SELECT 1 / 0"


@pytest.mark.integration
def test_a_pass_that_failed_in_the_database_gives_the_delivery_back_and_says_why(
    records: psycopg.Connection
) -> None:
    # A statement the database refused leaves the session's transaction
    # aborted, and an unlock asked inside it is refused as well. Then the error
    # said is the unlock's rather than the one that ended the pass, and the lock
    # stays with a pooled connection that goes on living - so every deliverer
    # after it waits for good.
    Scenario() \
        .when(attempting(lambda: _a_pass_failing_in_the_database(records))) \
        .then(all_of(
            an_error_was_raised(psycopg.errors.DivisionByZero),
            _the_delivery_is_free()
        ))


@pytest.mark.integration
def test_a_parked_record_is_not_marked_delivered(
    records: psycopg.Connection, store: QdrantIndex
) -> None:
    # The store never took it, so a deliverer started since - as every release
    # starts one - finds it waiting, for whichever can read it.
    Scenario() \
        .given(
            calling(lambda: an_incident_on_record(records, SOME_INCIDENT)),
            calling(lambda: file_a_memory(records, a_remembered_incident(SOME_INCIDENT))),
            calling(lambda: filed_unreadable(records, SOME_INCIDENT)),
            calling(lambda: deliver_on(records, a_keeper_in(store), deliverer=SOME_DELIVERER,
                                       embedded_with=SOME_EMBEDDING_MODEL))
        ) \
        .when(lambda: get_undelivered(records, ENOUGH_ROOM_FOR_THEM_ALL,
                                      deliverer=ANOTHER_DELIVERER,
                                      embedded_with=SOME_EMBEDDING_MODEL)) \
        .then(these_are_waiting([(SOME_INCIDENT, CANNOT_BE_READ)]))


@pytest.mark.unit
def test_a_pass_that_failed_is_logged_as_a_warning_and_slept_off(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A warning rather than an error: nobody has to act. The records are still
    # waiting when the loop next wakes, and nothing a walk waits on is behind
    # them.
    Scenario() \
        .when(
            attempting(
                lambda: deliver_forever(
                    DONT_CARE_INTERVAL_SECONDS,
                    _a_pass_that_fails_with(ConnectionError("connection refused")),
                    sleep=a_sleep_that_ends_the_loop(dont_care_sleep)
                )
            )
        ) \
        .then(
            one_record_was_logged(caplog, "incident_memory.delivering", logging.WARNING,
                                  "delivery pass failed",
                                  failure=ConnectionError)
        )


def _a_pass_failing_in_the_database(conn: psycopg.Connection) -> None:
    """A pass holding the delivery whose statement the database refused."""
    with holding_the_delivery(conn):
        conn.execute(A_STATEMENT_THE_DATABASE_REFUSES)


def _the_delivery_is_free() -> Assertion[object]:
    """Whether a deliverer on a connection of its own could take the delivery."""
    def assertion(dont_care_result: object) -> bool:
        with connect_from_env() as the_next_deliverers, \
                holding_the_delivery(the_next_deliverers) as ours:
            if not ours:
                raise AssertionError(
                    "Expected the delivery to be free once the failed pass was over, "
                    "and it is still held - so every deliverer after it waits for good."
                )

        return True

    return assertion


def _a_pass_that_fails_with(error: Exception) -> Any:
    return create_autospec(Pass, instance=True, side_effect=error)
