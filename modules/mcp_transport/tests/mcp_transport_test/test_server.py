"""How a server serves a call: inside its caller's trace, beside any other, and
with its failures and its logging where a reader finds them.

What a client is answered with, over a held session, is
`component/test_transport.py`'s.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from contextlib import suppress
from typing import Any, Final, override
from unittest.mock import Mock, create_autospec

import pytest
import uvicorn
from argus_testkit import all_of, the_answer_was
from argus_testkit.assertions import Assertion
from argus_testkit.logs import one_record_was_logged
from argus_testkit.scenario import Scenario, attempting
from core.telemetry import ARGUS_INCIDENT_ID
from mcp.client import Client
from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, InputRequiredResult, TextContent
from mcp_transport import (
    REFUSAL_KEY,
    REFUSED_FOR_KEY,
    SESSION_IDLE_SECONDS,
    ArgumentUndeclared,
    CallRefused,
    RefusedFor,
    TracedMCPServer,
    serving_a_tool_call,
)
from opentelemetry import baggage
from opentelemetry.trace import SpanKind
from starlette.applications import Starlette

from mcp_transport_test.framework.observing import Observed, observing, the_context_of

DONT_CARE_TOOL = "say_something"


# Where a server built here and never served would be served.
DONT_CARE_HOST = "127.0.0.1"
DONT_CARE_PORT = 8123
DONT_CARE_CONTRACT = 1


# Where a server is served, where what it is served on is what is asserted.
SOME_HOST = "127.0.0.1"
SOME_PORT = 8124


# A tool that, once begun, stays open until a second call has arrived - and how
# long it waits for one before it ends without it: a guard against a hang, never
# waited out by a case that passes, since the second call arrives in
# milliseconds.
A_TOOL_HELD_OPEN = "held_open"
LONG_PAST_ANY_ARRIVAL_SECONDS = 30.0


# A tool that changes something, for a server that knows less than its caller.
A_RESTART = "restart"


# What a tool refuses with: its words, and what its tier's client is to read, which
# means nothing to the server that carries it.
SOME_WORDS = "some-application is as it was"
WHAT_IS_CARRIED = {"some-field": "some-value", "some-other-field": {"nested": [1, None]}}


# How the SDK's client is told to open a session by the `initialize` handshake,
# as `McpClient` opens one - its default speaks to a server in the same process
# without one.
LEGACY_HANDSHAKE: Final = "legacy"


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
def test_a_server_answers_calls_side_by_side() -> None:
    # One caller's slow question is nobody else's wait. A second call, sent
    # while the first is still being answered, begins before the first has
    # ended. The tool held open runs on the server's loop, so the second call's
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
            _happened_in_order(answered, ["began", "began", "ended", "ended"])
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
                                        anticipated=(), contract=DONT_CARE_CONTRACT, told={}),
            run := create_autospec(uvicorn.run)
        ) \
        .when(
            lambda: a_server.serve(run=run)
        ) \
        .then(
            _it_was_served_with_its_logging_left_to_the_root(run, SOME_HOST, SOME_PORT)
        )


@pytest.mark.unit
def test_a_server_says_the_contract_it_speaks_as_a_session_opens() -> None:
    some_contract = 7

    Scenario() \
        .given(
            a_server := TracedMCPServer("some-server", host=DONT_CARE_HOST, port=DONT_CARE_PORT,
                                        anticipated=(), contract=some_contract, told={})
        ) \
        .when(
            lambda: _the_version_said_by(a_server)
        ) \
        .then(
            the_answer_was(str(some_contract))
        )


@pytest.mark.unit
def test_a_call_naming_an_argument_its_tool_does_not_declare_is_refused_as_the_server_s_own(
) -> None:
    # A later release asked for a restart "only if it started before", and this
    # server knew no such argument: dropped, the service was restarted all the same.
    restart = Mock()

    Scenario() \
        .given(
            a_server := _a_server_restarting_with(restart)
        ) \
        .when(
            lambda: asyncio.run(a_server.call_tool(
                A_RESTART, {"service": "some-service", "only_if_started_before": "some-moment"}))
        ) \
        .then(all_of(
            _it_was_refused_carrying_nothing(naming="only_if_started_before"),
            _nothing_was_restarted(restart)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("speaks_for", RefusedFor, ids=str)
def test_a_tool_s_refusal_is_answered_with_its_words_and_what_it_speaks_for_and_carries(
    speaks_for: RefusedFor
) -> None:
    refusal = CallRefused(SOME_WORDS, speaks_for=speaks_for, carried=WHAT_IS_CARRIED)

    Scenario() \
        .given(
            a_server := _a_server_restarting_with(Mock(side_effect=refusal))
        ) \
        .when(
            lambda: asyncio.run(a_server.call_tool(A_RESTART, {"service": "some-service"}))
        ) \
        .then(
            the_answer_was(CallToolResult(
                content=[TextContent(type="text", text=SOME_WORDS)],
                structured_content={REFUSED_FOR_KEY: speaks_for.value,
                                    REFUSAL_KEY: WHAT_IS_CARRIED},
                is_error=True
            ))
        )


@pytest.mark.unit
def test_a_server_that_knows_a_failure_as_a_refusal_answers_with_that_refusal() -> None:
    # How a tier refuses in its own domain's words: the server is told what a failure
    # is as a refusal, and never what the failure means.
    Scenario() \
        .given(
            a_server := _a_server_restarting_with(
                Mock(side_effect=PermissionError(SOME_WORDS)), _KnowingARefusal
            )
        ) \
        .when(
            lambda: asyncio.run(a_server.call_tool(A_RESTART, {"service": "some-service"}))
        ) \
        .then(
            the_answer_was(CallToolResult(
                content=[TextContent(type="text", text=SOME_WORDS)],
                structured_content={REFUSED_FOR_KEY: RefusedFor.THE_ESTATE.value,
                                    REFUSAL_KEY: WHAT_IS_CARRIED},
                is_error=True
            ))
        )


@pytest.mark.unit
def test_a_server_may_answer_its_own_refusal_of_an_argument_as_its_tier_says_it() -> None:
    Scenario() \
        .given(
            a_server := _a_server_restarting_with(Mock(), _KnowingARefusal)
        ) \
        .when(
            lambda: asyncio.run(a_server.call_tool(
                A_RESTART, {"service": "some-service", "only_if_started_before": "some-moment"}))
        ) \
        .then(
            _it_carried(WHAT_IS_CARRIED)
        )


@pytest.mark.unit
def test_a_failure_that_is_no_refusal_is_answered_as_a_crash_and_carries_none() -> None:
    Scenario() \
        .given(
            a_server := _a_server_restarting_with(Mock(side_effect=ValueError(SOME_WORDS)),
                                                  _KnowingARefusal)
        ) \
        .when(
            lambda: asyncio.run(a_server.call_tool(A_RESTART, {"service": "some-service"}))
        ) \
        .then(
            _it_carried(None)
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
                                        anticipated=(), contract=DONT_CARE_CONTRACT, told={}),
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
            one_record_was_logged(caplog, "mcp_transport.server", logging.WARNING,
                                  "tool call failed",
                                  values={"tool": some_tool},
                                  failure=RuntimeError)
        )


class _CountingArrivals(TracedMCPServer):
    """A server that counts each call as it arrives - before any of it begins
    - and says when a second has."""

    def __init__(self) -> None:
        super().__init__("some-server", host=DONT_CARE_HOST, port=DONT_CARE_PORT, anticipated=(),
                         contract=DONT_CARE_CONTRACT, told={})
        self.a_second_arrived = asyncio.Event()
        self._arrived = 0

    @override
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
    as it can without waiting, which is into its own tool."""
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


def _the_version_said_by(server: TracedMCPServer) -> str:
    async def over_a_session() -> str:
        async with Client(server, mode=LEGACY_HANDSHAKE) as session:
            opened_by = session.server_info

            return opened_by.version if opened_by is not None else ""

    return asyncio.run(over_a_session())


class _KnowingARefusal(TracedMCPServer):
    """A server that knows a `PermissionError` as a refusal, and says its own refusal
    of an argument as it says any other - as a tier with refusals of its own does."""

    @override
    def refusal_in(self, raised: Exception) -> CallRefused | None:
        if isinstance(raised, PermissionError | ArgumentUndeclared):
            return CallRefused(str(raised), speaks_for=RefusedFor.THE_ESTATE,
                               carried=WHAT_IS_CARRIED)

        return super().refusal_in(raised)


def _a_server_restarting_with(
    restart: Mock, built_as: type[TracedMCPServer] = TracedMCPServer
) -> TracedMCPServer:
    """A server with one tool, which restarts the service it is asked for."""
    server = built_as("some-server", host=DONT_CARE_HOST, port=DONT_CARE_PORT,
                      anticipated=(), contract=DONT_CARE_CONTRACT, told={})

    @server.tool(name=A_RESTART)
    def restarted(service: str) -> list[str]:
        restart(service)

        return [f"[{service}] restarted"]

    return server


def _it_was_refused_carrying_nothing(naming: str) -> Assertion[Any]:
    """A refusal that speaks for that call alone, says `naming` in its words, and
    carries nothing: a server of no domain has nothing more to say of one."""
    expected = {REFUSED_FOR_KEY: RefusedFor.THAT_CALL.value}

    def assertion(answered: Any) -> bool:
        words = "".join(block.text for block in answered.content)

        if (not answered.is_error or answered.structured_content != expected
                or naming not in words):
            raise AssertionError(f"Expected the call refused naming [{naming}] and saying "
                                 f"[{expected}], got {answered!r}.")

        return True

    return assertion


def _it_carried(expected: Mapping[str, object] | None) -> Assertion[Any]:
    """An error, carrying `expected` for its caller to read - `None` for one that is
    no refusal at all."""
    def assertion(answered: Any) -> bool:
        carried = (answered.structured_content or {}).get(REFUSAL_KEY)

        if not answered.is_error or carried != expected:
            raise AssertionError(f"Expected an error carrying [{expected}], got {answered!r}.")

        return True

    return assertion


def _nothing_was_restarted(restart: Mock) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if restart.called:
            raise AssertionError(f"Expected nothing restarted, got {restart.call_args_list}.")

        return True

    return assertion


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


def _served_raising(observed: Observed, tool: str, error: Exception) -> None:
    """The server's half alone: one tool call that raised while it was served."""
    with serving_a_tool_call(tool, None, tracer=observed.tracer):
        raise error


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
