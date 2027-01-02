"""How Argus answers as an MCP server: inside its caller's trace, in the order the
server keeps where it keeps one, and a refusal with what it speaks for and carries.

The server's half of the convention `client` keeps the other half of: the client
sends its span's context in the request's `_meta`, and `TracedMCPServer` is the
server that reads it back and answers inside the caller's trace.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Generator, Mapping
from contextlib import AbstractAsyncContextManager, contextmanager, nullcontext
from typing import Any, Final, override

import uvicorn
from core import said_with_its_type
from core.telemetry import (
    GEN_AI_EXECUTE_TOOL_OPERATION,
    GEN_AI_OPERATION_NAME,
    GEN_AI_TOOL_NAME,
    MCP_METHOD_NAME,
    MCP_TOOLS_CALL_METHOD,
)
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import UnexpectedToolError
from mcp.types import CallToolResult, InputRequiredResult, TextContent
from opentelemetry import context, propagate, trace
from opentelemetry.trace import Span, SpanKind, Tracer

from mcp_transport.errors import (
    REFUSAL_KEY,
    REFUSED_FOR_KEY,
    TOOL_ERROR_PREFIX,
    ArgumentUndeclared,
    CallRefused,
    said_on,
)

logger = logging.getLogger(__name__)

# The instrumentation scope a served call's span is reported under.
_SCOPE: Final = __name__

# Where a server says what it was told: one resource, which a process reads as it
# starts. A resource and not a tool, since a tool is listed for a model to choose.
WHAT_IT_WAS_TOLD: Final = "argus://what-it-was-told"

# How long a server keeps a session once no request is in flight over it. The
# client's open stream counts as one, and a worker reopens its stream when it
# drops, so a live worker's session is let go only once its stream has given
# up. The countdown starts when a session's last connection closes, as a killed
# worker's does, and this is how long a dead worker's sessions outlive it -
# without it, a server would keep them until it restarted. Hours rather than
# the SDK's half hour for a live session whose stream gave up after its
# reconnection attempts, which still keeps its session through a quiet walk.
# Letting one go costs a live worker nothing: a call over a session the server
# no longer holds is turned away before it runs, and asked again over a new one.
SESSION_IDLE_SECONDS: Final = 6 * 60 * 60.0


def _a_refusing_answer(refusal: CallRefused) -> CallToolResult:
    """The error result a refused call is answered with: the refusal's words for
    whoever reads the content, and beside them what it speaks for, for the client, and
    what it carries, for the tier's own."""
    said: dict[str, Any] = {REFUSED_FOR_KEY: refusal.speaks_for.value}

    if refusal.carried is not None:
        said[REFUSAL_KEY] = dict(refusal.carried)

    return CallToolResult(content=[TextContent(type="text", text=str(refusal))],
                          structured_content=said,
                          is_error=True)


@contextmanager
def serving_a_tool_call(name: str,
                        meta: Mapping[str, Any] | None,
                        tracer: Tracer | None = None) -> Generator[Span]:
    """The server's half: a span for one tool call, inside the caller's trace.

    `meta` is the request's `_meta`, where the client put its span's context.
    A request that brought none - a client that does not send it - is served
    all the same, under a trace of its own; telemetry decides nothing about
    whether a tool answers. A tool that raises is said on the span and raised
    on, so the server still turns it into an error result. Said as what the
    tool raised: the SDK wraps a tool's crash in `UnexpectedToolError`, and
    which of a tool's refusals this was is what a reader of a trace filters on.
    """
    callers = propagate.extract(dict(meta) if meta is not None else {})
    serving = tracer if tracer is not None else trace.get_tracer(_SCOPE)
    # Attached, not only handed to the span as its parent: the caller's context
    # carries its baggage too - whose incident, which run - and only an
    # attached context is one the tool and its log lines can read it from.
    continued = context.attach(callers)

    try:
        with serving.start_as_current_span(
            f"{MCP_TOOLS_CALL_METHOD} {name}",
            kind=SpanKind.SERVER,
            attributes={
                MCP_METHOD_NAME: MCP_TOOLS_CALL_METHOD,
                GEN_AI_TOOL_NAME: name,
                GEN_AI_OPERATION_NAME: GEN_AI_EXECUTE_TOOL_OPERATION
            },
            set_status_on_exception=False
        ) as span:
            try:
                yield span
            except Exception as error:
                logger.warning("tool call failed", exc_info=True, extra={"tool": name})
                said_on(span, _what_the_tool_raised(error))
                raise
    finally:
        context.detach(continued)


def _what_the_tool_raised(error: Exception) -> Exception:
    """`error`, unwrapped where the SDK wrapped a tool's crash around it."""
    if isinstance(error, UnexpectedToolError) and isinstance(error.__cause__, Exception):
        return error.__cause__

    return error


class TracedMCPServer(MCPServer):
    """An MCP server that answers every tool call inside its caller's trace.

    One override, of the SDK server's own public `call_tool` - the method its
    low-level server dispatches every tool call to - so a server built from
    this is traced whole, and a tool added to it tomorrow is traced without
    anybody remembering to. The tool itself, and every log line it writes, run
    inside the server span, which is what gives a line in a server's
    `logs.jsonl` the trace id of the walk that asked. The SDK's own server span
    stands beside it, as the SDK traces every request it serves.

    Calls are answered side by side: the SDK runs a plain-function tool on a
    worker thread, so whatever two of a server's tools share has to stand being
    used from two threads at once. A server whose calls have an order to keep
    says which waits for which (`turn_for`).

    Served where `host` and `port` say (`serve`), and `host` is what the app is
    built for: the SDK guards a server built for a loopback host against DNS
    rebinding, as it did when the host was its own setting.

    `anticipated` is the failures its tools raise on purpose, each said in
    words written for whoever reads them: a crash of one of those is answered
    with its words alone, and any other crash with its type beside them, since
    a failure nobody foresaw - a `KeyError` naming nothing but a key - says
    little or nothing without it. `()` for a server whose tools raise none.

    `contract` is the number of the contract its tools are written to, which it says
    as a session to it opens, as the version MCP has a server give: a client of
    another is given no session (`session`). And whatever the number, an argument
    a tool does not declare is refused (`answer`), where the SDK would drop it and
    make the call without it.

    `told` is what this server's process was told of the facts it shares with
    others, each by the name it is configured under. Whoever asks is answered with
    it whole (`McpClient.what_it_was_told`), and nothing here reads it.
    """

    def __init__(self,
                 name: str,
                 *,
                 host: str,
                 port: int,
                 anticipated: tuple[type[Exception], ...],
                 contract: int,
                 told: Mapping[str, str],
                 **settings: Any) -> None:
        super().__init__(name, version=str(contract), **settings)
        self._host = host
        self._port = port
        self._anticipated = anticipated
        self.resource(WHAT_IT_WAS_TOLD, name="what_it_was_told", mime_type="application/json")(
            lambda: json.dumps(dict(told))
        )

    @override
    async def call_tool(self,
                        name: str,
                        arguments: dict[str, Any],
                        context: Context | None = None) -> CallToolResult | InputRequiredResult:
        """Calls the tool, once its turn has come (`turn_for`), inside a span
        continuing whatever trace the request carried.

        A refusal (`refusal_in`) - this server's own, raised bare, or a tool's,
        which the SDK wraps as the cause of an `UnexpectedToolError` - is answered
        with the error result that carries it (`_a_refusing_answer`): its words for
        whoever reads them, and what it speaks for and carries for the caller to
        act on. A bare failure that is no refusal is raised as it came.

        Any other crash is answered as the SDK answered it until mcp 2.1: its
        own words, behind `TOOL_ERROR_PREFIX` - the SDK now withholds them, and
        they are what a person reads of why a change failed. A crash this
        server did not declare `anticipated` is said with its type beside its
        words (`core.said_with_its_type`). Both are answered
        here, outside the span, so the span and the log line have seen the
        call fail first. A tool's deliberate `ToolError` the SDK answers in
        words already.
        """
        meta = _the_meta_of(context)

        async with self.turn_for(meta):
            try:
                with serving_a_tool_call(name, meta):
                    return await self.answer(name, arguments, meta, context)
            except Exception as failed:
                cause = _what_the_tool_raised(failed)
                refusal = self.refusal_in(cause)

                if refusal is not None:
                    return _a_refusing_answer(refusal)

                if not isinstance(failed, UnexpectedToolError):
                    raise

                said = (str(cause) if isinstance(cause, self._anticipated)
                        else said_with_its_type(cause))

                return CallToolResult(
                    content=[TextContent(
                        type="text",
                        text=f"{TOOL_ERROR_PREFIX.format(name=name)}{said}"
                    )],
                    is_error=True
                )

    def turn_for(self, meta: Mapping[str, Any] | None) -> AbstractAsyncContextManager[None]:
        """What a call waits for before any of it begins - its span, its fence and
        its tool - and holds until it ends. Nothing, here: `meta` is the request's
        `_meta`, for a server that tells by it which calls wait for each other.
        """
        return nullcontext()

    def refusal_in(self, raised: Exception) -> CallRefused | None:
        """What a failed call is as a refusal, or `None` where it is no refusal.

        `raised` itself where it is a `CallRefused`, here. For a server whose tools
        refuse in their own domain's words to say what each of those is on the wire:
        what it speaks for, and what its client is to read. Asked outside the call's
        span, which says what the tool raised.
        """
        return raised if isinstance(raised, CallRefused) else None

    async def answer(self,
                     name: str,
                     arguments: dict[str, Any],
                     meta: Mapping[str, Any] | None,
                     context: Context | None) -> CallToolResult | InputRequiredResult:
        """What a call is answered with, inside its span: the tool's own answer.

        A call naming an argument its tool does not declare is refused before the
        tool runs (`ArgumentUndeclared`). Dropped instead, a change asked for on a
        condition would be made without it.

        The one place a server built from this decides more about a call than
        the SDK does, so that whatever it refuses is refused inside the caller's
        trace - and said there, as any tool that raised is. `meta` is the
        request's `_meta`, already read; `context` is the request's, handed on
        to the tool.
        """
        declared = next((tool.input_schema.get("properties", {})
                         for tool in await self.list_tools() if tool.name == name), arguments)
        undeclared = sorted(set(arguments) - set(declared))

        if undeclared:
            raise ArgumentUndeclared(
                f"[{name}] takes no {undeclared}, so it was not asked: whoever called it is "
                f"of another release than this server"
            )

        return await super().call_tool(name, arguments, context)

    def serve(self, run: Callable[..., None] = uvicorn.run) -> None:
        """Serves this server over streamable HTTP until the process is stopped.

        What `run(transport="streamable-http")` does, without uvicorn's own
        logging config. That config gives uvicorn's loggers handlers of their
        own and stops them propagating, so nothing uvicorn said reached the
        root - and the root is where telemetry listens. The SDK builds its
        `uvicorn.Config` inside `run`, where nobody can reach it, so the app it
        would have served is served here instead; the app carries the session
        manager's lifespan, which is everything `run` added to it.

        A session is let go once no request has been in flight over it for
        `SESSION_IDLE_SECONDS`, the client's open stream counting as one - so a
        live worker's sessions are kept while its stream is open, and a killed
        worker's outlive it by that long rather than until the server restarts.

        `run` defaults to uvicorn's own; a parameter so that what is served,
        and how, can be asserted without serving it.
        """
        run(self.streamable_http_app(host=self._host, session_idle_timeout=SESSION_IDLE_SECONDS),
            host=self._host,
            port=self._port,
            log_config=None)


def _the_meta_of(context: Context | None) -> Mapping[str, Any] | None:
    """The request's `_meta`, read as a plain map - or `None` where the request
    carried none, or no request context reached the call."""
    if context is None:
        return None

    meta = context.request_context.meta

    return dict(meta) if meta is not None else None
