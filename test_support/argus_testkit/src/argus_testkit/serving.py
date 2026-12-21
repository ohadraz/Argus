"""An app served on one port for a whole suite, standing for a new one each test.

A suite whose server runs in a process of its own starts that process once,
not once a test - and the process is told where its doubles are as it starts.
So a double it reads has to be served at one address for as long as the process
runs, while every test still begins with a double of its own, holding what a
double holds when it is made and nothing an earlier test left in it.

Domain-free like the rest of this package: what is served is an ASGI app, and
whose app it is is nobody's business here.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

# An ASGI app's shape, as Starlette declares it (`starlette.types`): what it is
# handed - the request's scope, then how it hears the client and how it answers
# - and the app itself, so that handing `stand_for` anything else is a type
# error rather than a 500 from inside the server.
type Scope = MutableMapping[str, Any]
type Message = MutableMapping[str, Any]
type Receive = Callable[[], Awaitable[Message]]
type Send = Callable[[Message], Awaitable[None]]
type ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


class InTurn:
    """An ASGI app that hands every request to the app it stands for when the
    request arrives.

    Served once; `stand_for` replaces the app between tests. Each request is an
    ASGI call of its own, so one arriving after that reaches the new app, even
    over a connection a client opened earlier and kept; a request already begun
    finishes in the app it began in. The server's start and its stop are one
    call (ASGI's `lifespan`), made as it starts, so both reach the app it stood
    for then - which suits an app that does nothing as it starts or stops, as a
    double does.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    def stand_for(self, app: ASGIApp) -> None:
        """Every request from now on is `app`'s."""
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self._app(scope, receive, send)
