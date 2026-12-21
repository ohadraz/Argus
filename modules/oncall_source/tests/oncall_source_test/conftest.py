"""The PagerDuty double, and nothing else.

A case of the adapter on its wire runs it entire - the client PagerDuty's SDK builds,
the requests it makes, the answers it unwraps - and stands in for only what it
cannot be: PagerDuty. The double is what every stack already points at, so
what is exercised here is the same adapter the demo runs, reached the same way.

In a thread rather than a container, because it is a Python app and not a
service; over TLS, with a certificate minted for this suite, because the SDK
will address nothing else. Emptied after each case that names it, so that
incidents staged by one case do not read back as another's.

Started only for a case that names it, so the suite's unit cases start
nothing.
"""

from __future__ import annotations

import socket
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx2
import pytest
import uvicorn
from pagerduty_double import app as pagerduty_double_app
from pagerduty_double.certificate import a_self_signed_certificate

_A_MOMENT = 0.05
# How long the double has to answer before it is taken to hang. A guard against
# a hang and nothing tighter: a double that fails to start is seen ending and
# said at once, and a start on a machine every suite is loading at once takes
# many times what it takes on an idle one.
_LONG_PAST_ANY_START = 180.0
_LONG_ENOUGH_TO_STOP = 10.0
# Where the double listens: loopback, by address rather than by name, on
# whatever port the operating system hands out.
_LOOPBACK = "127.0.0.1"
_ANY_FREE_PORT = 0


@pytest.fixture(scope="session")
def pagerduty_serving() -> Iterator[str]:
    """The double, listening for the whole suite and stopped after it.

    On a socket bound here, to a port the operating system hands out, and
    handed to the server whole: a port written down is shared by a second
    checkout's run or a WSL one. The certificate is read into memory as the
    server is configured, so its folder goes before anything is served.
    """
    listening = socket.create_server((_LOOPBACK, _ANY_FREE_PORT))
    base_url = f"https://{_LOOPBACK}:{listening.getsockname()[1]}"

    with tempfile.TemporaryDirectory(prefix="pagerduty-double-tls-",
                                     ignore_cleanup_errors=True) as written_to:
        certificate, key = a_self_signed_certificate(Path(written_to))
        config = uvicorn.Config(pagerduty_double_app, log_level="warning",
                                ssl_certfile=certificate, ssl_keyfile=key)
        config.load()

    server = uvicorn.Server(config)
    serving = threading.Thread(target=server.run, kwargs={"sockets": [listening]}, daemon=True)
    serving.start()
    try:
        _once_it_answers(serving, base_url)
        yield base_url
    finally:
        server.should_exit = True
        serving.join(timeout=_LONG_ENOUGH_TO_STOP)
        listening.close()


@pytest.fixture
def pagerduty(pagerduty_serving: str) -> Iterator[str]:
    """The double's address, for a case that names it, and the double
    emptied after that case - after rather than before, so a case leaves it as
    it found it, and what a failed case staged is still there to read while the
    failure is."""
    yield pagerduty_serving

    httpx2.post(f"{pagerduty_serving}/double-control/reset", verify=False).raise_for_status()


def _once_it_answers(serving: threading.Thread, base_url: str) -> None:
    """Waits for the double at `base_url`, rather than guessing at how long a
    thread takes - and says at once that it will never answer where `serving`
    has ended."""
    giving_up_at = time.monotonic() + _LONG_PAST_ANY_START
    while time.monotonic() < giving_up_at:
        if not serving.is_alive():
            raise RuntimeError(
                f"the pagerduty double stopped before it answered on {base_url}"
            )
        try:
            httpx2.get(f"{base_url}/health", timeout=_A_MOMENT, verify=False).raise_for_status()
            return
        except (httpx2.HTTPError, OSError):
            time.sleep(_A_MOMENT)

    raise RuntimeError(
        f"the pagerduty double did not answer on {base_url} within "
        f"{_LONG_PAST_ANY_START:.0f}s"
    )
