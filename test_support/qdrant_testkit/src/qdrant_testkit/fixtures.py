"""The vector store a suite runs against, and its state between cases - one
answer for every suite that needs one, since several answers to that question
would be several ways for a suite to be dirty.

A pytest plugin, loaded wherever this kit is installed - which is where a
suite's `dev` group names it - and imposing nothing there: no fixture here is
autouse, so a suite's unit cases start no container. What a suite keeps in the
store is its own: the collection, and the adapter over `client` that is bound
to it, are its conftest's.

A suite that asks for `qdrant` names the nox session that gives it a compose
project of its own, as a session-scoped `this_suites_session` - the name
`postgres_testkit` asks for too, so a suite on both says it once.

The vendor's client is imported by the fixtures that need it rather than here.
pytest imports a plugin in every run where the kit is installed, a workspace's
`.venv` is every suite's, and the client brings numpy and grpc with it: at the
top, every suite would wait for them, and none would start on a machine that
refuses one of their binaries.

A kit of its own rather than part of `argus_testkit`, which depends on nothing in
this workspace: this one reaches `vector_store_qdrant` for the client, and the
kit every suite is written in would otherwise install the vendor's with it.
"""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Iterator
from typing import TYPE_CHECKING, Final

import httpx2
import pytest
from argus_testkit import refuse_the_e2e_stacks_project

if TYPE_CHECKING:
    from qdrant_client import QdrantClient

# The compose service a suite brings up, and what it takes down.
_QDRANT: Final = "qdrant"

# How long a cold container may take to answer. Generous, because the first
# start on a machine that has never pulled the image is the slow one, and a
# suite that fails there fails for a reason that has nothing to do with the code.
_LONGEST_WAIT_SECONDS: Final = 60.0
_BETWEEN_POLLS_SECONDS: Final = 0.5
# How long one look at whether it is ready waits for its answer.
_A_POLL_SECONDS: Final = 2.0


@pytest.fixture(scope="session")
def qdrant(this_suites_session: str) -> Iterator[str]:
    """The store's address, the store up for the whole suite and taken down
    after it.

    Started empty rather than adopted: the container may be a previous run's,
    and a run that was killed left its points behind.

    Refused in the e2e stack's compose project, where the emptying would wipe
    what a running stack's worker is using. Takes down only the store on the way
    out - removed, not just stopped, as a stopped container keeps its project's
    network and Docker has only so many to give - so a project shared by mistake
    still keeps its other services.
    """
    refuse_the_e2e_stacks_project(this_suites_session)
    subprocess.run(["docker", "compose", "up", "-d", "--wait", _QDRANT], check=True)

    try:
        url = _the_stores_url()
        _wait_until_it_answers(url)
        _drop_every_collection(url)
        yield url
    finally:
        subprocess.run(["docker", "compose", "down", _QDRANT], check=True)


@pytest.fixture
def client(qdrant: str) -> Iterator[QdrantClient]:
    """A client onto a store holding nothing, emptied again after the test.

    After rather than before, as `postgres_testkit` empties the database: a test
    leaves the store as it found it - the last test of the suite included - and
    what a failed test wrote is still there to read while the failure is. The
    suite's own start empties it once, for whatever a killed run left.
    """
    from vector_store_qdrant.indexing import a_client_for_filling_at

    client = a_client_for_filling_at(qdrant)

    try:
        yield client
    finally:
        client.close()
        _drop_every_collection(qdrant)


def _the_stores_url() -> str:
    """Where the store is, as the compose file published it.

    Read from the environment rather than through `QdrantSettings`, because
    this is the suite's own business: a test reading production configuration
    fails differently depending on what a developer happens to have in `.env`.
    """
    port = os.environ.get("ARGUS_QDRANT_PORT", "6333")

    return os.environ.get("ARGUS_QDRANT_URL", f"http://localhost:{port}")


def _wait_until_it_answers(url: str) -> None:
    """Polls `/readyz` until the store will serve, or gives up saying so.

    Polled here rather than left to Compose. The Qdrant image is distroless, so
    there is no shell inside it to run a healthcheck with, and `up --wait`
    therefore returns when the container is running - a little before it will
    answer.
    """
    gave_up_at = time.monotonic() + _LONGEST_WAIT_SECONDS

    while time.monotonic() < gave_up_at:
        try:
            if httpx2.get(f"{url}/readyz",
                          timeout=_A_POLL_SECONDS).status_code == httpx2.codes.OK:
                return
        except httpx2.HTTPError:
            pass

        time.sleep(_BETWEEN_POLLS_SECONDS)

    raise RuntimeError(
        f"the store at [{url}] did not become ready within "
        f"[{_LONGEST_WAIT_SECONDS}] seconds"
    )


def _drop_every_collection(url: str) -> None:
    """Empties the store, by dropping every collection rather than the ones a
    test is expected to have made - so a collection nobody expected goes too."""
    from vector_store_qdrant.indexing import a_client_for_filling_at

    client = a_client_for_filling_at(url)

    try:
        for collection in client.get_collections().collections:
            client.delete_collection(collection.name)
    finally:
        client.close()
