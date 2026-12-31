"""A tool server as its process starts it: `python -m <root>`, in an environment of the
case's own, for the cases about what only the root can put behind a port.

Started once for a module and asked by several cases, since a start is seconds and none
of them is about one.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Final

from argus_testkit import Assertion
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

# How long a server's warning has to be on disk: its records are written once a second.
LONG_PAST_ANY_FLUSH_SECONDS: Final = 10.0

# What a server says of the services it is told are deployed and has no repository for.
_THE_UNDECLARED_WARNING: Final = "services deployed with no repository declared"

# How long a started server has to answer before it is taken to hang. A guard
# against a hang and nothing tighter: a server that fails to start is seen
# exiting and said at once, and with every suite running at once a start that
# takes three seconds idle has been measured at over fifteen.
_LONG_PAST_ANY_START_SECONDS: Final = 180.0
_A_MOMENT_BETWEEN_KNOCKS_SECONDS: Final = 0.2
# How long one knock on a starting server waits for its answer.
_A_KNOCK_SECONDS: Final = 1.0
_LONG_ENOUGH_TO_END_SECONDS: Final = 10.0

# Where a tier serves MCP, and the parts of the protocol a knock speaks: JSON-RPC's
# version, the one request's id, who is knocking, and the field of a server-sent event
# that carries the answer. The knock opens a session as the tier's client does, at the
# newest version the SDK opens one with by handshake (`LATEST_HANDSHAKE_VERSION`, from
# the SDK's own types package): its newest version of all is spoken without one.
_MCP_PATH: Final = "/mcp"
_JSONRPC_VERSION: Final = "2.0"
_A_KNOCK_ID: Final = 1
_THE_KNOCKER: Final = Implementation(name="apps-suite", version="0")
_SSE_DATA_FIELD: Final = "data:"

# Where this suite's packages are imported from: a package tree rather than an installed
# distribution, so a process told to run one of its modules is told where the tree is.
_THE_SUITE_S_TREE: Final = Path(__file__).resolve().parents[2]


@contextmanager
def a_tier_s_process(root: str,
                     *,
                     called: str,
                     served_at: str,
                     told: Mapping[str, str]) -> Generator[Path]:
    """`python -m root`, told `told` beside what this process's own environment says,
    once it answers at `served_at` as `called` - the name the tier says it is - and until
    the block ends. Yields the directory its telemetry is written under.

    That directory is its own, so that no suite writes into the repository's - and where
    it starts, so that it never reads a developer's `.env`.
    """
    with TemporaryDirectory(prefix="argus-telemetry-", ignore_cleanup_errors=True) as telemetry:
        process = subprocess.Popen(
            [sys.executable, "-m", root],
            env={**os.environ, **told, "TELEMETRY_DIRECTORY": telemetry,
                 "PYTHONPATH": str(_THE_SUITE_S_TREE)},
            cwd=telemetry
        )

        try:
            _once_it_answers(process, f"{served_at}{_MCP_PATH}", called)
            yield Path(telemetry)
        finally:
            process.terminate()
            process.wait(timeout=_LONG_ENOUGH_TO_END_SECONDS)


def one_warning_named_as_undeclared(expected: list[str]) -> Assertion[Path]:
    """That the server whose telemetry is under this directory warned once of services
    deployed with no repository, and named these."""
    def assertion(telemetry: Path) -> bool:
        warned_of = [
            _the_strings_of(record, "services")
            for record in _the_records_under(telemetry)
            if record["body"]["stringValue"] == _THE_UNDECLARED_WARNING
            and record["severityText"].startswith("WARN")
        ]

        if warned_of != [expected]:
            raise AssertionError(
                f"Expected one warning saying [{_THE_UNDECLARED_WARNING}] and naming "
                f"{expected}, and the server's warnings of it named {warned_of}."
            )

        return True

    return assertion


def _the_records_under(telemetry: Path) -> list[dict[str, Any]]:
    """Every log record written so far, a line still being written left for later."""
    return [
        record
        for logs in telemetry.rglob("logs.jsonl")
        for line in logs.read_text(encoding="utf-8").split("\n")[:-1]
        for resource in json.loads(line)["resourceLogs"]
        for scope in resource["scopeLogs"]
        for record in scope["logRecords"]
    ]


def _the_strings_of(record: dict[str, Any], name: str) -> list[str]:
    """The list of strings a record was logged with under `name`, as OTLP writes one."""
    values = {attribute["key"]: attribute["value"] for attribute in record["attributes"]}

    return [value["stringValue"] for value in values[name]["arrayValue"]["values"]]


def _once_it_answers(process: subprocess.Popen[bytes], url: str, called: str) -> None:
    """Waits until the server at `url` answers as `called`, and says at once that it
    never will where its process has ended.

    As that tier rather than at all: any other answer on the port says only that
    something is listening there - another copy of this suite's server, or one a killed
    run left behind - while this one may have failed to take the port, and will then be
    seen ending."""
    deadline = time.monotonic() + _LONG_PAST_ANY_START_SECONDS

    while time.monotonic() < deadline:
        ended_with = process.poll()

        if ended_with is not None:
            raise RuntimeError(f"[{called}] ended with [{ended_with}] before it answered")

        try:
            if _who_answers_at(url) == called:
                return
        except (urllib.error.HTTPError, ValueError):
            # Something that is no MCP server answered - refusing the knock,
            # or with something that is not an answer to it.
            pass
        except OSError:
            # Not answering yet: refused, or taken and not answered within the
            # knock's second - which `urlopen` raises bare, not as a `URLError`.
            pass

        time.sleep(_A_MOMENT_BETWEEN_KNOCKS_SECONDS)

    raise TimeoutError(f"[{called}] did not answer within {_LONG_PAST_ANY_START_SECONDS:.0f}s")


def _who_answers_at(url: str) -> str:
    """The name the MCP server at `url` gives when a session is opened with it
    (`initialize`), answered as a server-sent event or as JSON - whichever the
    server chooses."""
    knock = InitializeRequest(params=InitializeRequestParams(
        protocol_version=LATEST_HANDSHAKE_VERSION,
        capabilities=ClientCapabilities(),
        client_info=_THE_KNOCKER
    ))
    asked = JSONRPCRequest(jsonrpc=_JSONRPC_VERSION, id=_A_KNOCK_ID,
                           **knock.model_dump(by_alias=True, mode="json", exclude_none=True))
    request = urllib.request.Request(
        url,
        data=asked.model_dump_json(by_alias=True, exclude_none=True).encode(),
        headers={"Content-Type": CONTENT_TYPE_JSON,
                 "Accept": f"{CONTENT_TYPE_JSON}, {CONTENT_TYPE_SSE}"},
        method="POST"
    )

    with urllib.request.urlopen(request, timeout=_A_KNOCK_SECONDS) as answered:
        said = answered.read().decode()
        as_an_event = answered.headers.get_content_type() == CONTENT_TYPE_SSE

    if as_an_event:
        said = next((line.removeprefix(_SSE_DATA_FIELD) for line in said.splitlines()
                     if line.startswith(_SSE_DATA_FIELD)), "")

    response = JSONRPCResponse.model_validate_json(said)

    return InitializeResult.model_validate(response.result).server_info.name
