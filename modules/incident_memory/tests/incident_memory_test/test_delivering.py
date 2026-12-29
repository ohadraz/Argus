"""The records the deliverer parks.

What a pass asks of the database: that a record it parked is not marked delivered, so a
deliverer started since finds it waiting. How one deliverer at a time makes a pass is
`postgres.taking_turns`'s, and tested there; what becomes of a pass that failed is its
process's to say (`apps.deliverer`).
"""

from __future__ import annotations

import psycopg
import pytest
from argus_testkit import Scenario, calling
from incident_memory.delivering import deliver_on
from incident_memory.filing import file_a_memory, get_undelivered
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
