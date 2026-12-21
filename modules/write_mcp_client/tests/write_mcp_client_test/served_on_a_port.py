"""A double's app served over HTTP, for a write server in a process of its own."""

from __future__ import annotations

import socket
from collections.abc import Callable, Generator
from contextlib import contextmanager
from threading import Thread
from typing import Any

import uvicorn

# Where the servers listen: loopback, on whatever port the operating system
# hands out. A port written here is shared by every copy of this suite running
# at once - a second checkout's, or a WSL run's, whose listeners `wslrelay.exe`
# forwards to this machine's loopback - and one copy's client then talks to the
# other's server.
LOOPBACK = "127.0.0.1"
ANY_FREE_PORT = 0
# How long a server has to let go of its port before it is left to its daemon
# thread.
LONG_ENOUGH_TO_STOP_SECONDS = 10.0


@contextmanager
def served(app: Callable[..., Any]) -> Generator[str]:
    """`app` served from a thread of this process, and where.

    On a socket bound here and handed to the server whole. It listens from the
    moment it is bound, so a request made before the server is up waits for it
    rather than being refused. Without uvicorn's own `Date`, which it reads off
    the wall: each double dates its answers by its own clock.
    """
    listening = socket.create_server((LOOPBACK, ANY_FREE_PORT))
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", date_header=False))
    serving_it = Thread(target=server.run, kwargs={"sockets": [listening]}, daemon=True)
    serving_it.start()

    try:
        yield f"http://{LOOPBACK}:{listening.getsockname()[1]}"
    finally:
        server.should_exit = True
        serving_it.join(timeout=LONG_ENOUGH_TO_STOP_SECONDS)
        listening.close()
