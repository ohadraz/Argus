"""The store and the database this module's integration and component cases
run against, and their state between them. Nothing here is used unless asked
for, so the unit cases beside them start nothing.

A real Qdrant rather than a double, because what these tests are about is the
half that cannot be faked: whether a payload survives a round trip, whether a
filter selects only the path it names, whether the same id written twice is one
row or two. A stand-in answers all three the way whoever wrote it expected,
which is the one answer that proves nothing.

The same shape as the incident modules' conftests - one store for the whole run,
an empty one for each test - and for the same reason: several answers to "what
is this suite's state" are several ways for a suite to be dirty.

Readiness is polled here rather than left to Compose. The Qdrant image is
distroless, so there is no shell inside it to run a healthcheck with, and
`up --wait` therefore returns when the container is running - a little before it
will answer. Polling `/readyz` from outside is what closes that gap.

The store is refused in the e2e stack's compose project, as
`postgres_testkit`'s database is, and takes down only the service it brought
up - removed, not just stopped, as a stopped container keeps its project's
network and Docker has only so many to give. There, the store's emptying would
wipe what a running stack's worker is using, and a bare `down` would take the
whole stack down.
"""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Iterator
from typing import Final

import httpx2
import psycopg
import pytest
from argus_testkit import refuse_the_e2e_stacks_project
from postgres import connect_from_env
from qdrant_client import QdrantClient
from vector_store_qdrant.indexing import QdrantIndex, a_client_for_filling_at

# How long a cold container may take to answer. Generous, because the first
# start on a machine that has never pulled the image is the slow one, and a
# suite that fails there fails for a reason that has nothing to do with the code.
LONGEST_WAIT_SECONDS = 60.0
BETWEEN_POLLS_SECONDS = 0.5

# The compose service this suite brings up, and what it takes down. The
# database beside it is `postgres_testkit`'s.
_QDRANT: Final = "qdrant"

# The session that gives this suite a compose project of its own.
_THIS_SUITES_SESSION: Final = "test_module(module='repository_index')"

# The one collection these cases keep passages in. Bound into the store each case
# is handed, as the catch-up loop binds its own where it builds the adapter.
THE_COLLECTION: Final = "repository_index_test"


def _the_stores_url() -> str:
    """Where the store is, as the compose file published it.

    Read from the environment rather than through `QdrantSettings`, because
    this is the suite's own business: a component test reading production
    configuration fails differently depending on what a developer happens to
    have in `.env`.
    """
    port = os.environ.get("ARGUS_QDRANT_PORT", "6333")

    return os.environ.get("ARGUS_QDRANT_URL", f"http://localhost:{port}")


@pytest.fixture(scope="session")
def qdrant() -> Iterator[str]:
    """The store, up for the whole suite and taken down after it.

    Started empty rather than adopted, for the reason the schema is reset: the
    container may be a previous run's, and a run that was killed left its points
    behind.
    """
    refuse_the_e2e_stacks_project(_THIS_SUITES_SESSION)
    subprocess.run(["docker", "compose", "up", "-d", "--wait", _QDRANT], check=True)

    try:
        _wait_until_it_answers(_the_stores_url())
        _drop_every_collection(_the_stores_url())
        yield _the_stores_url()
    finally:
        subprocess.run(["docker", "compose", "down", _QDRANT], check=True)


@pytest.fixture(scope="session")
def this_suites_session() -> str:
    """The nox session that gives this suite a compose project of its own, which
    `postgres_testkit` names where it refuses the e2e stack's."""
    return _THIS_SUITES_SESSION


@pytest.fixture
def records(a_clean_database: None) -> Iterator[psycopg.Connection]:
    """A connection to the database the index keeps its mark in."""
    with connect_from_env() as conn:
        yield conn


def _wait_until_it_answers(url: str) -> None:
    """Polls `/readyz` until the store will serve, or gives up saying so."""
    gave_up_at = time.monotonic() + LONGEST_WAIT_SECONDS

    while time.monotonic() < gave_up_at:
        try:
            if httpx2.get(f"{url}/readyz", timeout=2.0).status_code == httpx2.codes.OK:
                return
        except httpx2.HTTPError:
            pass

        time.sleep(BETWEEN_POLLS_SECONDS)

    raise RuntimeError(
        f"the store at [{url}] did not become ready within "
        f"[{LONGEST_WAIT_SECONDS}] seconds"
    )


def _drop_every_collection(url: str) -> None:
    """Empties the store, by dropping every collection rather than the ones a
    test is expected to have made - so a collection nobody expected goes too."""
    client = a_client_for_filling_at(url)

    try:
        for collection in client.get_collections().collections:
            client.delete_collection(collection.name)
    finally:
        client.close()


@pytest.fixture
def client(qdrant: str) -> Iterator[QdrantClient]:
    """A client onto a store holding nothing, emptied again after the test.

    After rather than before, as the database is: a test leaves the store as it
    found it - the last test of the suite included - and what a failed test
    wrote is still there to read while the failure is. The suite's own start
    empties it once, for whatever a killed run left.

    Asked for directly only by a case about what the store made of a write -
    the index on a field - which is the vendor's account and no port's.
    """
    client = a_client_for_filling_at(qdrant)

    try:
        yield client
    finally:
        client.close()
        _drop_every_collection(qdrant)


@pytest.fixture
def store(client: QdrantClient) -> QdrantIndex:
    """The store as the catch-up loop holds it: the adapter, over `THE_COLLECTION`."""
    return QdrantIndex(client, THE_COLLECTION)
