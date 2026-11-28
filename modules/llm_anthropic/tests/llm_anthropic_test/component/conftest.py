"""The Anthropic stand-in, and nothing else.

A component test runs the adapter entire - the SDK client it builds, the
request it sends, the message it reads back - and stands in for only what it
cannot be: Anthropic. The stand-in is the one every stack replays through, so
what is exercised here is the same adapter the demo runs, reached the same way.

In a thread rather than a process, on a socket bound here to whatever port the
operating system hands out. Emptied after each test, so answers seeded by one
test are not served to another.
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from typing import Final

import httpx2
import pytest
import uvicorn
from anthropic_double.server import app as anthropic_double_app

_A_MOMENT: Final = 0.05
# A guard against a hang and nothing tighter: a stand-in that fails to start is
# seen ending and said at once.
_LONG_PAST_ANY_START: Final = 180.0
_LONG_ENOUGH_TO_STOP: Final = 10.0
_LOOPBACK: Final = "127.0.0.1"
_ANY_FREE_PORT: Final = 0


@pytest.fixture(scope="session", autouse=True)
def stand_in() -> Iterator[str]:
    """The stand-in's address, listening for the whole suite and stopped
    after it."""
    listening = socket.create_server((_LOOPBACK, _ANY_FREE_PORT))
    base_url = f"http://{_LOOPBACK}:{listening.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(anthropic_double_app, log_level="warning"))
    serving = threading.Thread(target=server.run, kwargs={"sockets": [listening]}, daemon=True)
    serving.start()
    try:
        _once_it_answers(serving, base_url)
        yield base_url
    finally:
        server.should_exit = True
        serving.join(timeout=_LONG_ENOUGH_TO_STOP)
        listening.close()


@pytest.fixture(autouse=True)
def nothing_left_seeded(stand_in: str) -> Iterator[None]:
    """Empties the stand-in after each test - after rather than before, so what
    a failed test seeded is still there to read while the failure is."""
    yield

    httpx2.post(f"{stand_in}/double-control/reset").raise_for_status()


def _once_it_answers(serving: threading.Thread, base_url: str) -> None:
    giving_up_at = time.monotonic() + _LONG_PAST_ANY_START
    while time.monotonic() < giving_up_at:
        if not serving.is_alive():
            raise RuntimeError(f"the anthropic stand-in stopped before it answered on {base_url}")
        try:
            httpx2.get(f"{base_url}/health", timeout=_A_MOMENT).raise_for_status()
            return
        except (httpx2.HTTPError, OSError):
            time.sleep(_A_MOMENT)

    raise RuntimeError(
        f"the anthropic stand-in did not answer on {base_url} within {_LONG_PAST_ANY_START:.0f}s"
    )
