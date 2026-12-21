"""The store the port's suite runs against, and its state between cases.

A real Redis rather than a stand-in, because what the port's suite is about is
the half that cannot be faked: how the store counts a key named twice or one it
does not hold, and what it leaves. The shop's own image, so what is pinned is
true of the cache the shop keeps.

One store for the whole run and an empty one for each case, as the vector
store's suite has it, and refused in the e2e stack's compose project for its
reason: emptying the store there would wipe what a running stack is using.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from typing import Final

import pytest
from argus_testkit import refuse_the_e2e_stacks_project
from redis import Redis

# The compose service this suite brings up, and takes down.
_REDIS: Final = "redis"

# The session that gives this suite a compose project of its own.
_THIS_SUITES_SESSION: Final = "test_module(module='cache_store')"


def _the_stores_url() -> str:
    """Where the store is, as the compose file published it - read from the
    environment rather than through `RedisSettings`, which is production's, and
    falling back to the compose file's own default, never the shop's 6379."""
    return f"redis://localhost:{os.environ.get('ARGUS_REDIS_PORT', '6380')}"


@pytest.fixture(scope="session")
def redis_url() -> Iterator[str]:
    """The store, up for the whole suite and taken down after it, started empty
    rather than adopted from whatever a killed run left. Its healthcheck asks
    it to answer, so `--wait` returns once it will."""
    refuse_the_e2e_stacks_project(_THIS_SUITES_SESSION)
    subprocess.run(["docker", "compose", "up", "-d", "--wait", _REDIS], check=True)

    try:
        _empty(_the_stores_url())
        yield _the_stores_url()
    finally:
        subprocess.run(["docker", "compose", "down", _REDIS], check=True)


@pytest.fixture
def redis(redis_url: str) -> Iterator[Redis]:
    """A client onto a store holding nothing, emptied again after the case -
    after rather than before, so what a failed case left is still there to read
    while the failure is."""
    client = Redis.from_url(redis_url)

    try:
        yield client
    finally:
        client.flushall()
        client.close()


def _empty(url: str) -> None:
    client = Redis.from_url(url)

    try:
        client.flushall()
    finally:
        client.close()
