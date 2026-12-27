"""The store and the database this module's integration and component cases
run against - `qdrant_testkit`'s and `postgres_testkit`'s - and what this suite
keeps in each. Nothing here is used unless asked for, so the unit cases beside
them start nothing.

A real Qdrant rather than a double, because what these tests are about is the
half that cannot be faked: whether a payload survives a round trip, whether a
filter selects only the service it names, whether the same incident written
twice is one record or two. A stand-in answers all three the way whoever wrote
it expected, which is the one answer that proves nothing.

A real Postgres beside it, because a record is filed there before anything can
search it: the walk's one write is a row the fence can refuse, and the store is
filled from the rows afterwards. Whether a refused write reaches the store, and
whether a record refiled mid-delivery is delivered again, are questions only
the two together can answer.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Final

import psycopg
import pytest
from postgres import connect_from_env
from qdrant_client import QdrantClient
from vector_store_qdrant.indexing import QdrantIndex

# The one collection these cases keep records in. Bound into the store each case
# is handed, as a process binds its own where it builds the adapter.
THE_COLLECTION: Final = "incidents"


@pytest.fixture(scope="session")
def this_suites_session() -> str:
    """The nox session that gives this suite a compose project of its own, which
    `postgres_testkit` and `qdrant_testkit` name where they refuse the e2e
    stack's."""
    return "test_module(module='incident_memory')"


@pytest.fixture
def records(a_clean_database: None) -> Iterator[psycopg.Connection]:
    """A connection to the database a record is filed in."""
    with connect_from_env() as conn:
        yield conn


@pytest.fixture
def store(client: QdrantClient) -> QdrantIndex:
    """The store as the deliverer holds it: the adapter, over `THE_COLLECTION`.

    `client` is asked for directly only by a case about what the store made of a
    write - the index on a field - which is the vendor's account and no port's.
    """
    return QdrantIndex(client, THE_COLLECTION)
