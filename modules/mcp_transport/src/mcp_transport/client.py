"""How Argus asks an MCP server's tools: one client per server, over the one
session it keeps to it (`session`).

A held session costs what a fresh one got for free: a dropped connection used to
cost one call and now poisons every call after it - a server restart or an idle
timeout would otherwise leave a worker holding a session nothing can be asked
over. So a call that fails on the transport rebuilds the session once and asks
again. A tool that was reached and reported an error is not that, and is not
retried: it answered, and asking a second time over a new session would turn one
refusal into two. Nor is a change the caller says may be asked only once, where
its failure does not prove it never ran: a restart asked again is a second
restart, so that call is lost after sending, said so, and left to the walk. A
caller says which kind of call each is (`Asking`): a read changes nothing, and is
never lost after sending.

`call` blocks the calling thread until the answer arrives. The session lives on
a loop of its own and no call opens another, so a caller already on an event loop
is answered rather than met by the `RuntimeError` a loop per call would raise.

Every call is traced across the boundary, this half here and the other in
`server`, two halves of one convention. The client makes each call a span and
sends that span's context in the request's `_meta`, as OTel's MCP conventions
and MCP's SEP-414 both say to; `TracedMCPServer` is the server that reads it back
and answers inside the caller's trace. `_meta` rather than an HTTP header because
the session is held: its headers were fixed when it opened, and `_meta` travels
with each call. The SDK traces each request too, on the client's loop:
each call runs there in a copy of its caller's context, so the SDK's span is
this one's child and the trace runs unbroken to the server.

And every call that was answered is in the replay log (spec §4 principle 6),
because `call` files it: every tool of either tier passes there, so no caller
keeps a receipt of its own and none can leave one out.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Generator
from concurrent.futures import Future
from contextlib import contextmanager
from enum import Enum
from types import TracebackType
from typing import Any, Final, Protocol, Self
from urllib.parse import urlsplit

import httpx2
from core import Holding, RunLost, Stopwatch, said_in_its_words
from core.replay import Receipts
from core.telemetry import (
    ERROR_TYPE,
    GEN_AI_EXECUTE_TOOL_OPERATION,
    GEN_AI_OPERATION_NAME,
    GEN_AI_TOOL_NAME,
    MCP_CLIENT_OPERATION_DURATION,
    MCP_METHOD_NAME,
    MCP_TOOLS_CALL_METHOD,
    SERVER_ADDRESS,
    SERVER_PORT,
    UNIT_SECONDS,
)
from mcp.types import (
    CallToolResult,
    ListToolsResult,
    PaginatedRequestParams,
    RequestParamsMeta,
    TextContent,
    TextResourceContents,
    Tool,
)
from mitigation_contract import ChangeRefusal, ChangeRefusalKind
from opentelemetry import metrics, propagate, trace
from opentelemetry.metrics import Meter
from opentelemetry.trace import SpanKind, Tracer
from pydantic import TypeAdapter, ValidationError

from mcp_transport.errors import (
    REFUSAL_KEY,
    TOOL_ERROR_PREFIX,
    LostAfterSending,
    McpToolError,
    McpUnreachable,
    never_sent,
    said_on,
)
from mcp_transport.server import WHAT_IT_WAS_TOLD
from mcp_transport.session import (
    NOT_A_CALL_SECONDS,
    PING_SECONDS,
    HeldSession,
    an_http_client_waiting,
)

logger = logging.getLogger(__name__)

# MCP's methods for listing a server's tools and for reading a resource of it, as a
# refusal names what was asked.
_TOOLS_LIST_METHOD: Final = "tools/list"
_RESOURCES_READ_METHOD: Final = "resources/read"

# What a server's process was told, each fact by its name.
_TOLD: Final = TypeAdapter(dict[str, str])

# The instrumentation scope a call's span and duration are reported under.
_SCOPE = __name__

# MCP's own vocabulary, not Argus's. A tool answering with something that is not
# already a JSON object - a list of log lines, a list of buckets - has it wrapped
# under this key, because structured content has to be an object at the top
# level. A tool answering with a mapping is already one and arrives unwrapped.
STRUCTURED_RESULT_KEY: Final = "result"

# A call's `_meta` as the SDK types it, built from the carrier a call fills:
# validated rather than cast, so a key the type cannot hold fails here.
_AS_REQUEST_META: Final = TypeAdapter(RequestParamsMeta)

# Where in a call's `_meta` the claim it is made for is said, as `Fence.spoken`
# says it. In `_meta` rather than a header for the trace's reason: the session
# is held, and its headers were fixed before any run was claimed. Prefixed with
# the project's name, as MCP asks of a key that is not its own.
FENCE_META_KEY: Final = "argus/fence"
# And the action a change is made for, by its row's id, for the same reasons:
# what the write tier marks the change with, so the platform says whose it was.
ACTION_META_KEY: Final = "argus/action"


class Asking(Enum):
    """What kind of call a tool call is, which decides what a call whose answer
    was lost comes to.

    A read changes nothing, so however its answer was lost it is asked once
    more, and a second failure is raised as it came. A change may have been
    carried out by an asking whose answer was lost, so where nothing can say
    whether it was, it is `LostAfterSending`: asked once more where a second
    asking finds its own mark and is answered as made (`CHANGE`), and never
    where a second asking would carry it out twice (`CHANGE_ASKED_ONCE`).
    """

    READ = "read"
    CHANGE = "change"
    CHANGE_ASKED_ONCE = "change asked once"


class WhichAsking(Enum):
    """Which asking of a call is being sent: its first, or the one sent again
    over a new session after the first failed
    (`_asked_again_if_the_connection_failed`)."""

    FIRST = "first"
    SECOND = "second"


# How long one asking of a tool waits for its answer, given the tool's name and
# which asking of its call it is.
AskingBound = Callable[[str, WhichAsking], float]


def _about_the_world(refused: McpToolError) -> bool:
    """Whether a second asking's refusal speaks for the estate rather than for
    that asking alone: somebody's change since, read by the tier after whatever
    the first asking did."""
    return refused.refusal is not None and refused.refusal.kind is ChangeRefusalKind.CHANGED_SINCE


def _the_words_of(result: CallToolResult) -> str:
    """Everything the tool said, joined, with nothing escaped on the way.

    A failed call comes back as content blocks rather than as a string, and only
    the text ones carry words.
    """
    return " ".join(
        block.text for block in result.content if isinstance(block, TextContent)
    )


def _the_tools_own_words(name: str, spoken: str) -> str:
    """What a tool that failed said, without what its server put in front of it.

    A tool that raises is answered with the exception's words behind
    `TOOL_ERROR_PREFIX`; a tool that said nothing is named, so the failure
    still says whose it was.
    """
    own = spoken.removeprefix(TOOL_ERROR_PREFIX.format(name=name)).strip()

    return own if own else f"[{name}] failed and said nothing"


def _the_refusal_in(name: str, result: CallToolResult) -> ChangeRefusal | None:
    """The refusal a failed call carried in its structured content, or `None`
    where it carried none - a tool that raised for a reason nobody foresaw.

    One that will not read is no refusal, and said so in the log: what is in
    hand is already a failure, and it is read as one nobody accounted for
    rather than as one that left nothing."""
    structured = result.structured_content

    if structured is None or REFUSAL_KEY not in structured:
        return None

    try:
        return ChangeRefusal.model_validate(structured[REFUSAL_KEY])
    except ValidationError:
        logger.warning("a refusal could not be read", exc_info=True, extra={"tool": name})

        return None


class BuildsClient(Protocol):
    """What builds a tier the client it asks over - `McpClient`, or a suite's
    stand-in.

    Asked with everything a tier has to decide of its client, so that one the
    tier leaves out is a type error at its own line: a `Callable[..., McpClient]`
    would take the call without it.
    """

    def __call__(self,
                 url: str,
                 /,
                 *,
                 contract: int,
                 answered_within: float,
                 holding: Holding | None,
                 receipts: Receipts) -> McpClient: ...


class McpClient:
    """One MCP server, reached over one session held open to it.

    Built where a process starts and closed when it ends - a client per tier per
    process, not per call and not per agent. Connecting is deferred to the first
    call, so building one at a composition root reaches nothing and a process
    that never asks a tool anything never opens a socket.

    Safe to share: the session lives on this client's own event loop, in its own
    thread, and callers from any thread or any other loop submit work to it.
    Closing is part of that bargain - a call still in flight when the owner
    closes is failed as `McpUnreachable` rather than left waiting, because a
    tool call carries no deadline of its own and a caller stranded on a session
    that is never coming back would wait for the life of the process.

    Each call is a span, opened on the calling thread rather than on the
    client's loop: the loop's thread has no idea which agent asked, and a span
    opened there would start a trace of its own. `tracer` and `meter` default to
    the process's own, which are no-ops until `telemetry` installs an SDK.

    Each call also says which claim of a run it is made for, where the process
    `holding` one holds it: the write tier makes a change only for the claim
    that holds the run. Read as the call is made rather than when the client is
    built, because one client serves every run its process walks. It has no
    default, and `None` is a client whose calls are made for no claim.

    `receipts` keeps each call that was answered. Beside `holding` rather than
    read off it, because a client whose calls are made for no claim is asked by
    a walk all the same, and its reads are the walk's to log.

    `contract` is the number of the contract the tier that builds this speaks. A
    server that says another as a session opens is one no session can be had to
    (`McpUnreachable`, with both numbers in its words), and has no default here for
    the reason `answered_within` has none: it is the tier's to know.

    `answered_within` is how many seconds a call waits for its answer before it
    is taken to be lost, and it has no default here: how long the slowest tool
    a server serves may take is the server's tier's to know, so each tier sets
    its own where it builds its client. A call that meets it was sent, and is
    asked again only where asking again is harmless (`call`).

    `answered_within_for` says how long one asking waits for its answer, asked
    for every asking sent with the tool's name and which asking of the call it
    is (`WhichAsking`); left out, every asking waits `answered_within`. It can
    shorten a wait and never lengthen one: `answered_within` is the longest any
    asking waits. Each asking of a call asked again waits its own bound - the
    first's having run out is what has the second asked.

    `not_a_call_within` is how long every request over a session that is not a
    tool call waits (`NOT_A_CALL_SECONDS`): the handshake opening it, and a list
    of its tools - the client's own (`list_tools`) or the SDK's after a
    session's first call to a tool. A session that does not open within it is a
    server unreachable, and a call asked again waits it for its new session on
    top of its two askings' bounds. `pinged_within` is how long the ping before
    a change asked once waits (`PING_SECONDS`), and never longer than
    `not_a_call_within`: a ping whose connection is refused is left unanswered
    by the SDK, not failed, so a session whose server has gone is found gone
    only once this has passed.

    `http_client_waiting` builds the HTTP client each session is opened over,
    handed the longer of `answered_within` and `not_a_call_within` - what it
    reads for is the longest any request over it may wait, and each request's
    own bound is the SDK's to keep; it defaults to `an_http_client_waiting`,
    and is a parameter so that what a session travels over, and that it is
    closed with the session, can be asserted.
    """

    def __init__(self,
                 url: str,
                 answered_within: float,
                 *,
                 contract: int,
                 holding: Holding | None,
                 receipts: Receipts,
                 tracer: Tracer | None = None,
                 meter: Meter | None = None,
                 clock: Stopwatch = time.monotonic,
                 http_client_waiting: Callable[[float], httpx2.AsyncClient] = (
                     an_http_client_waiting
                 ),
                 answered_within_for: AskingBound | None = None,
                 not_a_call_within: float = NOT_A_CALL_SECONDS,
                 pinged_within: float = PING_SECONDS) -> None:
        self._url = url
        self._answered_within = answered_within
        self._answered_within_for = answered_within_for
        self._session = HeldSession(url,
                                    contract=contract,
                                    answered_within=answered_within,
                                    not_a_call_within=not_a_call_within,
                                    pinged_within=pinged_within,
                                    http_client_waiting=http_client_waiting)
        self._holding = holding
        self._receipts = receipts
        self._tracer = tracer if tracer is not None else trace.get_tracer(_SCOPE)
        measured_by = meter if meter is not None else metrics.get_meter(_SCOPE)
        self._duration = measured_by.create_histogram(
            MCP_CLIENT_OPERATION_DURATION, unit=UNIT_SECONDS,
            description="How long a tool call took, refused and failed calls included."
        )
        self._clock = clock
        where = urlsplit(url)
        self._server_address = where.hostname or ""
        self._server_port = where.port

    def call[T](self,
                name: str,
                returns: Callable[[Any], T],
                *,
                asking: Asking,
                **kwargs: object) -> T:
        """Calls one tool and reads its answer as `returns` says it should be.

        Blocks the calling thread, which is what every caller in Argus wants: a
        LangGraph node, an investigation loop and a mitigation's verification are
        all ordinary synchronous code with nothing else to be getting on with.

        `returns` is a callable rather than a `TypeAdapter` so that a type
        already having one parsing door keeps it - `parse_undo_descriptor` is
        passed as it stands, and the union's own adapter stays where it belongs.
        Reading happens on the calling thread, never on the client's loop: that
        loop exists to hold a session, not to validate models.

        `asking` says what kind of call this is (`Asking`), and has no default:
        a call left to one would be a read lost as a change, or a change asked
        as a read. A read is asked once more where its answer was lost, and
        never `LostAfterSending`. A change is asked once more too, since a
        write whose second asking finds its own mark is answered as made. A
        change asked once is a tool a second asking would carry out twice -
        its failures are then asked again only where they prove the call never
        ran, and any other is `LostAfterSending`; and the held session is
        pinged before it is sent, so a session found gone is replaced before
        anything leaves this process. Every other keyword is the tool's own
        argument.

        A call that was answered is filed once, as it was answered: one asked
        again over a new session is still one call, and one that raised brought
        nothing back to keep. An answer `returns` then cannot read is filed too,
        since the tool gave it.
        """
        with self._a_tool_call(name) as meta:
            answer = self._submitted(name, kwargs, meta, asking).result()

        self._receipts.keep(name, kwargs, answer)

        return returns(answer)

    def list_tools(self) -> list[Tool]:
        """Every tool the server serves, as it declares them, in its own order.

        The server owns a tool's definition (MCP, `tools/list`) and a caller
        offers what it declares rather than keeping a copy. Every tool, as
        declared: which of them anybody offers a model, and whether one can be,
        is the offer's to decide - a server may serve a tool no offer could
        carry, and reading it into one here would make the whole list
        unreadable. Every page is read; a list stopped at its first is a part
        of what is served.
        """
        # The loop first: a closed client raises here, before there is a
        # coroutine to leave unawaited.
        loop = self._session.running_loop()

        return asyncio.run_coroutine_threadsafe(self._listed(), loop).result()

    def what_it_was_told(self) -> dict[str, str]:
        """What the server's process was told of the facts it shares with others, each
        by the name it is configured under (`TracedMCPServer`).

        Raises `McpUnreachable` where no session could be had. Neither a tool's call
        nor filed as one: a process asks as it starts, for no incident, and a walk to
        learn whether the server is there at all.
        """
        # The loop first, as in `list_tools`.
        loop = self._session.running_loop()

        return asyncio.run_coroutine_threadsafe(self._told(), loop).result()

    @contextmanager
    def _a_tool_call(self, name: str) -> Generator[dict[str, Any]]:
        """One call's span and duration, and the `_meta` that carries it across.

        Yields the carrier the span's context was injected into, which is what
        the call sends - so a server reading it answers inside this span - and
        the claim held now and the action acted for, where there are. A failure
        is said on the span and in the measurement, then raised on as it was.
        """
        measured: dict[str, str] = {
            MCP_METHOD_NAME: MCP_TOOLS_CALL_METHOD,
            GEN_AI_TOOL_NAME: name
        }

        with self._tracer.start_as_current_span(
            f"{MCP_TOOLS_CALL_METHOD} {name}",
            kind=SpanKind.CLIENT,
            attributes={
                **measured,
                GEN_AI_OPERATION_NAME: GEN_AI_EXECUTE_TOOL_OPERATION,
                SERVER_ADDRESS: self._server_address,
                **({SERVER_PORT: self._server_port} if self._server_port is not None else {})
            },
            set_status_on_exception=False
        ) as span:
            carrier: dict[str, Any] = {}
            propagate.inject(carrier)
            held = self._holding.current() if self._holding is not None else None

            if held is not None:
                carrier[FENCE_META_KEY] = held.spoken()

            acting_for = (
                self._holding.current_action() if self._holding is not None else None
            )

            if acting_for is not None:
                carrier[ACTION_META_KEY] = acting_for

            started_at = self._clock()

            try:
                yield carrier
            # Whatever stopped it, a lost run too: the call was made all the same.
            except BaseException as error:
                said_on(span, error)
                self._duration.record(self._clock() - started_at,
                                      {**measured, ERROR_TYPE: type(error).__name__})
                raise

            self._duration.record(self._clock() - started_at, measured)

    def close(self) -> None:
        """Puts the session down and stops the loop holding it
        (`HeldSession.close`)."""
        self._session.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self,
                 exc_type: type[BaseException] | None,
                 exc: BaseException | None,
                 traceback: TracebackType | None) -> None:
        self.close()

    def _submitted(self,
                   name: str,
                   arguments: dict[str, object],
                   meta: dict[str, Any],
                   asking: Asking) -> Future[object]:
        """One tool call, handed to the loop that holds the session - and run
        there in a copy of the calling thread's context, the call's span
        current in it.

        Handed from the calling thread, which is what carries the context
        across: `run_coroutine_threadsafe` schedules the call with
        `call_soon_threadsafe`, which runs it in a copy of the context current
        where it was scheduled. The loop's thread has its own, with no span in
        it, and the SDK opens a span for every request it sends from whatever
        context is current - and writes that span's context into the call's
        `_meta` over the one carried there. Run inside the caller's, the SDK's
        span is the call's child, and the server answers inside the walk's
        trace.
        """
        # The loop first, as in `list_tools`.
        loop = self._session.running_loop()

        return asyncio.run_coroutine_threadsafe(
            self._call(name, arguments, meta, asking), loop
        )

    async def _call(self,
                    name: str,
                    arguments: dict[str, object],
                    meta: dict[str, Any],
                    asking: Asking) -> object:
        """One tool call, however it ends - including the client closing under it.

        A cancellation here is the client being closed and nothing else: no
        caller can cancel one of these, since what a caller holds is a future on
        another loop. It arrives as `McpUnreachable`, because what happened is
        that the server became unreachable, and a `CancelledError` surfacing in
        a walk would look like the walk being cancelled instead.
        """
        try:
            return await self._asked_again_if_the_connection_failed(
                name, arguments, meta, asking
            )
        except asyncio.CancelledError:
            if not self._session.closing:
                raise

            raise McpUnreachable(
                f"the client for [{self._url}] closed while [{name}] was in flight"
            ) from None

    async def _asked_again_if_the_connection_failed(
        self, name: str, arguments: dict[str, object], meta: dict[str, Any], asking: Asking
    ) -> object:
        """One tool call, and the one retry a held session needs.

        The retry is about the connection and nothing else. A tool that reported
        an error was reached, so it is raised as it came - a lost run among them,
        which is lost over every session there is; anything else means the
        session this call was made over is no longer one - which is what a
        restarted server or an idle timeout looks like from here - and the answer
        is a new session rather than a failed incident.

        A read ends there: it changed nothing, so a second failure is raised as
        it came. A change asked once whose failure does not prove it never ran
        may be running still, and is `LostAfterSending` rather than asked again.

        And for a change whose first asking may have been sent, the call ends in
        whatever the second answers for the world: its answer, a refusal of
        somebody's change since as it came - the tier read the estate after
        whatever the first did - or `RunLost`. Anything else speaks for the
        second asking alone, while the first may be carrying the change out
        still, so it is `LostAfterSending`.
        So is a second asking of a change that failed without proving it never
        ran, after a first that provably did not: it was sent, and there is no
        third.

        A first asking that waited out its bound is one of the failures asked
        again, since an answer that never came is how a session gone dead looks
        from here too. Each asking waits the bound `answered_within_for` gives
        it as the first or the second, over a session that took
        `not_a_call_within` at most to open.
        """
        try:
            return await self._ask(name, arguments, meta, asking, WhichAsking.FIRST)
        except McpToolError:
            raise
        except Exception as failed:
            if asking is Asking.CHANGE_ASKED_ONCE and not never_sent(failed):
                raise self._lost_after_sending(name, failed) from failed

            may_have_been_sent = not never_sent(failed)
            logger.warning("asking for a tool call again over a new session", exc_info=True,
                           extra={"tool": name})

        await self._session.rebuilt()

        try:
            return await self._ask(name, arguments, meta, asking, WhichAsking.SECOND)
        except McpToolError as refused:
            if _about_the_world(refused):
                raise

            if asking is not Asking.READ and may_have_been_sent:
                raise self._lost_after_sending(name, refused) from refused

            raise
        except Exception as failed:
            # Either asking of a change may have been sent: the second's own
            # failure is lost after sending where it does not prove it never
            # ran - there is no third asking.
            if asking is not Asking.READ and (may_have_been_sent or not never_sent(failed)):
                raise self._lost_after_sending(name, failed) from failed

            raise

    def _lost_after_sending(self, name: str, failed: Exception) -> LostAfterSending:
        """`name`'s call, said to be lost after it was sent, with what ended it."""
        return LostAfterSending(
            f"[{name}] was sent to [{self._url}] and its answer never came back, "
            f"so nothing can say whether it was carried out: "
            f"{said_in_its_words(failed)}"
        )

    async def _ask(self,
                   name: str,
                   arguments: dict[str, object],
                   meta: dict[str, Any],
                   asking: Asking,
                   which: WhichAsking) -> object:
        """Calls the tool over whatever session is currently published - one
        found answering first, for a change asked once - as the `which` asking
        of its call, waiting as long as that asking may."""
        session = await self._session.the_session_for(name)

        if asking is Asking.CHANGE_ASKED_ONCE:
            session = await self._session.still_answering(session, name)

        waits = self._answered_within

        if self._answered_within_for is not None:
            waits = min(waits, self._answered_within_for(name, which))

        return _answered(name, await session.call_tool(
            name, arguments=arguments, read_timeout_seconds=waits,
            meta=_AS_REQUEST_META.validate_python(meta)
        ))

    async def _listed(self) -> list[Tool]:
        """Every tool listed, and the one retry a held session needs."""
        return await self._once_more_over_a_new_session(
            self._every_tool_listed_now, again="listing the tools again over a new session"
        )

    async def _told(self) -> dict[str, str]:
        """What the server was told, and the one retry a held session needs."""
        return await self._once_more_over_a_new_session(
            self._told_now, again="asking what a server was told again over a new session"
        )

    async def _once_more_over_a_new_session[T](self,
                                               ask: Callable[[], Awaitable[T]],
                                               *,
                                               again: str) -> T:
        """What `ask` answers, asked once more over a new session where the first
        failed, for `_asked_again_if_the_connection_failed`'s reason - and the second
        failure raised as it came. For what no tool does, and changes nothing."""
        try:
            return await ask()
        except McpUnreachable:
            raise
        except Exception:
            logger.warning(again, exc_info=True, extra={"url": self._url})
            await self._session.rebuilt()

            return await ask()

    async def _told_now(self) -> dict[str, str]:
        """What the server was told, over whatever session is currently published."""
        session = await self._session.the_session_for(_RESOURCES_READ_METHOD)
        said = await session.read_resource(WHAT_IT_WAS_TOLD)

        return _TOLD.validate_json("".join(
            content.text for content in said.contents
            if isinstance(content, TextResourceContents)
        ))

    async def _every_tool_listed_now(self) -> list[Tool]:
        """Every tool listed over whatever session is currently published."""
        session = await self._session.the_session_for(_TOOLS_LIST_METHOD)

        return await every_tool_listed(
            lambda cursor: session.list_tools(
                params=PaginatedRequestParams(cursor=cursor) if cursor else None
            )
        )


async def every_tool_listed(
    page: Callable[[str | None], Awaitable[ListToolsResult]]
) -> list[Tool]:
    """Every tool a server lists, page after page, in the order it lists them.

    MCP pages `tools/list`: an answer naming a next cursor has more to come,
    and `page` is asked for the page after it until one names none.
    """
    listed: list[Tool] = []
    cursor: str | None = None

    while True:
        answered = await page(cursor)
        listed.extend(answered.tools)
        cursor = answered.next_cursor

        if not cursor:
            return listed


def _answered(name: str, result: CallToolResult) -> object:
    """What the tool said, unwrapped, or the error it reported instead.

    An error is raised saying what a person reads - in an escalation's reason,
    the timeline, the postmortem and a Slack line - and carrying what the
    caller acts on, both from the refusal the server answered with
    (`_the_refusal_in`). A failure that carried none is a tool that raised for
    a reason nobody foresaw, which said nothing about the estate.
    """
    if result.is_error:
        refusal = _the_refusal_in(name, result)

        if refusal is None:
            raise McpToolError(_the_tools_own_words(name, _the_words_of(result)))

        # The walk's own exception rather than a kind of tool error, because
        # what it means is not about the tool: the walk is to stop.
        if refusal.kind is ChangeRefusalKind.RUN_LOST:
            raise RunLost(refusal.words)

        # Any refusal may carry what it left, the unaccounted ones too: a change
        # request whose answer was lost still reports the suspension before it.
        raise McpToolError(refusal.words, refusal)

    structured = result.structured_content

    if structured is None:
        return None

    return structured.get(STRUCTURED_RESULT_KEY, structured)
