"""The store this module's suites run against - the wire suites and the port's
suite alike - which is `qdrant_testkit`'s, and the adapter over it.

A real Qdrant rather than a double, because what these tests are about is the
half that cannot be faked: whether a condition is applied while the store ranks,
whether a floor is, whether a payload survives the round trip. A stand-in answers
all of them the way whoever wrote it expected, which is the one answer that
proves nothing.
"""

from __future__ import annotations

import pytest
from qdrant_client import QdrantClient
from vector_store_qdrant.indexing import QdrantIndex

from vector_store_qdrant_test.framework.collection import THE_COLLECTION


@pytest.fixture(scope="session")
def this_suites_session() -> str:
    """The nox session that gives this suite a compose project of its own, which
    `qdrant_testkit` names where it refuses the e2e stack's."""
    return "test_module(module='vector_store_qdrant')"


@pytest.fixture
def store(client: QdrantClient) -> QdrantIndex:
    """The whole store, over `THE_COLLECTION`: what a corpus builder holds, and a
    search besides."""
    return QdrantIndex(client, THE_COLLECTION)
