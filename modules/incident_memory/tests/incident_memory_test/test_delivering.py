"""The deliverer's hold on the delivery and the records it parks.

What a pass asks of the database: that one whose statement the database refused
still gives the delivery back, and that a record it parked is not marked
delivered, so a deliverer started since finds it waiting. What becomes of a pass
that failed is its process's to say (`apps.deliverer`).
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
    calling,
)
from incident_memory.delivering import deliver_on, holding_the_delivery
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
