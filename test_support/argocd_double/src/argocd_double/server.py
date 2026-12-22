"""The app that answers for one `HeldByArgoCd`, in Argo CD's own routes and shapes.

How it is asked and answered, where Argo CD's source says so, read at v3.6.7:
- The routes are server/application/application.proto's.
- A patch travels as text: inside the application route's request, and as the
  whole body of the resource route's, whose selectors are in the query.
- A live manifest, and each a revision renders, is carried as text too. A
  revision that renders none is answered `{}`.
- A patch of the application and a rollback are answered with the application, a
  patch of a resource with its manifest, and an action with `{}`.
- A refusal is grpc-gateway's `error`, `code` and `message`.

Left out on purpose: credentials. No token is looked at here, where Argo CD
answers a 401 to none or an unknown one and a 403 to an account its policy does
not let write. Which token goes where is
`deployment_platform_test/argocd/test_client.py`'s.

Every answer its routes give is dated by the server's own clock. Served through
uvicorn, the app needs `date_header=False`, or uvicorn adds a second `Date` read
off the wall.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC
from email.utils import format_datetime
from typing import Any, Final

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from argocd_double.platform import HeldByArgoCd, Refused, Selected

# The routes, as Argo CD spells them.
APPLICATION: Final = "/api/v1/applications/{application}"
RESOURCE: Final = APPLICATION + "/resource"
RESOURCE_ACTION: Final = APPLICATION + "/resource/actions/v2"
RESOURCE_TREE: Final = APPLICATION + "/resource-tree"
ROLLBACK: Final = APPLICATION + "/rollback"
MANIFESTS: Final = APPLICATION + "/manifests"

_OK: Final = 200
_SERVICE_UNAVAILABLE: Final = 503


def serving(held: HeldByArgoCd) -> FastAPI:
    """The app answering for `held`, and for nothing else: no state of its own,
    so two apps share only what they are both handed."""
    app = FastAPI()

    def dated() -> dict[str, str]:
        now = held.now.astimezone(UTC).replace(microsecond=0)

        return {"Date": format_datetime(now, usegmt=True)}

    def answer(body: Any, status: int = _OK) -> JSONResponse:
        return JSONResponse(body, status_code=status, headers=dated())

    @app.exception_handler(Refused)
    async def refused(request: Request, refusal: Refused) -> JSONResponse:
        return answer({"error": refusal.message, "code": refusal.code,
                       "message": refusal.message}, refusal.status)

    @app.middleware("http")
    async def unless_it_is_down(request: Request,
                                route: Callable[[Request], Awaitable[Response]]) -> Response:
        if held.is_down:
            return Response(status_code=_SERVICE_UNAVAILABLE, headers=dated())

        return await route(request)

    @app.get(APPLICATION)
    async def read_the_application(application: str) -> JSONResponse:
        return answer(held.application(application).served())

    @app.patch(APPLICATION)
    async def patch_the_application(application: str, request: Request) -> JSONResponse:
        asked = await request.json()

        return answer(held.patch_application(application, asked.get("patchType", ""),
                                             json.loads(asked["patch"])))

    @app.get(RESOURCE)
    async def read_a_resource(application: str, request: Request) -> JSONResponse:
        manifest = held.live(application, _selected_by(request.query_params))

        return answer({"manifest": json.dumps(manifest)})

    @app.post(RESOURCE)
    async def patch_a_resource(application: str, request: Request) -> JSONResponse:
        query = request.query_params
        manifest = held.patch_resource(application, _selected_by(query),
                                       query.get("patchType", ""),
                                       json.loads(await request.json()))

        return answer({"manifest": json.dumps(manifest)})

    @app.post(RESOURCE_ACTION)
    async def run_an_action(application: str, request: Request) -> JSONResponse:
        asked = await request.json()
        held.run_action(application, _selected_by(asked), asked.get("action", ""))

        return answer({})

    @app.get(RESOURCE_TREE)
    async def read_the_tree(application: str) -> JSONResponse:
        return answer(held.tree(application))

    @app.post(ROLLBACK)
    async def roll_back(application: str, request: Request) -> JSONResponse:
        asked = await request.json()

        return answer(held.roll_back(application, asked.get("id", 0)))

    @app.get(MANIFESTS)
    async def render(application: str, revision: str | None = None) -> JSONResponse:
        rendered = held.manifests(application, revision)

        return answer({"manifests": [json.dumps(manifest) for manifest in rendered]}
                      if rendered else {})

    return app


def _selected_by(asked: Mapping[str, str]) -> Selected:
    return Selected(group=asked.get("group", ""), kind=asked.get("kind", ""),
                    namespace=asked.get("namespace", ""), name=asked.get("resourceName", ""))
