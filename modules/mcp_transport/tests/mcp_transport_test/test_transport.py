"""What the transport promises where no session is held: what crosses the wire,
how a server serves a call, and how a list arrives in pages.

What a held session promises, against a real MCP server this suite can take away
and put back, is `component/test_transport.py`'s.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from typing import Any, Final
from unittest.mock import create_autospec

import httpx2
import pytest
import uvicorn
from argus_testkit.assertions import Assertion, the_answer_was
from argus_testkit.logs import one_record_was_logged
from argus_testkit.scenario import Scenario, attempting
from core.telemetry import ARGUS_INCIDENT_ID
from mcp.client import Client
from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, InputRequiredResult, ListToolsResult, Tool
from mcp_transport import (
    SESSION_IDLE_SECONDS,
    TracedMCPServer,
    an_http_client_waiting,
    every_tool_listed,
    serving_a_tool_call,
)
from mitigation_contract import (
    AcceleratorPinUndo,
    ChangeRefusal,
    DeploymentRef,
    DeploymentRollbackUndo,
    UndoDescriptor,
    a_refusal_saying_what_it_left,
    an_unreachable_platform,
)
from opentelemetry import baggage
from opentelemetry.trace import SpanKind
from starlette.applications import Starlette

from mcp_transport_test.framework.observing import Observed, observing, the_context_of

DONT_CARE_TOOL = "say_something"


# Where a server built here and never served would be served.
DONT_CARE_HOST = "127.0.0.1"
DONT_CARE_PORT = 8123


# Where a server is served, where what it is served on is what is asserted.
SOME_HOST = "127.0.0.1"
SOME_PORT = 8124


# A tool that, once begun, stays open until a second call has arrived - and how
# long it waits for one before it ends without it: a guard against a hang, never
# waited out by a case that passes, since the second call arrives in
# milliseconds.
A_TOOL_HELD_OPEN = "held_open"
LONG_PAST_ANY_ARRIVAL_SECONDS = 30.0


# How the SDK's client is told to open a session by the `initialize` handshake,
# as `McpClient` opens one - its default speaks to a server in the same process
# without one.
LEGACY_HANDSHAKE: Final = "legacy"


# The platform the double's refusal names. A value the test owns rather than the
# production spelling imported, because what is asserted is that whatever the
# tier names travels intact - not that both sides agree with one constant.
PLATFORM = "some-deployment-platform"


# What the double leaves behind when it loses the platform mid-action, and the
# words it says about it. A real descriptor rather than an invented shape,
# because what is asserted is that this exact value survives the crossing - and a
# shape production never produces would prove nothing about the one it does.
WHAT_THE_TIER_SAID = "stopped answering after reconciliation was suspended"
WHAT_WAS_LEFT_BEHIND = DeploymentRollbackUndo(
    application="some-application",
    was_on=DeploymentRef(id="41", revision="0f1e2d3"),
    rolled_back_to=DeploymentRef(id="40", revision="9e8d7c6"),
    was_reconciling_itself=True
)


@pytest.mark.unit
def test_a_list_of_tools_in_pages_is_read_to_its_last_page() -> None:
    # MCP pages `tools/list`: an answer naming a next cursor has more to come,
    # and a client stopping at the first page offers the model a part of what
    # the server serves.
    some_pages = {
        None: ListToolsResult(tools=[_a_listed_tool("first"), _a_listed_tool("second")],
                              next_cursor="after-second"),
        "after-second": ListToolsResult(tools=[_a_listed_tool("third")])
    }

    async def page(cursor: str | None) -> ListToolsResult:
        return some_pages[cursor]

    Scenario() \
        .when(
            lambda: [tool.name for tool in asyncio.run(every_tool_listed(page))]
        ) \
        .then(
            the_answer_was(["first", "second", "third"])
        )


@pytest.mark.unit
def test_a_held_session_s_http_client_waits_to_read_as_long_as_an_answer_may() -> None:
    # A tool written as a plain function says nothing on its stream until it
    # returns. Read with httpx's own five seconds, or the SDK's five minutes,
    # an answer the tier is still working on is dropped - and the SDK, which
    # swallows a stream that ends, leaves the call waiting for it for ever.
    some_bound = 690.0

    Scenario() \
        .when(
            lambda: an_http_client_waiting(some_bound)
        ) \
        .then(
            _it_waits_to_read_for(some_bound)
        )


@pytest.mark.unit
def test_a_descriptor_recording_that_there_was_nothing_before_survives_the_crossing(
) -> None:
    # "There was no pin" is a fact a descriptor records, in a field with no
    # default. Encoded as though it were absent, the descriptor stops parsing on
    # the far side, and a suspension it records arrives as nothing left behind -
    # an application sitting un-reconciled that no withdrawal will put back.
    left_behind = AcceleratorPinUndo(
        application="some-application",
        was_pinned_to=None,
        pinned_to="some-card",
        was_reconciling_itself=True
    )

    Scenario() \
        .given(left_behind) \
        .when(lambda: _across_the_wire(
            an_unreachable_platform(PLATFORM, WHAT_THE_TIER_SAID, left_behind)
        ).left_behind) \
        .then(_it_came_back_as(left_behind))


@pytest.mark.unit
def test_a_refusal_crosses_the_wire_whole() -> None:
    # Read back on the far side as the value it was on this one: its kind, its
    # words and what it left behind - the caller acts on all three.
    refusal = a_refusal_saying_what_it_left(WHAT_THE_TIER_SAID, WHAT_WAS_LEFT_BEHIND)

    Scenario() \
        .given(refusal) \
        .when(lambda: _across_the_wire(refusal)) \
        .then(the_answer_was(refusal))


@pytest.mark.unit
def test_a_call_arriving_with_a_trace_is_served_inside_it() -> None:
    some_trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    some_parent_span_id = "00f067aa0ba902b7"

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: _served_while_observed(
                observed, {"traceparent": f"00-{some_trace_id}-{some_parent_span_id}-01"}
            )
        ) \
        .then(
            _the_server_span_continued(observed, some_trace_id, some_parent_span_id)
        )


@pytest.mark.unit
def test_a_call_arriving_with_no_trace_is_served_under_one_of_its_own() -> None:
    # A client that sends no context is still answered. Telemetry decides
    # nothing about whether a tool runs.
    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: _served_while_observed(observed, None)
        ) \
        .then(
            _the_server_span_started_a_trace(observed)
        )


@pytest.mark.unit
def test_a_call_arriving_with_baggage_is_served_with_it() -> None:
    # The incident and the run a walk put in its baggage cross with the call,
    # so a line the server logs while answering says whose incident it was.
    some_incident = "4f0c2a1e-5b6d-4c3e-9a8b-7d6e5f4c3b2a"

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: _the_baggage_while_served(observed, {
                "traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
                "baggage": f"{ARGUS_INCIDENT_ID}={some_incident}"
            })
        ) \
        .then(
            _the_server_saw(ARGUS_INCIDENT_ID, some_incident)
        )


@pytest.mark.unit
def test_a_server_answers_one_call_at_a_time() -> None:
    # As every Argus server always has: no tool here was written to share its
    # state with another running beside it, and the SDK runs each one on a
    # worker thread of its own. A second call, sent while the first is still
    # being answered, begins once the first has ended. The tool held open runs
    # on the server's loop, so with no turn to wait for, the second call's
    # begins before the first's is woken - every time, not by a race.
    answered: list[str] = []

    Scenario() \
        .given(
            server := _a_server_held_open_until_a_second_call(answered)
        ) \
        .when(
            lambda: _two_calls_at_once(server, A_TOOL_HELD_OPEN)
        ) \
        .then(
            _happened_in_order(answered, ["began", "ended"] * 2)
        )


@pytest.mark.unit
def test_a_server_is_served_with_its_logging_left_to_the_root() -> None:
    # uvicorn's own logging config gives its loggers handlers of their own and
    # stops them propagating, so nothing it said reached the root - nor, since
    # the root is where telemetry listens, a server's `logs.jsonl`. Served
    # without it, its records go wherever every other record goes.
    Scenario() \
        .given(
            a_server := TracedMCPServer("some-server", host=SOME_HOST, port=SOME_PORT,
                                        anticipated=()),
            run := create_autospec(uvicorn.run)
        ) \
        .when(
            lambda: a_server.serve(run=run)
        ) \
        .then(
            _it_was_served_with_its_logging_left_to_the_root(run, SOME_HOST, SOME_PORT)
        )


@pytest.mark.unit
def test_a_session_with_nothing_in_flight_is_let_go_after_the_idle_bound() -> None:
    # A killed worker never closes its sessions, so a server that kept every
    # session for ever would hold a dead worker's until it restarted. A live
    # worker loses nothing by it: a call over a session the server let go is
    # asked again over a new one.
    Scenario() \
        .given(
            a_server := TracedMCPServer("some-server", host=DONT_CARE_HOST, port=DONT_CARE_PORT,
                                        anticipated=()),
            run := create_autospec(uvicorn.run)
        ) \
        .when(
            lambda: a_server.serve(run=run)
        ) \
        .then(
            _sessions_are_let_go_after(a_server, SESSION_IDLE_SECONDS)
        )


@pytest.mark.unit
def test_a_tool_that_raised_is_logged_as_a_warning_by_the_server(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The one place every failed tool call on both servers passes through, so
    # a server's log says what it refused without each tool saying it.
    some_tool = "roll_back_deployment"

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            attempting(lambda: _served_raising(observed, some_tool, RuntimeError("refused")))
        ) \
        .then(
            one_record_was_logged(caplog, "mcp_transport.transport", logging.WARNING,
                                  "tool call failed",
                                  values={"tool": some_tool},
                                  failure=RuntimeError)
        )


class _CountingArrivals(TracedMCPServer):
    """A server that counts each call as it arrives - before it waits its turn
    - and says when a second has."""

    def __init__(self) -> None:
        super().__init__("some-server", host=DONT_CARE_HOST, port=DONT_CARE_PORT, anticipated=())
        self.a_second_arrived = asyncio.Event()
        self._arrived = 0

    async def call_tool(self,
                        name: str,
                        arguments: dict[str, Any],
                        context: Context[Any, Any] | None = None
                        ) -> CallToolResult | InputRequiredResult:
        self._arrived += 1

        if self._arrived == 2:
            self.a_second_arrived.set()

        return await super().call_tool(name, arguments, context)


def _a_server_held_open_until_a_second_call(answered: list[str]) -> TracedMCPServer:
    """A server with one tool that, once begun, stays open until a second call
    has arrived - and says when it began and ended into `answered`.

    Awaited on the server's loop rather than run on a worker thread: the
    second call's arrival wakes the first only once the second has gone as far
    as it can without waiting, which with no turn is into its own tool."""
    server = _CountingArrivals()

    @server.tool(name=A_TOOL_HELD_OPEN)
    async def held_open() -> list[str]:
        answered.append("began")

        with suppress(TimeoutError):
            await asyncio.wait_for(server.a_second_arrived.wait(),
                                   LONG_PAST_ANY_ARRIVAL_SECONDS)

        answered.append("ended")

        return ["answered"]

    return server


def _two_calls_at_once(server: TracedMCPServer, tool: str) -> list[CallToolResult]:
    """`tool` asked twice at once over one session held in memory - the second
    sent while the first is still being answered."""
    async def over_a_session() -> list[CallToolResult]:
        async with Client(server, mode=LEGACY_HANDSHAKE) as session:
            return list(await asyncio.gather(session.call_tool(tool, {}),
                                             session.call_tool(tool, {})))

    return asyncio.run(over_a_session())


def _happened_in_order(happened: list[str], expected: list[str]) -> Assertion[object]:
    def assertion(_answer: object) -> bool:
        if happened != expected:
            raise AssertionError(f"Expected {expected} in that order, got {happened}.")

        return True

    return assertion


def _a_listed_tool(name: str) -> Tool:
    return Tool(name=name, description="dont care what it does",
                input_schema={"type": "object", "properties": {}})


def _served_raising(observed: Observed, tool: str, error: Exception) -> None:
    """The server's half alone: one tool call that raised while it was served."""
    with serving_a_tool_call(tool, None, tracer=observed.tracer):
        raise error


def _it_waits_to_read_for(seconds: float) -> Assertion[httpx2.AsyncClient]:
    def assertion(http_client: httpx2.AsyncClient) -> bool:
        waits = http_client.timeout.read

        if waits != seconds:
            raise AssertionError(
                f"Expected the HTTP client to wait [{seconds}]s to read, it waits [{waits}]s."
            )

        return True

    return assertion


def _across_the_wire(refusal: ChangeRefusal) -> ChangeRefusal:
    """`refusal` as the far side reads it: written as JSON, as a server answers
    with it, and read back from that."""
    return ChangeRefusal.model_validate_json(refusal.model_dump_json())


def _it_came_back_as(
    expected: UndoDescriptor
) -> Assertion[UndoDescriptor | None]:
    def assertion(read_back: UndoDescriptor | None) -> bool:
        if read_back != expected:
            raise AssertionError(
                f"Expected {expected!r} to be read back as itself, and it was read "
                f"back as {read_back!r}."
            )

        return True

    return assertion


def _served_while_observed(observed: Observed, meta: dict[str, str] | None) -> None:
    """The server's half alone: one tool call served under whatever `meta` carried."""
    with serving_a_tool_call(DONT_CARE_TOOL, meta, tracer=observed.tracer):
        pass


def _the_baggage_while_served(observed: Observed, meta: dict[str, str]) -> dict[str, object]:
    """What the baggage held while one tool call was served under `meta`."""
    with serving_a_tool_call(DONT_CARE_TOOL, meta, tracer=observed.tracer):
        return dict(baggage.get_all())


def _the_server_saw(key: str, expected: str) -> Assertion[dict[str, object]]:
    def assertion(held: dict[str, object]) -> bool:
        if held.get(key) != expected:
            raise AssertionError(
                f"Expected the server to hold [{key}] as [{expected}] in its baggage "
                f"while it served the call, and it held {held}."
            )

        return True

    return assertion


def _the_server_span_continued(observed: Observed,
                               trace_id: str,
                               parent_span_id: str) -> Assertion[object]:
    def assertion(_result: object) -> bool:
        span = observed.only_span()
        parent = span.parent
        said = (span.kind,
                format(the_context_of(span).trace_id, "032x"),
                format(parent.span_id, "016x") if parent is not None else None)

        if said != (SpanKind.SERVER, trace_id, parent_span_id):
            raise AssertionError(
                f"Expected a SERVER span in trace [{trace_id}] under [{parent_span_id}], "
                f"and it was (kind, trace, parent) {said}."
            )

        return True

    return assertion


def _the_server_span_started_a_trace(observed: Observed) -> Assertion[object]:
    def assertion(_result: object) -> bool:
        span = observed.only_span()

        if span.parent is not None:
            raise AssertionError(
                f"Expected a call that brought no trace to start one, and its span "
                f"had a parent [{span.parent.span_id:016x}]."
            )

        return True

    return assertion


def _it_was_served_with_its_logging_left_to_the_root(run: Any,
                                                     host: str,
                                                     port: int) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        served = [
            call for call in run.call_args_list
            if len(call.args) == 1 and isinstance(call.args[0], Starlette)
            and call.kwargs == {"host": host, "port": port, "log_config": None}
        ]

        if len(run.call_args_list) != 1 or len(served) != 1:
            raise AssertionError(
                f"Expected the server's app to be served once on {host}:{port}, with "
                f"uvicorn's logging config left off, and it was served "
                f"{run.call_args_list}."
            )

        return True

    return assertion


def _sessions_are_let_go_after(server: TracedMCPServer, seconds: float) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        let_go_after = server.session_manager.session_idle_timeout

        if let_go_after != seconds:
            raise AssertionError(
                f"Expected a session with nothing in flight over it, no call and no open "
                f"stream, to be let go after {seconds} seconds, and the server lets one go "
                f"after [{let_go_after}]."
            )

        return True

    return assertion
