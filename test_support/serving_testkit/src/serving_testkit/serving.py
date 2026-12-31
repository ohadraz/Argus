"""An app served over HTTP from a thread of the suite's own process.

For a double whose reader needs a real port - an SDK that opens its own
connections, or a server in a process of its own - and nothing else of a
service. A context manager rather than a fixture: which app it is, and for how
long it is served, are the suite's, whose conftest wraps it in a fixture of the
scope it needs.
"""

from __future__ import annotations

import socket
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from threading import Thread
from typing import Any, Final

import uvicorn

# Where an app is served: loopback, by address rather than by name, on whatever
# port the operating system hands out. A port written here - or read from the
# environment, where every copy of a suite reads the same one - is shared by
# every copy running at once: a second checkout's, or a WSL run's, whose
# listeners `wslrelay.exe` forwards to this machine's loopback. One copy's
# client then talks to the other's server.
LOOPBACK: Final = "127.0.0.1"
_ANY_FREE_PORT: Final = 0

# How long a server has to start before it is taken to hang. A guard against a
# hang and nothing tighter: one that fails to start is seen ending and said at
# once, and a start on a machine every suite is loading at once takes many times
# what it takes on an idle one.
_LONG_PAST_ANY_START_SECONDS: Final = 180.0
_BETWEEN_LOOKS_SECONDS: Final = 0.05
# How long a server told to stop waits for a stream a client left open - an MCP
# session's, whose client is gone before the server has seen it go - before it ends it.
_WAITED_FOR_AN_OPEN_STREAM_SECONDS: Final = 1
# How long a server has to let go of its port before it is left to its daemon
# thread.
_LONG_ENOUGH_TO_STOP_SECONDS: Final = 10.0


@contextmanager
def served(app: Callable[..., Any],
           *,
           ssl_certfile: Path | None = None,
           ssl_keyfile: Path | None = None) -> Generator[str]:
    """`app`, an ASGI app, served from a thread of this process, and where: its
    base URL, `https` where it is handed a certificate. Raises `RuntimeError` at
    once where the app fails to start.

    On a socket bound here and handed to the server whole, so it is held from
    the bind on and whatever answers there is this app. The certificate is read
    before the URL is yielded, and a bad one raises here rather than in the
    thread.

    Without uvicorn's own `Date`, which it reads off the wall: a double that
    dates its answers does so by its own clock, and would otherwise send two.
    """
    config = uvicorn.Config(app, log_level="warning", date_header=False,
                            timeout_graceful_shutdown=_WAITED_FOR_AN_OPEN_STREAM_SECONDS,
                            ssl_certfile=ssl_certfile, ssl_keyfile=ssl_keyfile)
    config.load()

    listening = socket.create_server((LOOPBACK, _ANY_FREE_PORT))
    scheme = "https" if config.is_ssl else "http"
    base_url = f"{scheme}://{LOOPBACK}:{listening.getsockname()[1]}"

    server = uvicorn.Server(config)
    serving_it = Thread(target=server.run, kwargs={"sockets": [listening]}, daemon=True)
    serving_it.start()

    try:
        _once_it_started(server, serving_it, base_url)
        yield base_url
    finally:
        server.should_exit = True
        serving_it.join(timeout=_LONG_ENOUGH_TO_STOP_SECONDS)
        listening.close()


def _once_it_started(server: uvicorn.Server, serving_it: Thread, base_url: str) -> None:
    """Waits for `server` to say it started, and says at once that it never will
    where `serving_it`, the thread it runs in, has ended.

    Asked of the server rather than of the app over the wire: which path an app
    answers is its own business - several here have no `/health` - and a request
    no case made would be one more in what a double says it was asked.
    """
    giving_up_at = time.monotonic() + _LONG_PAST_ANY_START_SECONDS

    while time.monotonic() < giving_up_at:
        if server.started:
            return

        if not serving_it.is_alive():
            raise RuntimeError(f"the app served on [{base_url}] stopped before it started")

        time.sleep(_BETWEEN_LOOKS_SECONDS)

    raise RuntimeError(f"the app served on [{base_url}] did not start within "
                       f"[{_LONG_PAST_ANY_START_SECONDS:.0f}] seconds")
