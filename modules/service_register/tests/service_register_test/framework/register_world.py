"""The Target Service's register as this module's suites have it answer: the one
writer of its answer, served through the adapter's `transport` seam.

The shop answers `GET <base><path naming the service>` with the service's name
and its dependencies, each an object of five fields; a service it holds no entry
for is answered with its name and no dependencies, as the shop answers one
(`registered_service` in the shop's `app.py`). Each answer here is a real
`httpx2.Response` for the request asked, so the adapter reads it as it reads the
shop's, and a register nothing reaches raises what the client raises for a
connection refused.

Every field the adapter reads is imported from it; the one it never reads - the
service's name echoed back - is declared here.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from http import HTTPStatus
from typing import Any, Final

import httpx2
from evidence_contract import ServiceDependency
from service_register.target_service import (
    DEPENDENCIES_FIELD,
    HOST_FIELD,
    NAME_FIELD,
    OWNER_FIELD,
    OWNERSHIP_FIELD,
    PURPOSE_FIELD,
    TargetServiceRegisterSettings,
)
from service_register_double import RegisterState

# How the register answers a request, as `httpx2.MockTransport` is handed it.
type Answers = Callable[[httpx2.Request], httpx2.Response]

# How the register says its body is JSON.
CONTENT_TYPE: Final = "content-type"
JSON_MEDIA_TYPE: Final = "application/json"

# The service's name, echoed back beside its dependencies.
SERVICE_FIELD: Final = "service"

# Where a path template names the service, and what ends the one segment of the
# path the shop's route matches it in.
SERVICE_PLACEHOLDER: Final = "{service}"
SEGMENT_SEPARATOR: Final = "/"

# What the shop's server answers a path that is not its route with.
NOT_FOUND_BODY: Final = {"detail": "Not Found"}


def an_entry_as_the_register_writes(dependency: ServiceDependency) -> dict[str, Any]:
    """One dependency as the register lists it."""
    return {
        NAME_FIELD: dependency.name,
        PURPOSE_FIELD: dependency.purpose,
        HOST_FIELD: dependency.host,
        OWNER_FIELD: dependency.owner,
        OWNERSHIP_FIELD: dependency.ownership
    }


def a_listing_as_the_register_writes(service: str,
                                     dependencies: tuple[ServiceDependency, ...]) -> dict[str, Any]:
    """What the register answers about `service`."""
    return {
        SERVICE_FIELD: service,
        DEPENDENCIES_FIELD: [an_entry_as_the_register_writes(each) for each in dependencies]
    }


def a_register_answering(body: Any, status: HTTPStatus = HTTPStatus.OK) -> Answers:
    """A register answering every question with `body` as JSON, at `status` -
    written here rather than by the client, which takes a body of `None` for
    no body at all rather than JSON's `null`."""

    def answer(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, content=json.dumps(body).encode(),
                               headers={CONTENT_TYPE: JSON_MEDIA_TYPE})

    return answer


def a_register_holding(state: RegisterState,
                       settings: TargetServiceRegisterSettings) -> Answers:
    """A register holding `state`, answering at the address and path `settings`
    name - each service with its own entry, and one it does not hold with none.

    The path is read as the shop's server reads it: decoded, without the query
    or fragment, and matched against the route with the service one segment of
    it - so a name sent unquoted is answered as whatever path it made, and a
    path that is not the route is a 404."""
    before, after = settings.service_registry_service_path.split(SERVICE_PLACEHOLDER)
    before = f"{httpx2.URL(settings.service_registry_base_url).path.rstrip('/')}{before}"
    held = {service.name: service.dependencies for service in state.services}

    def answer(request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        service = path.removeprefix(before).removesuffix(after)
        on_the_route = path.startswith(before) and path.endswith(after)

        if not on_the_route or not service or SEGMENT_SEPARATOR in service:
            return a_register_answering(NOT_FOUND_BODY, HTTPStatus.NOT_FOUND)(request)

        return a_register_answering(
            a_listing_as_the_register_writes(service, held.get(service, ()))
        )(request)

    return answer


def a_register_nothing_reaches() -> Answers:
    """A register no connection reaches."""

    def answer(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    return answer
