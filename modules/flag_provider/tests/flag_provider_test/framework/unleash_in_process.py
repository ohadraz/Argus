"""Unleash as the port's suite reaches it: `unleash_double`, served in-process.

Not a second stand-in for Unleash. The write client's suite serves the same app
to a real server, and a stand-in of this suite's own would be a second thing to
keep right. Its app is asked here through Starlette's `TestClient`, and each
answer handed to the adapter as the `httpx2.Response` it reads, through the
`transport` seam the adapter has for it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Final

import httpx2
from argus_testkit import as_handed
from fastapi.testclient import TestClient
from flag_provider.unleash import UnleashFrontendSettings, UnleashSettings
from flag_provider_double import ProviderState
from unleash_double import HeldByUnleash, serving

# Where the stand-in is addressed. Nothing listens there: the transport answers.
_BASE_URL: Final = "http://unleash.invalid"
_FRONTEND_TOKEN: Final = "default:production.some-frontend-token"
_ADMIN_TOKEN: Final = "*:*.some-admin-token"
_PROJECT: Final = "default"


def unleash_settings(state: ProviderState, argus_actor: str | None) -> UnleashSettings:
    """The write adapter's settings, addressing this stand-in in the seed's
    environment, and recognising `argus_actor` as Argus's - none, where it is
    `None`. Every field named, so a developer's own environment reaches no
    case."""
    return as_handed(UnleashSettings)(
        base_url=_BASE_URL,
        frontend_token=_FRONTEND_TOKEN,
        admin_token=_ADMIN_TOKEN,
        project=_PROJECT,
        environment=state.environment,
        actor=argus_actor or ""
    )


def unleash_frontend_settings() -> UnleashFrontendSettings:
    """The read adapter's settings, addressing this stand-in."""
    return as_handed(UnleashFrontendSettings)(base_url=_BASE_URL, frontend_token=_FRONTEND_TOKEN)


def unleash_holding(state: ProviderState,
                    *,
                    clock: Callable[[], datetime],
                    unreachable: bool = False) -> httpx2.MockTransport:
    """The transport to a server of its own holding `state`, its clock standing
    at what `clock` says now.

    `unreachable` is a server nothing reaches: every request fails as a refused
    connection, before a byte of it was sent.
    """
    held = HeldByUnleash(environment=state.environment, project=_PROJECT,
                         signed_in_as=state.signed_in_as, now=clock(),
                         evaluation_follows=state.evaluation_follows)

    for flag, enabled in state.flags:
        held.hold(flag, enabled=enabled)

    for toggle in state.history:
        held.record(toggle.flag, enabled=toggle.enabled, at=toggle.occurred_at, by=toggle.actor)

    app = TestClient(serving(held), base_url=_BASE_URL)

    def answered(request: httpx2.Request) -> httpx2.Response:
        if unreachable:
            raise httpx2.ConnectError("connection refused", request=request)

        answer = app.request(request.method, str(request.url), headers=dict(request.headers),
                             content=request.content)

        return httpx2.Response(answer.status_code, content=answer.content,
                               headers=dict(answer.headers), request=request)

    return httpx2.MockTransport(answered)
