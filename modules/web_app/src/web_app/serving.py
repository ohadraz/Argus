"""What both applications answer a request with: where its connections and its
tracer come from, the bytes it arrived as, and how a person's ending is made.

The rule each of them starts under is here too: the pool it holds for as long as it
is up, and the refusal to hear two of what the rest of Argus knows one of.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from http import HTTPStatus
from typing import Annotated, Final

from fastapi import Depends, FastAPI, HTTPException, Request
from incident_record import AtAPersonsWord, at_a_persons_word_over
from opentelemetry import trace
from opentelemetry.trace import Tracer
from postgres import Connections, DatabaseSettings, open_pool

# The instrumentation scope both applications' spans are reported under.
_SCOPE: Final = __name__

# The most bytes of a delivery that are read. A signature is checked over the whole
# of a body, so whoever finds the address has this much held in memory before it is
# refused. GitHub's own cap on a webhook's payload, the largest any sender names.
LONGEST_DELIVERY: Final = 25 * 1024 * 1024


def holding_a_pool(database: DatabaseSettings
                   ) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    """The lifespan of an application that serves from the database at `database`.

    The pool is opened by the lifespan and closed by it, which is the whole of
    why it is one: a process that serves requests wants connections ready
    before the first one arrives and given back when the last one has been
    answered. What a route needs, it asks for; what it asks for comes from
    here.

    The schema is checked - opening the pool does that - and never applied, since
    neither application is the owner of the tables it reads and writes.
    """
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        """What the process holds for as long as it is up."""
        with open_pool(database, holding=None) as pool:
            app.state.connections = pool.connection

            yield

    return lifespan


def refuse_a_second(what: str, registered: Mapping[str, object], because: str) -> None:
    """Refuses to start hearing two of what the rest of Argus knows one of."""
    if len(registered) > 1:
        raise ValueError(f"more than one {what} is registered, {sorted(registered)}: {because}")


def connections_of(request: Request) -> Connections:
    """Where a route gets its connections: from the process that is serving it.

    A dependency rather than a module-level reach, so a route says in its own
    signature that it touches the database and can be handed something else
    entirely by whoever is calling it.
    """
    connections: Connections = request.app.state.connections

    return connections


async def body_of(request: Request) -> bytes:
    """The bytes that arrived, as they arrived, or a `413` once they are more than
    `LONGEST_DELIVERY`.

    Counted as they arrive, and nothing past the cap is waited for: the length a
    sender declares is its own word, and a body sent in chunks declares none.

    A dependency so a synchronous route can be handed them: a synchronous
    handler cannot await the body itself, and a sender's signature is over
    these bytes rather than anything parsed out of them. Read here, on the
    event loop, and nothing else is: every webhook route stays synchronous, so
    the database writes and the platforms' API reads after it run in the
    threadpool rather than holding the loop every other request is served on.
    """
    received = bytearray()

    async for chunk in request.stream():
        received += chunk

        if len(received) > LONGEST_DELIVERY:
            raise HTTPException(
                status_code=HTTPStatus.CONTENT_TOO_LARGE,
                detail=f"a delivery is at most {LONGEST_DELIVERY} bytes"
            )

    return bytes(received)


def tracer_of() -> Tracer:
    """What a route makes its spans with: the process's own tracer.

    Looked up per request rather than once at import, so an app built before
    telemetry was started still reports to it. A dependency for the reason the
    connections are one: a test hands in a tracer whose spans it can read back.
    """
    return trace.get_tracer(_SCOPE)


def at_a_persons_word_of(connections: Annotated[Connections, Depends(connections_of)],
                         tracer: Annotated[Tracer, Depends(tracer_of)]) -> AtAPersonsWord:
    """How a route ends an incident at a person's word: the incident record's
    one path, whichever door the person said it through.

    Built per request from the two dependencies it stands on, rather than once
    at startup, so a test that hands in a tracer of its own reads the ending's
    span back - and because the connections exist only inside the lifespan.
    """
    return at_a_persons_word_over(connections, tracer)


type UsingConnections = Annotated[Connections, Depends(connections_of)]
type TheBody = Annotated[bytes, Depends(body_of)]
type Tracing = Annotated[Tracer, Depends(tracer_of)]
type EndingAtAPersonsWord = Annotated[AtAPersonsWord, Depends(at_a_persons_word_of)]
