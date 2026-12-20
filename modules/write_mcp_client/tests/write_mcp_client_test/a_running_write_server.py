"""The real write server, running for one test in front of an Unleash that is not.

`a_running_write_mcp` serves `unleash_double` on a port of its own and starts a
real `write_mcp_server` process pointed at it, so a test can prove
`write_mcp_client` reaches a real server without Docker or a real provider.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from typing import Final

import uvicorn
from argus_testkit import a_free_port
from core import get_settings
from mcp.server.streamable_http import CONTENT_TYPE_JSON, CONTENT_TYPE_SSE
from mcp.types import (
    ClientCapabilities,
    Implementation,
    InitializeRequest,
    InitializeRequestParams,
    InitializeResult,
    JSONRPCRequest,
    JSONRPCResponse,
)
from mcp_types.version import LATEST_HANDSHAKE_VERSION
from unleash_double import HeldByUnleash, serving

# Where the servers listen: loopback, on whatever port the operating system
# hands out. A port written here is shared by every copy of this suite running
# at once - a second checkout's, or a WSL run's, whose listeners `wslrelay.exe`
# forwards to this machine's loopback - and one copy's client then talks to the
# other's server.
LOOPBACK = "127.0.0.1"
ANY_FREE_PORT = 0
# How long a started server has to answer before it is taken to hang. A guard
# against a hang and nothing tighter: a server that fails to start is seen
# exiting and said at once, and with every suite running at once a start that
# takes three seconds idle has been measured at over fifteen.
LONG_PAST_ANY_START_SECONDS = 180.0
A_MOMENT_BETWEEN_KNOCKS_SECONDS = 0.2
# How long one knock on a starting server waits for its answer.
A_KNOCK_SECONDS = 1.0
# How long the provider has to let go of its port before it is left to its
# daemon thread.
LONG_ENOUGH_TO_STOP_SECONDS = 10.0

# Who the write tier says it is when a session is opened over MCP: the name its
# server is built with. What a knock is answered with before the server counts
# as up - any other answer on the port is somebody else's.
THE_WRITE_TIER = "argus-write-mcp"
# Where it serves MCP, and the parts of the protocol a knock speaks: JSON-RPC's
# version, the one request's id, who is knocking, and the field of a
# server-sent event that carries the answer. The knock opens a session as the
# client does, at the newest version the SDK opens one with by handshake
# (`LATEST_HANDSHAKE_VERSION`, from the SDK's own types package): its newest
# version of all is one spoken without a handshake.
MCP_PATH: Final = "/mcp"
JSONRPC_VERSION: Final = "2.0"
A_KNOCK_ID = 1
THE_KNOCKER = Implementation(name="write-mcp-client-suite", version="0")
SSE_DATA_FIELD: Final = "data:"

DONT_CARE_ADMIN_TOKEN = "*:*.dont-care-admin-token"
DONT_CARE_FRONTEND_TOKEN = "default:production.dont-care-frontend-token"
# The name the provider records Argus's own writes under, and the one the server
# is told to recognise as its own. Set rather than left to the default, so a
# developer's own `.env` cannot move it.
THE_ARGUS_ACTOR = "Argus"
# The environment the provider holds every flag in, set for the same reason.
THE_ENVIRONMENT = "production"

# The provider's own clock as a test finds it, which stands still until the test
# moves it: every answer is sent with it as its `Date`, which is what a flag's
# plan is dated by and what the history is then asked from.
THE_PROVIDER_S_TIME = datetime(2026, 8, 20, 11, 30, tzinfo=UTC)


@contextmanager
def a_running_write_mcp() -> Generator[HeldByUnleash]:
    """Runs a flag provider holding no flag, and a real `write_mcp_server`
    process in front of it. The server holds one run, `THE_RUN_HELD`, in place
    of a database's (`a_write_server_holding_one_run`).

    Yields what the provider holds, so a test can stage flags and what somebody
    did to them before calling through the client, and read back afterwards
    whether the world actually changed.

    A context manager rather than a `conftest.py` fixture: mypy identifies a
    module by its filename, so a second `conftest` anywhere under `modules/`
    collides with the first and aborts the whole type-check run. This file's
    name is its own, and the test wraps it in a one-line fixture.

    The server is handed a port the operating system just said was free, and
    counts as up only once it answers as the write tier on it.
    """
    # Evaluation without its lag: the server is a process of its own, so its wait
    # between looks would be real time.
    held = HeldByUnleash(environment=THE_ENVIRONMENT, signed_in_as=THE_ARGUS_ACTOR,
                         now=THE_PROVIDER_S_TIME, evaluation_lags=False)

    with _served(held) as provider_url:
        write_mcp_port = a_free_port()
        env = os.environ.copy()
        # Somewhere of its own, so a suite never writes into the repository's
        # telemetry directory.
        telemetry = TemporaryDirectory(prefix="argus-telemetry-", ignore_cleanup_errors=True)
        env["TELEMETRY_DIRECTORY"] = telemetry.name
        env["UNLEASH_BASE_URL"] = provider_url
        env["UNLEASH_ADMIN_TOKEN"] = DONT_CARE_ADMIN_TOKEN
        env["UNLEASH_FRONTEND_TOKEN"] = DONT_CARE_FRONTEND_TOKEN
        env["UNLEASH_ACTOR"] = THE_ARGUS_ACTOR
        env["UNLEASH_PROJECT"] = held.project
        env["UNLEASH_ENVIRONMENT"] = THE_ENVIRONMENT
        env["WRITE_MCP_HOST"] = LOOPBACK
        env["WRITE_MCP_PORT"] = str(write_mcp_port)
        # The suite is a package tree rather than an installed distribution, so a
        # subprocess told to run one of its modules is told where the tree is.
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
        write_mcp_process = subprocess.Popen(
            [sys.executable, "-m", "write_mcp_client_test.a_write_server_holding_one_run"],
            env=env
        )

        # Put back whole on the way out, so a variable that was set before keeps
        # its value rather than being deleted with the ones set here.
        the_environment_before = dict(os.environ)
        os.environ["WRITE_MCP_HOST"] = env["WRITE_MCP_HOST"]
        os.environ["WRITE_MCP_PORT"] = env["WRITE_MCP_PORT"]
        get_settings.cache_clear()

        try:
            _wait_for_write_mcp(write_mcp_process,
                                f"http://{LOOPBACK}:{write_mcp_port}{MCP_PATH}")
            yield held
        finally:
            write_mcp_process.terminate()
            write_mcp_process.wait(timeout=10)
            telemetry.cleanup()
            os.environ.clear()
            os.environ.update(the_environment_before)
            get_settings.cache_clear()


@contextmanager
def _served(held: HeldByUnleash) -> Generator[str]:
    """`held` served over HTTP from a thread of this process, and where.

    On a socket bound here and handed to the server whole. It listens from the
    moment it is bound, so a request made before the server is up waits for it
    rather than being refused. Without uvicorn's own `Date`, which it reads off
    the wall: the provider dates its answers by its own clock.
    """
    listening = socket.create_server((LOOPBACK, ANY_FREE_PORT))
    server = uvicorn.Server(uvicorn.Config(serving(held), log_level="warning",
                                           date_header=False))
    serving_it = Thread(target=server.run, kwargs={"sockets": [listening]}, daemon=True)
    serving_it.start()

    try:
        yield f"http://{LOOPBACK}:{listening.getsockname()[1]}"
    finally:
        server.should_exit = True
        serving_it.join(timeout=LONG_ENOUGH_TO_STOP_SECONDS)
        listening.close()


def _wait_for_write_mcp(process: subprocess.Popen[bytes], url: str) -> None:
    """Waits until the server at `url` answers as the write tier, and says at
    once that it never will where its process has ended.

    As the write tier rather than at all: any other answer on the port says
    only that something is listening there - another copy of this suite's
    server, or one a killed run left behind - while this one may have failed to
    take the port, and will then be seen ending."""
    deadline = time.monotonic() + LONG_PAST_ANY_START_SECONDS
    while time.monotonic() < deadline:
        ended_with = process.poll()
        if ended_with is not None:
            raise RuntimeError(
                f"write_mcp test server ended with [{ended_with}] before it answered"
            )
        try:
            if _who_answers_at(url) == THE_WRITE_TIER:
                return
        except (urllib.error.HTTPError, ValueError):
            # Something that is no MCP server answered - refusing the knock,
            # or with something that is not an answer to it.
            pass
        except OSError:
            # Not answering yet: refused, or taken and not answered within the
            # knock's second - which `urlopen` raises bare, not as a `URLError`.
            pass
        time.sleep(A_MOMENT_BETWEEN_KNOCKS_SECONDS)
    raise TimeoutError(
        f"write_mcp test server did not answer within {LONG_PAST_ANY_START_SECONDS:.0f}s"
    )


def _who_answers_at(url: str) -> str:
    """The name the MCP server at `url` gives when a session is opened with it
    (`initialize`), answered as a server-sent event or as JSON - whichever the
    server chooses."""
    knock = InitializeRequest(params=InitializeRequestParams(
        protocol_version=LATEST_HANDSHAKE_VERSION,
        capabilities=ClientCapabilities(),
        client_info=THE_KNOCKER
    ))
    asked = JSONRPCRequest(jsonrpc=JSONRPC_VERSION, id=A_KNOCK_ID,
                           **knock.model_dump(by_alias=True, mode="json", exclude_none=True))
    request = urllib.request.Request(
        url,
        data=asked.model_dump_json(by_alias=True, exclude_none=True).encode(),
        headers={"Content-Type": CONTENT_TYPE_JSON,
                 "Accept": f"{CONTENT_TYPE_JSON}, {CONTENT_TYPE_SSE}"},
        method="POST"
    )

    with urllib.request.urlopen(request, timeout=A_KNOCK_SECONDS) as answered:
        said = answered.read().decode()
        as_an_event = answered.headers.get_content_type() == CONTENT_TYPE_SSE

    if as_an_event:
        said = next((line.removeprefix(SSE_DATA_FIELD) for line in said.splitlines()
                     if line.startswith(SSE_DATA_FIELD)), "")

    response = JSONRPCResponse.model_validate_json(said)

    return InitializeResult.model_validate(response.result).server_info.name
