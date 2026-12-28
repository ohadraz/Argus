"""The deliverer's pass, whole: what was filed reaching a real store, and the
rows saying so.

The store is filled from the rows rather than by the walk, which is what makes
the walk's write one the fence can refuse. These are about the pass in between:
that what was filed reaches the store - a real Qdrant, through the store's
adapter - and stops waiting, for its own embedding model alone; that a record
refiled while its old version was on the way is delivered again; that one
deliverer at a time does the delivering; that a pass that failed leaves the
record for the next; and that a record nobody can read is parked rather than
holding up the rest. The embedder is a stand-in with one arrangement, because
what is under test is which records arrive, never how a sentence lands.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import psycopg
import pytest
from argus_testkit import Assertion, Scenario, all_of, attempting, calling, one_record_was_logged
from core.telemetry import ARGUS_INCIDENT_ID
from core.vector_store import VectorSearch
from incident_memory.delivering import deliver_on, holding_the_delivery
from incident_memory.filing import file_a_memory, get_undelivered
from incident_memory.keeping import Keeper
from incident_memory.recalling import recalling_from
from incident_memory.records import RememberedIncident
from mitigation_contract import Verdict
from postgres import connect_from_env
from vector_store_qdrant.indexing import QdrantIndex

from incident_memory_test.framework.assertions import (
    Waiting,
    these_are_waiting,
    these_incidents_come_back,
)
from incident_memory_test.framework.builders import (
    DONT_CARE_DESCRIPTION,
    DONT_CARE_SERVICE,
    SOME_INCIDENT,
    a_keeper_in,
    a_remembered_incident,
    an_embedder,
    an_identity,
)
from incident_memory_test.framework.database import an_incident_on_record, filed_unreadable

ENOUGH_ROOM_FOR_THEM_ALL = 10
NO_FLOOR_WORTH_MENTIONING = 0.0

# Another incident filed beside `SOME_INCIDENT`.
ANOTHER_INCIDENT = "0f5c4d6e-3a1b-4c2d-8e9f-1a2b3c4d5e70"

# The deliverer making the passes.
SOME_DELIVERER = "a deliverer"

# The embedding model the deliverer builds its collection with, and another - as
# a deployment switching models has both.
SOME_EMBEDDING_MODEL = "some-embedding-model"
ANOTHER_EMBEDDING_MODEL = "another-embedding-model"


@pytest.mark.component
def test_a_filed_record_is_found_in_the_store_once_delivered(
    records: psycopg.Connection, store: QdrantIndex
) -> None:
    # The whole of what delivering is for: a record the walk filed is one a
    # later walk's search reaches.
    Scenario() \
        .given(
            calling(lambda: an_incident_on_record(records, SOME_INCIDENT)),
            calling(lambda: file_a_memory(records, a_remembered_incident(SOME_INCIDENT)))
        ) \
        .when(lambda: deliver_on(records, a_keeper_in(store), deliverer=SOME_DELIVERER,
                                 embedded_with=SOME_EMBEDDING_MODEL)) \
        .then(_the_store_holds(store, [SOME_INCIDENT]))


@pytest.mark.component
def test_a_delivered_record_waits_no_longer(
    records: psycopg.Connection, store: QdrantIndex
) -> None:
    # Marked once it is in the store, so the next pass does not embed it again.
    Scenario() \
        .given(
            calling(lambda: an_incident_on_record(records, SOME_INCIDENT)),
            calling(lambda: file_a_memory(records, a_remembered_incident(SOME_INCIDENT)))
        ) \
        .when(lambda: deliver_on(records, a_keeper_in(store), deliverer=SOME_DELIVERER,
                                 embedded_with=SOME_EMBEDDING_MODEL)) \
        .then(_nothing_waits(records))


@pytest.mark.component
def test_a_pass_marks_the_record_for_its_own_embedding_model_alone(
    records: psycopg.Connection, store: QdrantIndex
) -> None:
    # What it kept went into its own model's collection, and only there: a
    # deliverer on another model still has the record to deliver.
    Scenario() \
        .given(
            calling(lambda: an_incident_on_record(records, SOME_INCIDENT)),
            calling(lambda: file_a_memory(records, a_remembered_incident(SOME_INCIDENT)))
        ) \
        .when(lambda: deliver_on(records, a_keeper_in(store), deliverer=SOME_DELIVERER,
                                 embedded_with=SOME_EMBEDDING_MODEL)) \
        .then(all_of(
            _nothing_waits(records),
            _these_wait(records, [(SOME_INCIDENT, 1)], embedded_with=ANOTHER_EMBEDDING_MODEL)
        ))


@pytest.mark.component
def test_a_record_refiled_while_it_was_delivered_waits_again(
    records: psycopg.Connection, store: QdrantIndex
) -> None:
    # The pass read one version and the walk filed another before the pass
    # marked it. The mark is for the version that was kept, so the newer one
    # is still owed the store - and a mark for whatever the row says now would
    # leave the store holding the older record for good.
    what_it_says_now = a_remembered_incident(
        SOME_INCIDENT, tried=[(an_identity("new-checkout-flow"), Verdict.CONFIRMED)]
    )

    Scenario() \
        .given(
            calling(lambda: an_incident_on_record(records, SOME_INCIDENT)),
            calling(lambda: file_a_memory(records, a_remembered_incident(
                SOME_INCIDENT, tried=[(an_identity("new-checkout-flow"), Verdict.REFUTED)]
            )))
        ) \
        .when(lambda: deliver_on(records, a_keeper_in(store, then_refiling=what_it_says_now),
                                 deliverer=SOME_DELIVERER,
                                 embedded_with=SOME_EMBEDDING_MODEL)) \
        .then(_these_wait(records, [(SOME_INCIDENT, 2)]))


@pytest.mark.component
def test_a_pass_while_another_deliverer_is_in_one_delivers_nothing(
    records: psycopg.Connection, store: QdrantIndex
) -> None:
    # Two deliverers at once can leave the store holding an older record for
    # good: one reads a version, the other delivers a newer one, and the first
    # then writes the older one over it. So a pass waits its turn rather than
    # racing - the next interval is soon enough.
    with connect_from_env() as another_deliverers, holding_the_delivery(another_deliverers):
        Scenario() \
            .given(
                calling(lambda: an_incident_on_record(records, SOME_INCIDENT)),
                calling(lambda: file_a_memory(records, a_remembered_incident(SOME_INCIDENT)))
            ) \
            .when(lambda: deliver_on(records, a_keeper_in(store), deliverer=SOME_DELIVERER,
                                     embedded_with=SOME_EMBEDDING_MODEL)) \
            .then(all_of(
                _the_store_holds(store, []),
                _these_wait(records, [(SOME_INCIDENT, 1)])
            ))


@pytest.mark.component
def test_a_pass_that_failed_leaves_the_record_for_the_next(
    records: psycopg.Connection, store: QdrantIndex
) -> None:
    # A store that was down for one pass. The record is still waiting and the
    # delivery is free again, so the next pass is the retry - on a connection
    # of its own, as the next pass is: a session may take a lock it already
    # holds, so a retry on the same one would pass with the lock never given
    # back, and every deliverer after it would wait for good.
    Scenario() \
        .given(
            calling(lambda: an_incident_on_record(records, SOME_INCIDENT)),
            calling(lambda: file_a_memory(records, a_remembered_incident(SOME_INCIDENT))),
            calling(attempting(lambda: deliver_on(records, _a_store_that_is_down(),
                                                  deliverer=SOME_DELIVERER,
                                                  embedded_with=SOME_EMBEDDING_MODEL)))
        ) \
        .when(lambda: _on_a_connection_of_its_own(
            lambda the_next_pass: deliver_on(the_next_pass, a_keeper_in(store),
                                             deliverer=SOME_DELIVERER,
                                             embedded_with=SOME_EMBEDDING_MODEL)
        )) \
        .then(_the_store_holds(store, [SOME_INCIDENT]))


@pytest.mark.component
def test_a_record_that_cannot_be_read_is_parked_and_the_rest_delivered(
    records: psycopg.Connection, store: QdrantIndex, caplog: pytest.LogCaptureFixture
) -> None:
    # Left waiting, it would come back first in every batch and fail it, and
    # every record behind it would wait for good. Said as an error, because
    # the store is missing a record until a release that can read it starts.
    Scenario() \
        .given(
            calling(lambda: an_incident_on_record(records, SOME_INCIDENT)),
            calling(lambda: an_incident_on_record(records, ANOTHER_INCIDENT)),
            calling(lambda: file_a_memory(records, a_remembered_incident(SOME_INCIDENT))),
            calling(lambda: file_a_memory(records, a_remembered_incident(ANOTHER_INCIDENT))),
            calling(lambda: filed_unreadable(records, SOME_INCIDENT))
        ) \
        .when(lambda: deliver_on(records, a_keeper_in(store), deliverer=SOME_DELIVERER,
                                 embedded_with=SOME_EMBEDDING_MODEL)) \
        .then(all_of(
            _the_store_holds(store, [ANOTHER_INCIDENT]),
            _nothing_waits(records),
            one_record_was_logged(caplog, "incident_memory.delivering", logging.ERROR,
                                  "record parked: it cannot be read",
                                  {ARGUS_INCIDENT_ID: SOME_INCIDENT})
        ))


@pytest.mark.component
def test_a_record_filed_again_before_it_was_parked_waits_and_is_not_said_to_be_parked(
    records: psycopg.Connection, caplog: pytest.LogCaptureFixture
) -> None:
    # The batch is read whole, and the walk of the unreadable one files again
    # while the record ahead of it is kept. What was filed is one nobody has
    # tried, so nothing is parked - and an error saying it was would send
    # somebody after a record that is about to be delivered.
    def filing_the_unreadable_one_again(dont_care_record: RememberedIncident) -> None:
        file_a_memory(records, a_remembered_incident(SOME_INCIDENT))

    Scenario() \
        .given(
            calling(lambda: an_incident_on_record(records, ANOTHER_INCIDENT)),
            calling(lambda: an_incident_on_record(records, SOME_INCIDENT)),
            calling(lambda: file_a_memory(records, a_remembered_incident(ANOTHER_INCIDENT))),
            calling(lambda: file_a_memory(records, a_remembered_incident(SOME_INCIDENT))),
            calling(lambda: filed_unreadable(records, SOME_INCIDENT))
        ) \
        .when(lambda: deliver_on(records, filing_the_unreadable_one_again,
                                 deliverer=SOME_DELIVERER,
                                 embedded_with=SOME_EMBEDDING_MODEL)) \
        .then(all_of(
            _these_wait(records, [(SOME_INCIDENT, 2)]),
            _nothing_was_logged_as_an_error(caplog)
        ))


def _nothing_was_logged_as_an_error(caplog: pytest.LogCaptureFixture) -> Assertion[object]:
    def assertion(_: object) -> bool:
        said = [record.getMessage() for record in caplog.records
                if record.levelno >= logging.ERROR]

        if said:
            raise AssertionError(f"Expected nothing logged as an error, got {said}")

        return True

    return assertion


def _on_a_connection_of_its_own(step: Callable[[psycopg.Connection], int]) -> int:
    """`step`, on a connection no earlier pass has held."""
    with connect_from_env() as conn:
        return step(conn)


def _a_store_that_is_down() -> Keeper:
    def keep(dont_care_record: RememberedIncident) -> None:
        raise ConnectionError("connection refused")

    return keep


def _the_store_holds(store: VectorSearch, expected: list[str]) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        found = recalling_from(
            store,
            an_embedder(),
            limit=ENOUGH_ROOM_FOR_THEM_ALL,
            floor=NO_FLOOR_WORTH_MENTIONING
        )(DONT_CARE_DESCRIPTION, DONT_CARE_SERVICE)

        return these_incidents_come_back(expected)(found)

    return assertion


def _these_wait(records: psycopg.Connection,
                expected: Waiting,
                embedded_with: str = SOME_EMBEDDING_MODEL) -> Assertion[object]:
    """What waits for the deliverer that made the passes, in the collection
    `embedded_with` builds - its own, unless another is named."""
    def assertion(dont_care_result: object) -> bool:
        return these_are_waiting(expected)(
            get_undelivered(records, ENOUGH_ROOM_FOR_THEM_ALL, deliverer=SOME_DELIVERER,
                            embedded_with=embedded_with)
        )

    return assertion


def _nothing_waits(records: psycopg.Connection) -> Assertion[object]:
    return _these_wait(records, [])
