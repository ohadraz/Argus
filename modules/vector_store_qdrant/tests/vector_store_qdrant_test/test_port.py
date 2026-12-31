"""The vector store's ports, as every adapter of them answers.

What the ports promise, asked of each adapter over one seed: the Qdrant
adapter over the real Qdrant this suite's conftest brings up and empties after
each case, and the in-memory double (`vector_store_double`). A promise one
keeps and the other does not fails here, so the double cannot drift from the
ports, and the ports are shown to name nothing only Qdrant could answer.

The seed is written into Qdrant with the vendor's own client rather than
through the adapter under test, so a case about what the adapter reads does
not rest on what it wrote.

The promises and nothing beyond them. The kind of payload index a field is
given and its rebuilding in place, a prefix asked of a field indexed for exact
matches, the reading side finding what the writing side kept, a 5xx said apart
from a 4xx, and opening a client on the first search are the wire suites'
(`test_searching.py`, `test_indexing.py`).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any, Final, Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

import httpx
import pytest
from argus_testkit import Assertion, Scenario, an_error_was_raised, attempting, the_answer_was
from core.vector_store import (
    Condition,
    Equals,
    Held,
    Hit,
    Payload,
    StartsWithAnyOf,
    StoredVector,
    VectorIndex,
    VectorQueryRefused,
    VectorStoreUnreachable,
)
from qdrant_client import QdrantClient
from qdrant_client.models import PointStruct, VectorParams
from vector_store_double import HeldPoint, InMemoryVectorIndex, VectorStoreState
from vector_store_qdrant.indexing import MOST_POINTS_PER_PAGE, VECTOR_DISTANCE, QdrantIndex

from vector_store_qdrant_test.framework.collection import THE_COLLECTION

SOME_WIDTH: Final = 4
SOME_OTHER_WIDTH: Final = SOME_WIDTH - 1

# Four dimensions, so near and far are arranged rather than hoped for.
WHAT_IS_SEARCHED_FOR: Final = (1.0, 0.0, 0.0, 0.0)
ALMOST_IT: Final = (0.9, 0.1, 0.0, 0.0)
SOMEWHAT_LIKE_IT: Final = (0.6, 0.8, 0.0, 0.0)
NOTHING_LIKE_IT: Final = (0.0, 0.0, 0.0, 1.0)
OF_NO_LENGTH: Final = (0.0,) * SOME_WIDTH
# Two of different lengths, whose cosine is known: the side beside the angle of a
# triangle of sides three, four and five, over the longest.
THREE_FOUR_FIVE: Final = (3.0, 4.0, 0.0, 0.0)
TWICE_AS_LONG: Final = (2.0, 0.0, 0.0, 0.0)
THREE_FIFTHS: Final = 0.6
OF_ANOTHER_WIDTH: Final = (1.0,) + (0.0,) * (SOME_OTHER_WIDTH - 1)
# Between how near `SOMEWHAT_LIKE_IT` and `NOTHING_LIKE_IT` score, with room on
# either side for a store keeping its vectors in single precision.
A_FLOOR_BETWEEN_THEM: Final = 0.3

# What each point says it is, so what came back can be said by name.
NAME_FIELD: Final = "name"

# The points a case asserts on, by what they are to it.
THE_NEAREST: Final = "near"
THE_NEXT: Final = "between"
THE_FARTHEST: Final = "far"
OURS: Final = "ours"
THEIRS: Final = "theirs"
THE_SOURCE: Final = "source"
THE_TEST: Final = "test"
MEETING_BOTH: Final = "both"
LISTED: Final = "listed"
CARRYING: Final = "carrying"
KEPT: Final = "kept"
FORGOTTEN: Final = "forgotten"

# And those it only stages, or names no point by.
SOME_POINT: Final = "some point"
SOME_OTHER_POINT: Final = "some other point"
SOME_POINT_NEVER_KEPT: Final = "some point never kept"
DONT_CARE_OUTSIDE: Final = "outside"
DONT_CARE_MEETING_ONE: Final = "one"
DONT_CARE_UNLISTED: Final = "unlisted"
DONT_CARE_OF_NO_LENGTH: Final = "of no length"

SOME_FIELD: Final = "service"
SOME_VALUE: Final = "io-shop"
ANOTHER_VALUE: Final = "io-warehouse"
PATH_FIELD: Final = "path"
SOME_PREFIX: Final = "src/io_shop"
ANOTHER_PREFIX: Final = "tests/io_shop"
SOME_FILE: Final = f"{SOME_PREFIX}/spend.py"
ANOTHER_FILE: Final = f"{ANOTHER_PREFIX}/test_spend.py"
SOMEWHERE_ELSE: Final = "src/elsewhere/scenarios.py"

VERSION_FIELD: Final = "version"
SOME_VERSION: Final = 1
A_LATER_VERSION: Final = SOME_VERSION + 1

# A payload of every kind of JSON value, nested.
LINES_FIELD: Final = "lines"
SOME_LINES: Final = [12, 19]
COUNT_FIELD: Final = "count"
SOME_COUNT: Final = 3
CONFIRMED_FIELD: Final = "confirmed"
NOTE_FIELD: Final = "note"
WEIGHT_FIELD: Final = "weight"
SOME_WEIGHT: Final = 0.5
FOUND_FIELD: Final = "found"
SOME_FINDING: Final = {SOME_FIELD: SOME_VALUE, LINES_FIELD: SOME_LINES, CONFIRMED_FIELD: True,
                       NOTE_FIELD: None, WEIGHT_FIELD: SOME_WEIGHT}
PAIR_FIELD: Final = "pair"
SOME_PAIR: Final = (SOME_VALUE, ANOTHER_VALUE)

NOT_A_UUID: Final = "not-a-uuid"

ROOM_FOR_ONE: Final = 1
ROOM_FOR_TWO: Final = 2
ENOUGH_ROOM: Final = 10
MORE_THAN_A_PAGE: Final = MOST_POINTS_PER_PAGE + 1

# Where nothing listens, by address rather than by name.
A_PORT_NOTHING_LISTENS_ON: Final = "http://127.0.0.1:9"


def _an_id(name: str) -> str:
    """A point's id as the corpora derive one: a UUID, from what it names."""
    return str(uuid5(NAMESPACE_URL, name))


def _a_point(name: str, vector: tuple[float, ...], **payload: Any) -> HeldPoint:
    return HeldPoint(id=_an_id(name), vector=vector, payload={NAME_FIELD: name, **payload})


class _StandsUp(Protocol):
    def __call__(self, state: VectorStoreState, client: QdrantClient, *,
                 unreachable: bool = ...) -> VectorIndex:
        ...


def _in_memory(state: VectorStoreState, client: QdrantClient, *,
               unreachable: bool = False) -> VectorIndex:
    return InMemoryVectorIndex(state, unreachable=unreachable)


def _qdrant(state: VectorStoreState, client: QdrantClient, *,
            unreachable: bool = False) -> VectorIndex:
    """Qdrant over `client`, the seed written with the vendor's client - or, for
    a store nothing reaches, `client` alone, which is one onto nowhere."""
    if unreachable:
        return QdrantIndex(client, THE_COLLECTION)

    if state.width is not None:
        client.create_collection(
            collection_name=THE_COLLECTION,
            vectors_config=VectorParams(size=state.width, distance=VECTOR_DISTANCE)
        )

    if state.points:
        client.upsert(collection_name=THE_COLLECTION, points=[
            PointStruct(id=point.id, vector=list(point.vector), payload=dict(point.payload))
            for point in state.points
        ])

    return QdrantIndex(client, THE_COLLECTION)


@pytest.fixture
def nowhere() -> Iterator[QdrantClient]:
    """A client onto a store nothing reaches, closed after the case. Refused at
    its transport, beneath the client, so no case waits on a connection the
    machine takes seconds to refuse - and built without the version check,
    whose request goes round the transport."""
    client = QdrantClient(url=A_PORT_NOTHING_LISTENS_ON,
                          check_compatibility=False,
                          transport=httpx.MockTransport(_refused))

    try:
        yield client
    finally:
        client.close()


def _refused(request: httpx.Request) -> httpx.Response:
    """What a connect to a port nothing listens on comes to."""
    raise httpx.ConnectError("connection refused", request=request)


EVERY_ADAPTER = pytest.mark.parametrize("stand_up", [
    pytest.param(_in_memory, id="in-memory"),
    pytest.param(_qdrant, id="qdrant")
])


def _a_store(*points: HeldPoint) -> VectorStoreState:
    return VectorStoreState(width=SOME_WIDTH, points=points)


NEVER_MADE_READY: Final = VectorStoreState(width=None)


@pytest.mark.integration
@EVERY_ADAPTER
def test_the_nearest_comes_back_first_and_no_more_than_were_asked_for(
    stand_up: _StandsUp, client: QdrantClient
) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(_a_point(THE_FARTHEST, NOTHING_LIKE_IT),
                                          _a_point(THE_NEAREST, ALMOST_IT),
                                          _a_point(THE_NEXT, SOMEWHAT_LIKE_IT)), client)) \
        .when(lambda: store.nearest(WHAT_IS_SEARCHED_FOR, limit=ROOM_FOR_TWO,
                                    where=(), floor=None)) \
        .then(_found_in_order(THE_NEAREST, THE_NEXT))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize(("theirs", "ours", "condition"), [
    pytest.param({SOME_FIELD: ANOTHER_VALUE}, {SOME_FIELD: SOME_VALUE},
                 Equals(field=SOME_FIELD, value=SOME_VALUE), id="equals"),
    pytest.param({PATH_FIELD: SOMEWHERE_ELSE}, {PATH_FIELD: SOME_FILE},
                 StartsWithAnyOf(field=PATH_FIELD, prefixes=(SOME_PREFIX,)), id="a-prefix")
])
def test_a_point_meeting_the_condition_is_not_crowded_out_by_a_nearer_one_that_does_not(
    stand_up: _StandsUp, client: QdrantClient, theirs: dict[str, str], ours: dict[str, str],
    condition: Condition
) -> None:
    # Room for one: a condition applied to what was ranked, rather than while
    # ranking, finds the nearer point, drops it, and answers nothing.
    Scenario() \
        .given(store := stand_up(_a_store(_a_point(THEIRS, ALMOST_IT, **theirs),
                                          _a_point(OURS, SOMEWHAT_LIKE_IT, **ours)), client)) \
        .when(lambda: store.nearest(WHAT_IS_SEARCHED_FOR, limit=ROOM_FOR_ONE, where=[condition],
                                    floor=None)) \
        .then(_found_in_order(OURS))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_point_under_any_one_of_the_prefixes_is_found_and_none_outside_them(
    stand_up: _StandsUp, client: QdrantClient
) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(
            _a_point(DONT_CARE_OUTSIDE, ALMOST_IT, **{PATH_FIELD: SOMEWHERE_ELSE}),
            _a_point(THE_SOURCE, SOMEWHAT_LIKE_IT, **{PATH_FIELD: SOME_FILE}),
            _a_point(THE_TEST, NOTHING_LIKE_IT, **{PATH_FIELD: ANOTHER_FILE})
        ), client)) \
        .when(lambda: store.nearest(
            WHAT_IS_SEARCHED_FOR, limit=ENOUGH_ROOM,
            where=[StartsWithAnyOf(field=PATH_FIELD, prefixes=(SOME_PREFIX, ANOTHER_PREFIX))],
            floor=None
        )) \
        .then(_found_in_order(THE_SOURCE, THE_TEST))


@pytest.mark.integration
@EVERY_ADAPTER
def test_every_condition_is_met_at_once(stand_up: _StandsUp, client: QdrantClient) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(
            _a_point(MEETING_BOTH, SOMEWHAT_LIKE_IT,
                     **{SOME_FIELD: SOME_VALUE, PATH_FIELD: SOME_FILE}),
            _a_point(DONT_CARE_MEETING_ONE, ALMOST_IT,
                     **{SOME_FIELD: SOME_VALUE, PATH_FIELD: SOMEWHERE_ELSE})
        ), client)) \
        .when(lambda: store.nearest(
            WHAT_IS_SEARCHED_FOR, limit=ENOUGH_ROOM,
            where=[Equals(field=SOME_FIELD, value=SOME_VALUE),
                   StartsWithAnyOf(field=PATH_FIELD, prefixes=(SOME_PREFIX,))], floor=None
        )) \
        .then(_found_in_order(MEETING_BOTH))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize(("listed", "unlisted", "condition"), [
    pytest.param({SOME_FIELD: [ANOTHER_VALUE, SOME_VALUE]}, {SOME_FIELD: [ANOTHER_VALUE]},
                 Equals(field=SOME_FIELD, value=SOME_VALUE), id="equals"),
    pytest.param({PATH_FIELD: [SOMEWHERE_ELSE, SOME_FILE]}, {PATH_FIELD: [SOMEWHERE_ELSE]},
                 StartsWithAnyOf(field=PATH_FIELD, prefixes=(SOME_PREFIX,)), id="a-prefix")
])
def test_a_field_holding_a_list_meets_a_condition_any_one_of_its_items_meets(
    stand_up: _StandsUp, client: QdrantClient, listed: dict[str, list[str]],
    unlisted: dict[str, list[str]], condition: Condition
) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(_a_point(DONT_CARE_UNLISTED, ALMOST_IT, **unlisted),
                                          _a_point(LISTED, SOMEWHAT_LIKE_IT, **listed)),
                                 client)) \
        .when(lambda: store.nearest(WHAT_IS_SEARCHED_FOR, limit=ENOUGH_ROOM, where=[condition],
                                    floor=None)) \
        .then(_found_in_order(LISTED))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize(("floor", "expected"), [
    pytest.param(A_FLOOR_BETWEEN_THEM, (THE_NEAREST, THE_NEXT), id="a-floor"),
    pytest.param(None, (THE_NEAREST, THE_NEXT, THE_FARTHEST), id="no-floor")
])
def test_a_floor_leaves_out_what_scores_below_it(stand_up: _StandsUp, client: QdrantClient,
                                                 floor: float | None,
                                                 expected: tuple[str, ...]) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(_a_point(THE_NEAREST, ALMOST_IT),
                                          _a_point(THE_NEXT, SOMEWHAT_LIKE_IT),
                                          _a_point(THE_FARTHEST, NOTHING_LIKE_IT)), client)) \
        .when(lambda: store.nearest(WHAT_IS_SEARCHED_FOR, limit=ENOUGH_ROOM, floor=floor,
                                    where=())) \
        .then(_found_in_order(*expected))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize(("kept", "score"), [
    pytest.param(THREE_FOUR_FIVE, THREE_FIFTHS, id="between"),
    pytest.param(tuple(-each for each in THREE_FOUR_FIVE), -THREE_FIFTHS, id="turned-away")
])
def test_a_score_is_the_cosine_whatever_the_length_of_either(
    stand_up: _StandsUp, client: QdrantClient, kept: tuple[float, ...], score: float
) -> None:
    # A floor is a number on this scale. A store that answered a distance, or a cosine
    # moved to run from 0 to 1, would keep every order there is and find by a floor
    # nothing at all, or everything.
    Scenario() \
        .given(store := stand_up(_a_store(_a_point(SOME_POINT, kept)), client)) \
        .when(lambda: store.nearest(TWICE_AS_LONG, limit=ENOUGH_ROOM, floor=None, where=())) \
        .then(_the_one_found_scores(score))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_point_kept_with_a_vector_of_no_length_is_near_nothing(
    stand_up: _StandsUp, client: QdrantClient
) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(_a_point(DONT_CARE_OF_NO_LENGTH, OF_NO_LENGTH),
                                          _a_point(THE_NEAREST, ALMOST_IT)), client)) \
        .when(lambda: store.nearest(WHAT_IS_SEARCHED_FOR, limit=ENOUGH_ROOM,
                                    floor=A_FLOOR_BETWEEN_THEM, where=())) \
        .then(_found_in_order(THE_NEAREST))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_question_of_no_length_is_near_nothing(stand_up: _StandsUp,
                                                 client: QdrantClient) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(_a_point(SOME_POINT, ALMOST_IT)), client)) \
        .when(lambda: store.nearest(OF_NO_LENGTH, limit=ENOUGH_ROOM,
                                    floor=A_FLOOR_BETWEEN_THEM, where=())) \
        .then(_found_in_order())


@pytest.mark.integration
@EVERY_ADAPTER
def test_what_a_point_carried_comes_back_with_it_as_json(stand_up: _StandsUp,
                                                         client: QdrantClient) -> None:
    # A pair is no JSON value, and comes back the list JSON makes of it.
    Scenario() \
        .given(carried := {NAME_FIELD: CARRYING, LINES_FIELD: SOME_LINES, COUNT_FIELD: SOME_COUNT,
                           FOUND_FIELD: SOME_FINDING, PAIR_FIELD: SOME_PAIR},
               store := stand_up(_a_store(HeldPoint(id=_an_id(CARRYING), vector=ALMOST_IT,
                                                    payload=carried)), client)) \
        .when(lambda: (store.nearest(WHAT_IS_SEARCHED_FOR, limit=ROOM_FOR_ONE,
                                     where=(), floor=None)[0].payload,
                       store.held([], with_payload=True)[0].payload)) \
        .then(_both_carried(_as_json(carried)))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_collection_never_made_ready_finds_and_holds_nothing(stand_up: _StandsUp,
                                                               client: QdrantClient) -> None:
    Scenario() \
        .given(store := stand_up(NEVER_MADE_READY, client)) \
        .when(lambda: (store.nearest(WHAT_IS_SEARCHED_FOR, limit=ENOUGH_ROOM,
                                     where=(), floor=None),
                       store.held([], with_payload=True))) \
        .then(the_answer_was(([], [])))


@pytest.mark.integration
@EVERY_ADAPTER
def test_forgetting_from_a_collection_never_made_ready_is_quiet(stand_up: _StandsUp,
                                                                client: QdrantClient) -> None:
    Scenario() \
        .given(store := stand_up(NEVER_MADE_READY, client)) \
        .when(lambda: store.delete([_an_id(SOME_POINT_NEVER_KEPT)])) \
        .then(the_answer_was(None))


@pytest.mark.integration
@EVERY_ADAPTER
def test_keeping_in_a_collection_never_made_ready_is_refused(stand_up: _StandsUp,
                                                             client: QdrantClient) -> None:
    Scenario() \
        .given(store := stand_up(NEVER_MADE_READY, client)) \
        .when(attempting(lambda: store.upsert([StoredVector(
            id=_an_id(SOME_POINT), vector=ALMOST_IT, payload={}
        )]))) \
        .then(an_error_was_raised(VectorQueryRefused))


@pytest.mark.integration
@EVERY_ADAPTER
def test_one_id_kept_twice_is_one_point_carrying_what_it_was_kept_with_last(
    stand_up: _StandsUp, client: QdrantClient
) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(_a_point(KEPT, ALMOST_IT,
                                                   **{VERSION_FIELD: SOME_VERSION})), client)) \
        .when(lambda: _upserted_then_held(store, StoredVector(
            id=_an_id(KEPT), vector=SOMEWHAT_LIKE_IT,
            payload={NAME_FIELD: KEPT, VERSION_FIELD: A_LATER_VERSION}
        ))) \
        .then(the_answer_was([Held(id=_an_id(KEPT),
                                   payload={NAME_FIELD: KEPT, VERSION_FIELD: A_LATER_VERSION})]))


UUID_FORMS: Final = pytest.mark.parametrize("written", [
    pytest.param(lambda canonical: canonical.upper(), id="upper-case"),
    pytest.param(lambda canonical: UUID(canonical).hex, id="unhyphenated"),
    pytest.param(lambda canonical: UUID(canonical).urn, id="a-urn"),
    pytest.param(lambda canonical: f"{{{canonical}}}", id="braced")
])


@pytest.mark.integration
@EVERY_ADAPTER
@UUID_FORMS
def test_an_id_kept_in_another_form_is_answered_canonically(
    stand_up: _StandsUp, client: QdrantClient, written: Callable[[str], str]
) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(), client)) \
        .when(lambda: _upserted_then_held(store, StoredVector(
            id=written(_an_id(KEPT)), vector=ALMOST_IT, payload={}
        ))) \
        .then(the_answer_was([Held(id=_an_id(KEPT), payload={})]))


@pytest.mark.integration
@EVERY_ADAPTER
@UUID_FORMS
def test_an_id_forgotten_in_another_form_is_the_point_kept_under_it(
    stand_up: _StandsUp, client: QdrantClient, written: Callable[[str], str]
) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(_a_point(FORGOTTEN, ALMOST_IT)), client)) \
        .when(lambda: _deleted_then_held(store, written(_an_id(FORGOTTEN)))) \
        .then(the_answer_was([]))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("asked", [
    pytest.param(lambda store: store.upsert([StoredVector(id=NOT_A_UUID, vector=ALMOST_IT,
                                                          payload={})]),
                 id="upsert"),
    pytest.param(lambda store: store.delete([NOT_A_UUID]), id="delete")
])
def test_an_id_that_is_no_uuid_is_refused(stand_up: _StandsUp, client: QdrantClient,
                                          asked: Callable[[VectorIndex], object]) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(_a_point(SOME_POINT, ALMOST_IT)), client)) \
        .when(attempting(lambda: asked(store))) \
        .then(an_error_was_raised(VectorQueryRefused))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_point_forgotten_is_no_longer_found_nor_held(stand_up: _StandsUp,
                                                       client: QdrantClient) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(_a_point(FORGOTTEN, ALMOST_IT),
                                          _a_point(KEPT, SOMEWHAT_LIKE_IT)), client)) \
        .when(lambda: _deleted_then_asked(store, _an_id(FORGOTTEN))) \
        .then(the_answer_was(([KEPT], [_an_id(KEPT)])))


@pytest.mark.integration
@EVERY_ADAPTER
def test_forgetting_what_was_never_kept_and_keeping_nothing_are_quiet(
    stand_up: _StandsUp, client: QdrantClient
) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(_a_point(KEPT, ALMOST_IT)), client)) \
        .when(lambda: _quietly(store)) \
        .then(the_answer_was([_an_id(KEPT)]))


@pytest.mark.integration
@EVERY_ADAPTER
def test_keeping_nothing_and_forgetting_nothing_are_quiet_even_where_nothing_reaches_the_store(
    stand_up: _StandsUp, nowhere: QdrantClient
) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(), nowhere, unreachable=True)) \
        .when(lambda: _keeping_and_forgetting_nothing(store)) \
        .then(the_answer_was(None))


@pytest.mark.integration
@EVERY_ADAPTER
def test_every_point_meeting_the_conditions_is_held_however_many_there_are(
    stand_up: _StandsUp, client: QdrantClient
) -> None:
    Scenario() \
        .given(ours := tuple(_a_point(f"{OURS}-{number}", ALMOST_IT, **{SOME_FIELD: SOME_VALUE})
                             for number in range(MORE_THAN_A_PAGE)),
               store := stand_up(_a_store(*ours, _a_point(THEIRS, ALMOST_IT,
                                                          **{SOME_FIELD: ANOTHER_VALUE})),
                                 client)) \
        .when(lambda: store.held([Equals(field=SOME_FIELD, value=SOME_VALUE)],
                                 with_payload=False)) \
        .then(_held_exactly(*(Held(id=point.id, payload={}) for point in ours)))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_collection_made_ready_again_keeps_its_points_and_its_width(
    stand_up: _StandsUp, client: QdrantClient
) -> None:
    # Made ready again for another width, and still answering one as wide as
    # it was made: a collection's width is the model's that filled it.
    Scenario() \
        .given(store := stand_up(_a_store(_a_point(KEPT, ALMOST_IT)), client)) \
        .when(lambda: _ensured_again_then_found(store)) \
        .then(the_answer_was(([_an_id(KEPT)], [_an_id(KEPT)])))


@pytest.mark.integration
@EVERY_ADAPTER
@pytest.mark.parametrize("asked", [
    pytest.param(lambda store: store.upsert([StoredVector(id=_an_id(SOME_OTHER_POINT),
                                                          vector=OF_ANOTHER_WIDTH,
                                                          payload={})]),
                 id="upsert"),
    pytest.param(lambda store: store.nearest(OF_ANOTHER_WIDTH, limit=ENOUGH_ROOM,
                                             where=(), floor=None),
                 id="nearest")
])
def test_a_vector_of_another_width_is_refused(stand_up: _StandsUp, client: QdrantClient,
                                              asked: Callable[[VectorIndex], object]) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(_a_point(SOME_POINT, ALMOST_IT)), client)) \
        .when(attempting(lambda: asked(store))) \
        .then(an_error_was_raised(VectorQueryRefused))


EVERY_QUESTION: Final = pytest.mark.parametrize("asked", [
    pytest.param(lambda store: store.nearest(WHAT_IS_SEARCHED_FOR, limit=ENOUGH_ROOM,
                                             where=(), floor=None),
                 id="nearest"),
    pytest.param(lambda store: store.ensure(width=SOME_WIDTH, indexed_field=SOME_FIELD,
                                            matched_by_prefix=False),
                 id="ensure"),
    pytest.param(lambda store: store.upsert([StoredVector(id=_an_id(SOME_POINT),
                                                          vector=ALMOST_IT, payload={})]),
                 id="upsert"),
    pytest.param(lambda store: store.delete([_an_id(SOME_POINT)]), id="delete"),
    pytest.param(lambda store: store.held([], with_payload=True), id="held")
])


@pytest.mark.integration
@EVERY_ADAPTER
@EVERY_QUESTION
def test_every_question_of_a_store_nothing_reaches_is_unreachable(
    stand_up: _StandsUp, nowhere: QdrantClient, asked: Callable[[VectorIndex], object]
) -> None:
    Scenario() \
        .given(store := stand_up(_a_store(), nowhere, unreachable=True)) \
        .when(attempting(lambda: asked(store))) \
        .then(an_error_was_raised(VectorStoreUnreachable))


@pytest.mark.unit
@pytest.mark.parametrize("seed", [
    pytest.param(VectorStoreState(width=None, points=(_a_point(SOME_POINT, ALMOST_IT),)),
                 id="points-with-no-width"),
    pytest.param(_a_store(_a_point(SOME_POINT, OF_ANOTHER_WIDTH)),
                 id="a-vector-of-another-width"),
    pytest.param(_a_store(_a_point(SOME_POINT, ALMOST_IT), _a_point(SOME_POINT, NOTHING_LIKE_IT)),
                 id="two-points-under-one-id"),
    pytest.param(_a_store(HeldPoint(id=NOT_A_UUID, vector=ALMOST_IT, payload={})),
                 id="an-id-that-is-no-uuid"),
    pytest.param(_a_store(HeldPoint(id=_an_id(SOME_POINT).upper(), vector=ALMOST_IT,
                                    payload={})),
                 id="a-uuid-not-written-canonically")
])
def test_the_double_refuses_a_seed_no_store_could_hold(seed: VectorStoreState) -> None:
    Scenario() \
        .when(attempting(lambda: InMemoryVectorIndex(seed))) \
        .then(an_error_was_raised(ValueError))


def _as_json(carried: Payload) -> Payload:
    """What a store answers a payload with: a pair as the list JSON makes of it."""
    return {**carried, PAIR_FIELD: list(SOME_PAIR)}


def _upserted_then_held(store: VectorIndex, vector: StoredVector) -> list[Held]:
    store.upsert([vector])

    return store.held([], with_payload=True)


def _deleted_then_held(store: VectorIndex, forgotten: str) -> list[str]:
    store.delete([forgotten])

    return [held.id for held in store.held([], with_payload=False)]


def _deleted_then_asked(store: VectorIndex, forgotten: str) -> tuple[list[object], list[str]]:
    store.delete([forgotten])

    return ([hit.payload[NAME_FIELD]
             for hit in store.nearest(WHAT_IS_SEARCHED_FOR, limit=ENOUGH_ROOM,
                                      where=(), floor=None)],
            [held.id for held in store.held([], with_payload=False)])


def _quietly(store: VectorIndex) -> list[str]:
    store.delete([_an_id(SOME_POINT_NEVER_KEPT)])
    store.delete([])
    store.upsert([])

    return [held.id for held in store.held([], with_payload=False)]


def _keeping_and_forgetting_nothing(store: VectorIndex) -> None:
    store.upsert([])
    store.delete([])


def _ensured_again_then_found(store: VectorIndex) -> tuple[list[str], list[str]]:
    store.ensure(width=SOME_WIDTH, indexed_field=SOME_FIELD, matched_by_prefix=False)
    store.ensure(width=SOME_OTHER_WIDTH, indexed_field=SOME_FIELD, matched_by_prefix=False)

    return ([held.id for held in store.held([], with_payload=False)],
            [hit.id for hit in store.nearest(WHAT_IS_SEARCHED_FOR, limit=ENOUGH_ROOM,
                                             where=(), floor=None)])


def _both_carried(expected: Payload) -> Assertion[tuple[Payload, Payload]]:
    """What a search found and what the store holds both carrying `expected`."""
    def assertion(carried: tuple[Payload, Payload]) -> bool:
        if carried != (expected, expected):
            raise AssertionError(
                f"Expected the point found and the point held to carry {expected}; they "
                f"carried {carried[0]} and {carried[1]}."
            )

        return True

    return assertion


def _the_one_found_scores(expected: float) -> Assertion[list[Hit]]:
    def assertion(found: list[Hit]) -> bool:
        scores = [hit.score for hit in found]

        # Near enough for a store that keeps its vectors in single precision.
        if scores != pytest.approx([expected], abs=1e-5):
            raise AssertionError(f"Expected one point scoring [{expected}], got {scores}.")

        return True

    return assertion


def _found_in_order(*names: str) -> Assertion[list[Any]]:
    def assertion(hits: list[Any]) -> bool:
        found = [hit.payload[NAME_FIELD] for hit in hits]

        if found != list(names):
            raise AssertionError(f"Expected {list(names)} found, nearest first; got {found}.")

        return True

    return assertion


def _held_exactly(*expected: Held) -> Assertion[list[Held]]:
    """Exactly these, each once, in whatever order the store holds them."""
    def assertion(held: list[Held]) -> bool:
        if sorted(held, key=lambda one: one.id) != sorted(expected, key=lambda one: one.id):
            raise AssertionError(
                f"Expected exactly {len(expected)} points held, each once; got {len(held)}."
            )

        return True

    return assertion
