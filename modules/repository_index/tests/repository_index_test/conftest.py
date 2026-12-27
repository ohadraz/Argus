"""The store and the database this module's integration and component cases
run against - `qdrant_testkit`'s and `postgres_testkit`'s - and what this suite
keeps in each. Nothing here is used unless asked for, so the unit cases beside
them start nothing.

A real Qdrant rather than a double, because what these tests are about is the
half that cannot be faked: whether a payload survives a round trip, whether a
filter selects only the path it names, whether the same id written twice is one
row or two. A stand-in answers all three the way whoever wrote it expected,
which is the one answer that proves nothing.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Final

import psycopg
import pytest
from postgres import connect_from_env
from qdrant_client import QdrantClient
from vector_store_qdrant.indexing import QdrantIndex

# The one collection these cases keep passages in. Bound into the store each case
# is handed, as the catch-up loop binds its own where it builds the adapter.
THE_COLLECTION: Final = "repository_index_test"


@pytest.fixture(scope="session")
def this_suites_session() -> str:
    """The nox session that gives this suite a compose project of its own, which
    `postgres_testkit` and `qdrant_testkit` name where they refuse the e2e
    stack's."""
    return "test_module(module='repository_index')"


@pytest.fixture
def records(a_clean_database: None) -> Iterator[psycopg.Connection]:
    """A connection to the database the index keeps its mark in."""
    with connect_from_env() as conn:
        yield conn


@pytest.fixture
def store(client: QdrantClient) -> QdrantIndex:
    """The store as the catch-up loop holds it: the adapter, over `THE_COLLECTION`.

    `client` is asked for directly only by a case about what the store made of a
    write - the index on a field - which is the vendor's account and no port's,
    and by those that open a collection for each repository.
    """
    return QdrantIndex(client, THE_COLLECTION)
