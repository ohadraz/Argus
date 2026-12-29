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
from flag_provider.unleash import ServiceProject, UnleashSettings
from flag_provider_double import ProviderState
from unleash_double import HeldByUnleash, serving

# Where the stand-in is addressed. Nothing listens there: the transport answers.
_BASE_URL: Final = "http://unleash.invalid"
_FRONTEND_TOKEN: Final = "default:production.some-frontend-token"
# One that sees every project's flags, which is what telling services apart takes.
_FRONTEND_TOKEN_OF_EVERY_PROJECT: Final = "*:production.some-frontend-token"
_ADMIN_TOKEN: Final = "*:*.some-admin-token"
_PROJECT: Final = "default"


def unleash_settings(state: ProviderState, argus_actor: str | None) -> UnleashSettings:
    """The adapter's settings, addressing this stand-in in the seed's
    environment, and recognising `argus_actor` as Argus's - none, where it is
    `None`. A project declared for each service the seed says has flags. Every
    field named, so a developer's own environment reaches no case."""
    services = dict.fromkeys(service for _, service in state.whose)

    return as_handed(UnleashSettings)(
        base_url=_BASE_URL,
        frontend_token=_FRONTEND_TOKEN_OF_EVERY_PROJECT if services else _FRONTEND_TOKEN,
        admin_token=_ADMIN_TOKEN,
        project=_PROJECT,
        projects=tuple(ServiceProject(service=service, project=_the_project_of(service))
                       for service in services),
        environment=state.environment,
        actor=argus_actor or ""
    )


def held_by_unleash(state: ProviderState, *, clock: Callable[[], datetime]) -> HeldByUnleash:
    """What a server of its own holds where the provider holds `state`, its clock
    standing at what `clock` says now."""
    held = HeldByUnleash(environment=state.environment, project=_PROJECT,
                         signed_in_as=state.signed_in_as, now=clock(),
                         evaluation_follows=state.evaluation_follows)

    whose = dict(state.whose)

    for flag, enabled in state.flags:
        held.hold(flag, enabled=enabled,
                  project=_the_project_of(whose[flag]) if flag in whose else None)

    for toggle in state.history:
        held.record(toggle.flag, enabled=toggle.enabled, at=toggle.occurred_at, by=toggle.actor)

    return held


def _the_project_of(service: str) -> str:
    """The project the stand-in keeps `service`'s flags in - not its name, so an
    adapter that asked for the service would find nothing."""
    return f"{service}-flags"


def unleash_holding(held: HeldByUnleash, *, unreachable: bool = False) -> httpx2.MockTransport:
    """The transport to the server holding `held`.

    `unreachable` is a server nothing reaches: every request fails as a refused
    connection, before a byte of it was sent.
    """
    app = TestClient(serving(held), base_url=_BASE_URL)

    def answered(request: httpx2.Request) -> httpx2.Response:
        if unreachable:
            raise httpx2.ConnectError("connection refused", request=request)

        answer = app.request(request.method, str(request.url), headers=dict(request.headers),
                             content=request.content)

        return httpx2.Response(answer.status_code, content=answer.content,
                               headers=dict(answer.headers), request=request)

    return httpx2.MockTransport(answered)
