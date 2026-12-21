"""A Stripe on loopback, and nothing else.

A case of the adapter on its wire runs it entire - the client Stripe's SDK builds, the
HTTP client it sends through, the pages it fetches - and stands in for only
what it cannot be: Stripe. `stripe_world` answers in Stripe's shapes from
whatever a case holds on it.

In a thread rather than a container, because it is a few lines of Python and
not a service; over plain HTTP, which the SDK addresses as readily as HTTPS.
Emptied after each test so that charges held by one test do not read back as
another's. Served only for a case that names it, so the suite's unit cases
start nothing.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from typing import Final

import pytest

from revenue_source_test.framework.stripe_world import StripeWorld

# Where the stand-in listens: loopback, by address rather than by name, on
# whatever port the operating system hands out.
_LOOPBACK: Final = "127.0.0.1"
_ANY_FREE_PORT: Final = 0


@pytest.fixture(scope="session")
def stripe_world() -> StripeWorld:
    return StripeWorld()


@pytest.fixture(scope="session")
def stripe(stripe_world: StripeWorld) -> Iterator[str]:
    """Stripe's address, listening for the whole suite and stopped after it.

    Listening once the server is built - its socket is bound and listening
    before `serve_forever` takes the first request - so nothing waits to see it
    answer.
    """
    server = ThreadingHTTPServer((_LOOPBACK, _ANY_FREE_PORT), stripe_world.handler)
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()
    try:
        yield f"http://{_LOOPBACK}:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(autouse=True)
def nothing_left_held(stripe_world: StripeWorld) -> Iterator[None]:
    """Empties the stand-in after each test - after rather than before, so what
    a failed test held is still there to read while the failure is."""
    yield

    stripe_world.empty()
