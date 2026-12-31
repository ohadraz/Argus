"""The writing side, against a real Qdrant and against a client that only records.

What the port promises of a write - one id kept twice is one point, a point
forgotten is gone, what is held under one value leaves out another - is the
port's suite's (`test_port.py`), asked of this adapter and the double
alike. What is left here is Qdrant's own: the index on a field, which a local
client accepts, warns that it does nothing, and reports no schema for.

What a real store cannot show is an index rebuilt to the same shape: it reads
the same before and after. `ensure` runs on every write, so a field indexed
again on every call is asked of a client that records what it was told to do.

Nor will a real store limit how often it is asked, or answer in another version's
words, on demand. Both are asked of a client that fails on cue, with the failures
the vendor's own client raises for them.
"""

from __future__ import annotations

from collections.abc import Callable
from json import JSONDecodeError
from typing import Any
from unittest.mock import Mock, create_autospec
from uuid import NAMESPACE_URL, uuid5

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
)
from core.vector_store import (
    Equals,
    Held,
    StoredVector,
    VectorQueryRefused,
    VectorStoreUnavailable,
    VectorStoreUnreachable,
    VectorStoreUnreadable,
)
from httpx import Client, Headers
from qdrant_client import QdrantClient
from qdrant_client.common.client_exceptions import QdrantException, ResourceExhaustedResponse
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from qdrant_client.models import (
    CollectionInfo,
    KeywordIndexParams,
    KeywordIndexType,
    PayloadIndexInfo,
    PayloadSchemaType,
)
from vector_store_qdrant.indexing import QdrantIndex, a_client_for_filling_at

from vector_store_qdrant_test.framework.collection import THE_COLLECTION

DONT_CARE_COLLECTION = "dont-care-collection"

SOME_WIDTH = 4
SOME_VECTOR = [0.1, 0.2, 0.3, 0.4]

SOME_FIELD = "path"
SOME_PATH = "src/shop/summary.py"

# What each point says, under the field a reader would read it from.
TEXT_FIELD = "text"
SOME_TEXT = "def summary() -> None: ..."

# How the store describes a field indexed for exact matches, and one indexed to
# serve a prefix too.
INDEXED_FOR_EXACT_MATCHES = PayloadIndexInfo(data_type=PayloadSchemaType.KEYWORD, points=0)
INDEXED_FOR_PREFIXES = PayloadIndexInfo(
    data_type=PayloadSchemaType.KEYWORD,
    params=KeywordIndexParams(type=KeywordIndexType.KEYWORD, prefix=True),
    points=0
)

DONT_CARE_WORDS = "dont care"
DONT_CARE_SECONDS = 3


def _the_store_answered(status: int) -> UnexpectedResponse:
    """The vendor's client over an answer that is no success - here rather than
    among the helpers below, since the cases' parameters are built from it."""
    return UnexpectedResponse(status_code=status, reason_phrase="", content=b"",
                              headers=Headers())


# How the vendor's client says each failure, and what it is in the port's words.
# A rate limit is said three ways: by whether the store said how long to wait, and
# in seconds or as a date. An answer in another shape is wrapped as a store never
# reached is, and told from it only by what is inside; one that is no JSON, or no
# text at all, is not wrapped.
EVERY_FAILURE = pytest.mark.parametrize(("failure", "said_as"), [
    pytest.param(ResourceExhaustedResponse(DONT_CARE_WORDS, DONT_CARE_SECONDS),
                 VectorStoreUnavailable, id="a rate limit saying how long"),
    pytest.param(QdrantException(DONT_CARE_WORDS), VectorStoreUnavailable,
                 id="a rate limit saying until when"),
    pytest.param(_the_store_answered(429), VectorStoreUnavailable,
                 id="a rate limit not saying how long"),
    pytest.param(_the_store_answered(503), VectorStoreUnavailable, id="its own failure"),
    pytest.param(ResponseHandlingException(ConnectionError(DONT_CARE_WORDS)),
                 VectorStoreUnreachable, id="never reached"),
    pytest.param(ResponseHandlingException(ValueError(DONT_CARE_WORDS)), VectorStoreUnreadable,
                 id="an answer in another shape"),
    pytest.param(JSONDecodeError(DONT_CARE_WORDS, "<html>", 0), VectorStoreUnreadable,
                 id="an answer that is no JSON"),
    pytest.param(UnicodeDecodeError("utf-8", b"\xe9", 0, 1, DONT_CARE_WORDS),
                 VectorStoreUnreadable, id="an answer that is no UTF-8"),
    pytest.param(_the_store_answered(400), VectorQueryRefused, id="a refusal")
])


@pytest.mark.unit
@EVERY_FAILURE
@pytest.mark.parametrize("ask", [
    pytest.param(lambda index: index.ensure(width=SOME_WIDTH, indexed_field=SOME_FIELD,
                                            matched_by_prefix=False), id="made ready"),
    pytest.param(lambda index: index.upsert([_a_point(SOME_PATH, SOME_TEXT)]), id="kept"),
    pytest.param(lambda index: index.delete([_a_point(SOME_PATH, SOME_TEXT).id]), id="forgotten"),
    pytest.param(lambda index: index.held((), with_payload=False), id="read back")
])
def test_a_failure_of_the_writing_side_says_whether_waiting_mends_it(
    ask: Callable[[QdrantIndex], object], failure: Exception, said_as: type[Exception]
) -> None:
    # The processes that fill a store ask again for as long as it is out of
    # reach, so what never passes has to be told from what does: a store
    # upgraded past its client, slept off as an outage, is a corpus that stops
    # growing with nothing but warnings to say so.
    Scenario() \
        .given(a_client := _a_client_failing_with(failure)) \
        .when(attempting(lambda: ask(QdrantIndex(a_client, DONT_CARE_COLLECTION)))) \
        .then(an_error_was_raised(said_as))


@pytest.mark.unit
@pytest.mark.parametrize(("failure", "raised"), [
    pytest.param(ResponseHandlingException(ValueError(DONT_CARE_WORDS)), VectorStoreUnreachable,
                 id="an answer in another shape"),
    pytest.param(JSONDecodeError(DONT_CARE_WORDS, "<html>", 0), VectorStoreUnreachable,
                 id="an answer that is no JSON"),
    pytest.param(_the_store_answered(429), VectorStoreUnavailable,
                 id="a rate limit not saying how long"),
    pytest.param(ResourceExhaustedResponse(DONT_CARE_WORDS, DONT_CARE_SECONDS),
                 VectorStoreUnavailable, id="a rate limit saying how long")
])
def test_a_search_says_these_failures_as_every_search_does(failure: Exception,
                                                           raised: type[Exception]) -> None:
    # A search is asked once, by whichever side holds the store, so an answer
    # nobody can read is a store unreached: that waiting never mends it is said
    # to the writes alone, which would otherwise wait without end.
    dont_care_limit = 1

    Scenario() \
        .given(a_client := _a_client_failing_with(failure)) \
        .when(attempting(lambda: QdrantIndex(a_client, DONT_CARE_COLLECTION).nearest(
            SOME_VECTOR, limit=dont_care_limit, where=(), floor=None
        ))) \
        .then(an_error_was_raised(raised))


@pytest.mark.integration
def test_the_field_every_search_narrows_by_is_indexed_as_a_keyword(
    store: QdrantIndex, client: QdrantClient
) -> None:
    # Narrowing during the search rather than after it is why a store like this
    # was chosen, and without the index the narrowing is a scan - correct, and
    # slower with every point, which surfaces as a search that used to be quick.
    Scenario() \
        .given(calling(lambda: store.ensure(width=SOME_WIDTH, indexed_field=SOME_FIELD,
                                            matched_by_prefix=False))) \
        .when(lambda: client.get_collection(THE_COLLECTION)) \
        .then(_the_payload_field_indexed_is(SOME_FIELD))


@pytest.mark.integration
def test_a_field_matched_by_prefix_is_indexed_as_a_keyword_too(
    store: QdrantIndex, client: QdrantClient
) -> None:
    # The repository index's path, which a reader scopes by prefix. Still a
    # keyword, so an exact match on one file is as cheap as it was.
    Scenario() \
        .given(calling(lambda: store.ensure(width=SOME_WIDTH, indexed_field=SOME_FIELD,
                                            matched_by_prefix=True))) \
        .when(lambda: client.get_collection(THE_COLLECTION)) \
        .then(all_of(
            _the_payload_field_indexed_is(SOME_FIELD),
            _the_payload_field_serves_a_prefix(SOME_FIELD)
        ))


@pytest.mark.integration
def test_a_field_indexed_before_it_was_matched_by_prefix_is_indexed_again_keeping_its_points(
    store: QdrantIndex, client: QdrantClient
) -> None:
    # Every repository index made before its path was scoped by prefix. Asked a
    # prefix, a plain keyword index still answers - by scanning - so nothing
    # would ever say the collection wanted rebuilding. Indexed again rather
    # than dropped, so a deployment does not begin with an empty corpus.
    some_point = _a_point(SOME_PATH, SOME_TEXT)

    Scenario() \
        .given(_kept(store, some_point)) \
        .when(lambda: _ensured_for_prefixes_then_held(store)) \
        .then(all_of(
            _exactly_these_ids({some_point.id}),
            _as_the_store_now_describes_it(client, _the_payload_field_serves_a_prefix(SOME_FIELD))
        ))


@pytest.mark.integration
def test_the_side_that_fills_the_store_waits_longer_than_the_vendors_client_would(
    qdrant: str
) -> None:
    # Told nothing, the vendor's client waits as long as the HTTP client beneath
    # it does. A busy store takes longer than that to index a field, and a build
    # given up on is said as a store out of reach while it is still working.
    with Client() as told_nothing:
        how_long_it_waits_by_itself = told_nothing.timeout.read

    Scenario() \
        .given(how_long_it_waits_by_itself) \
        .when(lambda: a_client_for_filling_at(qdrant)) \
        .then(_it_waits_longer_than(how_long_it_waits_by_itself))


@pytest.mark.unit
def test_a_field_already_indexed_for_prefixes_is_left_alone() -> None:
    # `ensure` runs before every write. An index dropped and built again each
    # time would leave every search between the two scanning, over and over.
    Scenario() \
        .given(a_client := _a_client_onto_a_collection_indexing(INDEXED_FOR_PREFIXES)) \
        .when(lambda: QdrantIndex(a_client, DONT_CARE_COLLECTION).ensure(
            width=SOME_WIDTH, indexed_field=SOME_FIELD, matched_by_prefix=True
        )) \
        .then(_the_index_was_left_alone(a_client))


@pytest.mark.unit
def test_a_field_matched_exactly_keeps_the_index_it_has() -> None:
    # Long-term memory's service, asked only for an exact value: the keyword
    # index it was made with already answers that, so nothing is rebuilt.
    Scenario() \
        .given(a_client := _a_client_onto_a_collection_indexing(INDEXED_FOR_EXACT_MATCHES)) \
        .when(lambda: QdrantIndex(a_client, DONT_CARE_COLLECTION).ensure(
            width=SOME_WIDTH, indexed_field=SOME_FIELD, matched_by_prefix=False
        )) \
        .then(_the_index_was_left_alone(a_client))


def _a_point(path: str, text: str) -> StoredVector:
    """A point whose id is derived from what it is, as both corpora derive theirs."""
    return StoredVector(id=str(uuid5(NAMESPACE_URL, f"{path}:{text}")),
                        vector=SOME_VECTOR,
                        payload={SOME_FIELD: path, TEXT_FIELD: text})


def _kept(store: QdrantIndex, *points: StoredVector) -> list[StoredVector]:
    store.ensure(width=SOME_WIDTH, indexed_field=SOME_FIELD, matched_by_prefix=False)
    store.upsert(list(points))

    return list(points)


def _a_client_failing_with(failure: Exception) -> Any:
    """A client whose first request fails so, whichever request that is: a point
    is kept without first asking whether the collection is there."""
    client = create_autospec(QdrantClient, instance=True)
    client.collection_exists.side_effect = failure
    client.upsert.side_effect = failure

    return client


def _a_client_onto_a_collection_indexing(indexed: PayloadIndexInfo) -> Any:
    """A client onto a collection that exists, whose field is indexed as given."""
    client = create_autospec(QdrantClient, instance=True)
    client.collection_exists.return_value = True
    client.get_collection.return_value = Mock(payload_schema={SOME_FIELD: indexed})

    return client


def _ensured_for_prefixes_then_held(store: QdrantIndex) -> list[Held]:
    store.ensure(width=SOME_WIDTH, indexed_field=SOME_FIELD, matched_by_prefix=True)

    return store.held([Equals(field=SOME_FIELD, value=SOME_PATH)], with_payload=False)


def _exactly_these_ids(expected: set[str]) -> Assertion[list[Held]]:
    def assertion(held: list[Held]) -> bool:
        ids = {one.id for one in held}

        if ids != expected:
            raise AssertionError(
                f"Expected exactly {sorted(expected)} held, and {sorted(ids)} were."
            )

        return True

    return assertion


def _it_waits_longer_than(seconds: float | None) -> Assertion[QdrantClient]:
    """Closes the client once it has been read: nothing else holds it."""
    def assertion(client: QdrantClient) -> bool:
        waits = client.init_options["timeout"]
        client.close()

        if seconds is None:
            raise AssertionError("Expected a limit to compare with, and there was none.")

        if waits is None or waits <= seconds:
            raise AssertionError(
                f"Expected an answer waited for longer than [{seconds}] seconds, and "
                f"the client was told [{waits}]."
            )

        return True

    return assertion


def _the_index_was_left_alone(client: Any) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        dropped = client.delete_payload_index.call_count
        made = client.create_payload_index.call_count

        if dropped or made:
            raise AssertionError(
                f"Expected the field's index left as it was, and it was dropped "
                f"[{dropped}] time(s) and made [{made}] time(s)."
            )

        return True

    return assertion


def _as_the_store_now_describes_it(client: QdrantClient,
                                   described: Assertion[CollectionInfo]) -> Assertion[object]:
    """`described`, asked of the collection as the store describes it after the
    case ran rather than of what the case returned."""
    def assertion(dont_care_result: object) -> bool:
        return described(client.get_collection(THE_COLLECTION))

    return assertion


def _the_payload_field_indexed_is(field: str) -> Assertion[CollectionInfo]:
    """The store's own account of which field it can narrow on cheaply."""
    def assertion(described: CollectionInfo) -> bool:
        indexed = dict(described.payload_schema or {})

        if field not in indexed:
            raise AssertionError(
                f"Expected [{field}] to carry a payload index, and the collection "
                f"indexes {sorted(indexed)} - so every search narrowing by it is "
                f"answered by scanning."
            )

        if indexed[field].data_type != PayloadSchemaType.KEYWORD:
            raise AssertionError(
                f"Expected [{field}] indexed as a keyword, and it is indexed as "
                f"[{indexed[field].data_type}] - a filter matching an exact value "
                f"has nothing to traverse."
            )

        return True

    return assertion


def _the_payload_field_serves_a_prefix(field: str) -> Assertion[CollectionInfo]:
    """The store's own account of whether a prefix asked of the field is
    traversed rather than scanned for."""
    def assertion(described: CollectionInfo) -> bool:
        indexed = dict(described.payload_schema or {}).get(field)
        params = indexed.params if indexed is not None else None

        if not (isinstance(params, KeywordIndexParams) and params.prefix):
            raise AssertionError(
                f"Expected [{field}] indexed to serve a prefix, and its index is "
                f"described as [{indexed}] - so every search scoped by it is "
                f"answered by scanning."
            )

        return True

    return assertion
