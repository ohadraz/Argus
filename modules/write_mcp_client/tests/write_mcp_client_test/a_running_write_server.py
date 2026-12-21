"""The real write server, running for a whole suite in front of an Unleash and an
Argo CD that are not.

`a_running_write_mcp` serves `unleash_double` and `argocd_double` on ports of
their own and starts a real `write_mcp_server` process pointed at them, so a test
can prove `write_mcp_client` reaches a real server without Docker or a real
provider. `a_world_of_its_own` then gives each test doubles nothing before it
touched: the server keeps nothing between calls, so new doubles behind it are
the whole of putting it back to its start.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Final

from argocd_double import HeldByArgoCd
from argocd_double import serving as serving_a_platform
from argus_testkit import InTurn, a_free_port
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
from unleash_double import HeldByUnleash
from unleash_double import serving as serving_a_provider

from write_mcp_client_test.a_running_deployment_platform import (
    a_platform_as_it_starts,
    the_platform_settings,
)
from write_mcp_client_test.served_on_a_port import LOOPBACK, served

# How long a started server has to answer before it is taken to hang. A guard
# against a hang and nothing tighter: a server that fails to start is seen
# exiting and said at once, and with every suite running at once a start that
# takes three seconds idle has been measured at over fifteen.
LONG_PAST_ANY_START_SECONDS = 180.0
A_MOMENT_BETWEEN_KNOCKS_SECONDS = 0.2
# How long one knock on a starting server waits for its answer.
A_KNOCK_SECONDS = 1.0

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


def a_provider_as_it_starts() -> HeldByUnleash:
    """A flag provider holding no flag, for a test to stage flags and what
    somebody did to them before calling through the client, and to read back
    afterwards whether the world actually changed.

    Evaluation without its lag: the server is a process of its own, so its wait
    between looks would be real time.
    """
    return HeldByUnleash(environment=THE_ENVIRONMENT, signed_in_as=THE_ARGUS_ACTOR,
                         now=THE_PROVIDER_S_TIME, evaluation_lags=False)


@dataclass(frozen=True)
class RunningWriteServer:
    """A write server running in front of a flag provider and a deployment
    platform, each served in turn: `provider` and `platform` stand for whichever
    double the test in hand was given. `settings` are the ones a test's own
    process reads to reach the server, as the server was launched with them."""

    provider: InTurn
    platform: InTurn
    settings: Mapping[str, str]


@contextmanager
def a_running_write_mcp() -> Generator[RunningWriteServer]:
    """Runs a flag provider and a deployment platform, and a real
    `write_mcp_server` process in front of both. The server holds one run,
    `THE_RUN_HELD`, in place of a database's (`a_write_server_holding_one_run`).

    Both doubles are served for as long as the server runs, because it is told
    where they are once, as it starts; which double each address answers as is
    `a_world_of_its_own`'s to say, test by test.

    A context manager rather than a `conftest.py` fixture: mypy identifies a
    module by its filename, so a second `conftest` anywhere under `modules/`
    collides with the first and aborts the whole type-check run. This file's
    name is its own, and the test wraps it in a one-line fixture.

    The server is handed a port the operating system just said was free, and
    counts as up only once it answers as the write tier on it.
    """
    provider = InTurn(serving_a_provider(a_provider_as_it_starts()))
    platform = InTurn(serving_a_platform(a_platform_as_it_starts()))

    with served(provider) as provider_url, served(platform) as platform_url:
        write_mcp_port = a_free_port()
        settings = {"WRITE_MCP_HOST": LOOPBACK, "WRITE_MCP_PORT": str(write_mcp_port)}
        env = os.environ.copy() | settings | the_platform_settings(platform_url)
        # Somewhere of its own, so a suite never writes into the repository's
        # telemetry directory.
        telemetry = TemporaryDirectory(prefix="argus-telemetry-", ignore_cleanup_errors=True)
        env["TELEMETRY_DIRECTORY"] = telemetry.name
        env["UNLEASH_BASE_URL"] = provider_url
        env["UNLEASH_ADMIN_TOKEN"] = DONT_CARE_ADMIN_TOKEN
        env["UNLEASH_FRONTEND_TOKEN"] = DONT_CARE_FRONTEND_TOKEN
        env["UNLEASH_ACTOR"] = THE_ARGUS_ACTOR
        env["UNLEASH_PROJECT"] = a_provider_as_it_starts().project
        env["UNLEASH_ENVIRONMENT"] = THE_ENVIRONMENT
        # The suite is a package tree rather than an installed distribution, so a
        # subprocess told to run one of its modules is told where the tree is.
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
        write_mcp_process = subprocess.Popen(
            [sys.executable, "-m", "write_mcp_client_test.a_write_server_holding_one_run"],
            env=env
        )

        try:
            _wait_for_write_mcp(write_mcp_process,
                                f"http://{LOOPBACK}:{write_mcp_port}{MCP_PATH}")
            yield RunningWriteServer(provider=provider, platform=platform, settings=settings)
        finally:
            write_mcp_process.terminate()
            write_mcp_process.wait(timeout=10)
            telemetry.cleanup()


@contextmanager
def a_world_of_its_own(
    server: RunningWriteServer
) -> Generator[tuple[HeldByUnleash, HeldByArgoCd]]:
    """A flag provider and a deployment platform as they start, behind `server`
    for the length of one test, and the settings that reach the server in this
    process; and new ones behind it again after, so nothing the test did to them
    is still answering once it ends.

    Yields what each holds, so a test can stage what somebody did before calling
    through the client and read back afterwards what it was asked to do.
    """
    provider, platform = a_provider_as_it_starts(), a_platform_as_it_starts()
    server.provider.stand_for(serving_a_provider(provider))
    server.platform.stand_for(serving_a_platform(platform))
    # Put back whole on the way out, so a variable that was set before keeps
    # its value rather than being deleted with the ones set here.
    the_environment_before = dict(os.environ)
    os.environ.update(server.settings)
    get_settings.cache_clear()

    try:
        yield provider, platform
    finally:
        server.provider.stand_for(serving_a_provider(a_provider_as_it_starts()))
        server.platform.stand_for(serving_a_platform(a_platform_as_it_starts()))
        os.environ.clear()
        os.environ.update(the_environment_before)
        get_settings.cache_clear()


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
