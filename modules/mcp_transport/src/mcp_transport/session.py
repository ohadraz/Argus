"""The one session Argus keeps to each MCP server, and the loop that holds it.

A client is a connection, not a call. `streamable_http_client` and
`ClientSession` are opened once per server and held for the life of the process
that built one, because a tool call used to pay a full HTTP session setup and an
MCP `initialize` for a question that takes milliseconds to answer - up to twelve
of them in one investigation, before Mitigation has verified anything.

A held session needs two things a fresh one got for free. One is the retry a
dropped connection now asks for, which is `client`'s. The other is here:
anyio's cancel scopes belong to the task that entered them, so a context manager
opened on one task and closed on another raises at shutdown, pointing at this
module rather than at whoever closed the client. One long-lived holder coroutine
therefore opens both, publishes the session, waits, and closes them on its way
out; nothing else ever enters or exits them, and what is
submitted from outside only ever asks over the session it published.

A server and its client are two processes, and while a release goes out they can be of
two releases. So the server says the number of the contract it speaks as the session
opens, and one that speaks another is taken for a server no session can be had to:
nothing is asked of it, and it is tried again as one that is down is.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable
from typing import Final

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from mcp_transport.errors import McpUnreachable, NothingSent

logger = logging.getLogger(__name__)

# How long `close` waits for the holder to put the session down before it stops
# waiting. Bounded because closing is something a process does on its way out,
# and a server that has stopped answering must not be able to keep it alive.
SHUTDOWN_SECONDS: Final = 5.0

# How long a held session has to answer a ping before a change asked once is
# sent over it. Short, because a live server answers one in milliseconds and
# what is being found out is whether the session is still one: a session found
# gone is replaced before anything is sent, where the call itself, sent over
# it, would end as lost after sending.
PING_SECONDS: Final = 5.0

# How long every request over a session that is not a tool call waits for its
# answer: the handshake that opens the session, a list of its tools - the
# client's own or the one the SDK makes after a session's first call to a tool
# - and the ping's ceiling. None of it is a tool's work, so none of it may take
# as long as the slowest tool: a server that took the connection and never
# finished the handshake would otherwise hold every call waiting on it for the
# whole of the tool bound, and be found unreachable only then. Generous beside
# the milliseconds a live server takes, because a loaded machine is still a
# live one.
NOT_A_CALL_SECONDS: Final = 30.0

# How long an HTTP request waits for everything but a read - connecting,
# writing, a connection from the pool: the SDK's own bound for them
# (`mcp.shared._httpx_utils.MCP_DEFAULT_TIMEOUT`). The read is the answer bound.
_HTTP_SECONDS: Final = 30.0


def an_http_client_waiting(answered_within: float) -> httpx2.AsyncClient:
    """The HTTP client a held session is opened over, waiting `answered_within`
    seconds to read.

    A tool written as a plain function says nothing on its stream until it
    returns, so the read timeout is how long a tool's answer may take. Left at
    the client's own five seconds, or the SDK's five minutes, an answer the
    tier is still working on is dropped - and the SDK, which swallows a stream
    that ends, leaves the call waiting for it for ever. Everything that is not
    a read keeps the bound the SDK gives it. Redirects are the SDK's: it follows
    one only within the endpoint's origin, whatever the client says.
    """
    return httpx2.AsyncClient(timeout=httpx2.Timeout(_HTTP_SECONDS, read=answered_within))


class HeldSession:
    """One session to one MCP server, open on an event loop of its own, in its
    own thread, and replaced when it is asked to be (`rebuilt`).

    Held for one client (`McpClient`), which submits its coroutines to
    `running_loop` from any thread. `the_session_for`, `still_answering` and
    `rebuilt` are awaited by those coroutines alone, on that loop. Nothing is
    opened until the loop is first asked for.

    `contract` is the number of the contract its client speaks.

    What each bound is, and what `http_client_waiting` builds, is said where
    they are chosen (`McpClient`); none has a default here.
    """

    def __init__(self,
                 url: str,
                 *,
                 contract: int,
                 answered_within: float,
                 not_a_call_within: float,
                 pinged_within: float,
                 http_client_waiting: Callable[[float], httpx2.AsyncClient]) -> None:
        self._url = url
        self._contract = contract
        self._answered_within = answered_within
        self._not_a_call_within = not_a_call_within
        self._pinged_within = pinged_within
        self._http_client_waiting = http_client_waiting
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._starting = threading.Lock()
        self._closing = False
        # Everything below belongs to the session's own loop and is read or
        # written under `_cycled` alone. `_generation` counts the sessions this
        # has published, which is what tells a caller waiting for a rebuild that
        # the one it asked for has actually happened.
        self._session: ClientSession | None = None
        self._failure: BaseException | None = None
        self._generation = 0
        self._cycled = asyncio.Condition()
        self._rebuild = asyncio.Event()

    @property
    def closing(self) -> bool:
        """Whether this has been closed, or is being."""
        return self._closing

    def running_loop(self) -> asyncio.AbstractEventLoop:
        """The session's loop, started on first use.

        Under a lock because two agents on two threads asking their first
        question at once would otherwise open two sessions and keep the second.
        """
        with self._starting:
            if self._closing:
                raise McpUnreachable(f"the client for [{self._url}] is closed")

            if self._loop is None:
                self._loop = asyncio.new_event_loop()
                self._thread = threading.Thread(
                    target=self._serve,
                    args=(self._loop,),
                    name=f"mcp-client-{self._url}",
                    daemon=True
                )
                self._thread.start()

            return self._loop

    def close(self) -> None:
        """Puts the session down and stops the loop holding it.

        Idempotent, and a no-op for one that never connected. The holder is
        asked to finish rather than cancelled, because the session and the HTTP
        stream have to be closed by the task that opened them.
        """
        with self._starting:
            self._closing = True
            loop, thread = self._loop, self._thread
            self._loop, self._thread = None, None

        if loop is None or thread is None:
            return

        loop.call_soon_threadsafe(self._rebuild.set)
        thread.join(timeout=SHUTDOWN_SECONDS)

    def _serve(self, loop: asyncio.AbstractEventLoop) -> None:
        """The session's thread: its loop, running until the holder finishes.

        And then a little longer. The holder leaving is what tells a waiting
        call there is no session to be had, but a loop stopped the instant it
        returns never runs the calls it just woke - their futures would go
        unresolved, and whoever is blocked on one would stay blocked.
        """
        asyncio.set_event_loop(loop)

        try:
            loop.run_until_complete(self._hold())
            loop.run_until_complete(self._every_call_still_waiting())
        finally:
            loop.close()

    async def _every_call_still_waiting(self) -> None:
        """Ends the calls left over, so their callers are answered.

        Cancelled rather than waited on, because a call suspended inside the
        session is not woken by that session being taken down - the request it
        is waiting for an answer to simply never gets one, and gathering it
        would wait exactly as long as the caller it was supposed to release.
        Each one turns its cancellation into `McpUnreachable` on the way out.
        """
        waiting = asyncio.all_tasks() - {asyncio.current_task()}

        for call in waiting:
            call.cancel()

        await asyncio.gather(*waiting, return_exceptions=True)

    async def _hold(self) -> None:
        """Opens a session, holds it, and opens another when asked to.

        The whole of this module's contact with the two context managers. One
        pass of the loop is one session's life: opened here, published for
        callers to use, and closed here when a rebuild or a close asks for it -
        which is the only arrangement anyio permits, since a cancel scope exited
        by a task that did not enter it raises rather than closing.

        A session that cannot be opened, or that drops once it is, is published
        as the failure it was. Callers see `McpUnreachable` rather than waiting
        for a connection that is not coming, and the next rebuild request tries
        again. The log tells the two apart: one sends a reader to the address,
        the other to a server that was there and went. One that answers and speaks
        another contract is published as a failure too, and its session is used for
        nothing.

        Its HTTP client is one this opens and closes itself, waiting to read as
        long as any answer over it may take (`an_http_client_waiting`): one
        that stopped reading sooner would drop the answer, and the SDK, which
        swallows a read that timed out, would leave its request waiting out its
        own bound for nothing. A tool call over the session waits as long as its
        client says and no longer, and every other request - the handshake
        first - `not_a_call_within`, so neither a call nor a session that got no
        answer waits for ever.
        """
        reads_for = max(self._answered_within, self._not_a_call_within)

        while True:
            opened = False

            try:
                async with (
                    self._http_client_waiting(reads_for) as http_client,
                    streamable_http_client(
                        self._url, http_client=http_client
                    ) as (read, write),
                    ClientSession(
                        read, write, read_timeout_seconds=self._not_a_call_within
                    ) as session
                ):
                    opening = await session.initialize()
                    opened = True
                    refused = self._refused_for_its_contract(opening.server_info.version)
                    await self._publish(session if refused is None else None, refused)
                    await self._rebuild.wait()
                    self._rebuild.clear()
            except Exception as unreachable:
                logger.warning("session lost" if opened else "session could not be opened",
                               exc_info=True, extra={"url": self._url})
                await self._publish(None, unreachable)
                await self._rebuild.wait()
                self._rebuild.clear()

            if self._closing:
                await self._publish(
                    None, McpUnreachable(f"the client for [{self._url}] is closed")
                )
                return

    def _refused_for_its_contract(self, spoken: str) -> McpUnreachable | None:
        """The failure a server that speaks another contract than the client is published
        as, one that says none among them, as a release before there was a number does -
        `None` where the two speak one.

        Handed back and not raised: raised where the session is open, it would come out
        as a group of what every task there ended with, and its words be lost."""
        if spoken == str(self._contract):
            return None

        logger.warning("session not used: the server speaks another contract",
                       extra={"url": self._url, "server_speaks": spoken,
                              "client_speaks": self._contract})

        return McpUnreachable(
            f"it speaks contract [{spoken or 'unnumbered'}] and this process "
            f"[{self._contract}]: they are of two releases, and the one behind has to be replaced"
        )

    async def _publish(self,
                       session: ClientSession | None,
                       failure: BaseException | None) -> None:
        """Hands the session this pass opened - or the failure - to the callers."""
        async with self._cycled:
            self._session = session
            self._failure = failure
            self._generation += 1
            self._cycled.notify_all()

    async def still_answering(self, session: ClientSession, asking: str) -> ClientSession:
        """`session`, where it answers a ping within `pinged_within` - or the
        session that replaces it.

        Asked before a change asked once, because a held session whose server
        has gone is found gone only by sending something over it:
        the call itself, sent over it, would end as lost after sending - a write
        server stopped for a moment would hand the next restart Argus asked for
        to a person, over a restart that never left this process. A ping lost
        the same way costs nothing, and nothing has been sent.
        """
        try:
            async with asyncio.timeout(self._pinged_within):
                await session.send_ping()
        except Exception:
            logger.warning("held session did not answer a ping, opening another",
                           exc_info=True, extra={"tool": asking, "url": self._url})
            await self.rebuilt()

            return await self.the_session_for(asking)

        return session

    async def the_session_for(self, asking: str) -> ClientSession:
        """The session currently published, once there is one to use."""
        async with self._cycled:
            await self._cycled.wait_for(
                lambda: self._generation > 0 or self._closing
            )
            session, failure = self._session, self._failure

        if self._closing:
            raise NothingSent(
                f"the client for [{self._url}] closed while [{asking}] was in flight"
            )

        if session is None:
            why = f": {failure}" if isinstance(failure, McpUnreachable) else ""
            raise NothingSent(f"no session to [{self._url}]{why}") from failure

        return session

    async def rebuilt(self) -> None:
        """Asks the holder for a new session and waits until it has one.

        Waits on the generation rather than on the session, because a caller that
        woke to find a session cannot tell whether it is the one it asked to have
        replaced. Two calls failing at once ask twice and one extra session is
        opened, which costs a connection and is never wrong.

        A closing session is asked for nothing. The holder that would answer is
        on its way out or already gone, so waiting for a session it will never
        publish is waiting for ever - and `the_session_for` is about to say so.
        """
        async with self._cycled:
            if self._closing:
                return

            stale = self._generation
            self._rebuild.set()
            await self._cycled.wait_for(
                lambda: self._generation != stale or self._closing
            )
