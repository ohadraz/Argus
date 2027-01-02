"""The register as the demo Target Service keeps one, and the only place in
Argus that knows its wire shape. Everything above the port sees
`ServiceDependency`.

Two layers, both public, because they fail for different reasons:
`fetch_registered_service` makes the HTTP request and is where a URL and an
outage live, while `what_a_service_depends_on` maps the answer onto the type its
callers reason about. `TargetServiceRegister` is the two composed, behind the
port.
"""

from __future__ import annotations

from typing import Annotated, Any, Final, Protocol
from urllib.parse import quote

import httpx2
from core import (
    UNREADABLE,
    AdapterSettings,
    AddressStr,
    a_route_over,
    said_in_its_words,
    said_with_its_type,
    text_under,
    without_a_password,
)
from evidence_contract import ServiceDependency
from http_applying import REQUEST_FAILED, open_client, raise_for_status, the_status_said
from pydantic import AfterValidator, Field

from service_register.port import ServiceRegisterUnavailable

__all__ = [
    "DEPENDENCIES_FIELD",
    "HOST_FIELD",
    "NAME_FIELD",
    "OWNERSHIP_FIELD",
    "OWNER_FIELD",
    "PURPOSE_FIELD",
    "FetchRegisteredService",
    "TargetServiceRegister",
    "TargetServiceRegisterSettings",
    "fetch_registered_service",
    "what_a_service_depends_on"
]

# The register's own field names. Named rather than spelled at the point of use,
# for the reason every other external vocabulary in Argus is: the register is
# somebody else's document, and a literal buried in a comprehension is a literal
# nobody finds when that document changes.
#
# Public for the suites that write the register's answer, so a second spelling
# of one there is never a second opinion about the register's document. Nothing
# that ships names them: this is the one place that knows the register's wire.
DEPENDENCIES_FIELD: Final = "dependencies"
NAME_FIELD: Final = "name"
PURPOSE_FIELD: Final = "purpose"
HOST_FIELD: Final = "host"
OWNER_FIELD: Final = "owner"
OWNERSHIP_FIELD: Final = "ownership"

REQUEST_TIMEOUT_SECONDS: Final = 10.0


class TargetServiceRegisterSettings(AdapterSettings):
    """Where the register answers, and under what path.

    A template path rather than a fixed route, as the deploy reader's is: the
    demo's `/registry/services/{service}` and whatever a real register spells it
    is are the same setting with different values.

    No credential. A register of what calls what is not secret inside the
    organisation that keeps it, and a field for one here would be a field the
    read tier could be handed a mutating credential in - the flag provider's
    read settings make the same argument about a type that cannot name what it
    must not hold.
    """

    # Where the organisation's service register answers. The demo Target Service
    # stands in for one.
    service_registry_base_url: AddressStr = Field(default=..., min_length=1)
    # A template, as the deploy reader's paths are, so a register with one route
    # per service and one with a single route are the same setting at different
    # values. A path carrying no placeholder formats to itself.
    service_registry_service_path: Annotated[str, AfterValidator(a_route_over("service"))] = (
        "/registry/services/{service}"
    )


class FetchRegisteredService(Protocol):
    """What `what_a_service_depends_on` needs from whatever asks the register.

    A `Protocol` rather than a `Callable` alias so a test can stand it in with
    `create_autospec`, which needs something introspectable. Specing against the
    concrete fetcher would be specing against a different shape: that one takes
    the settings it reads under, and what maps its answer holds none.
    """

    # Positional-only: the service is the whole question, and a stand-in that
    # ignores it should be free to say so in the parameter's name.
    def __call__(self, service: str, /) -> dict[str, Any]: ...


class TargetServiceRegister:
    """The demo Target Service's register, behind the port.

    Built where the read server is wired, and handed on typed as `ServiceRegister`.
    `transport` is where a test puts the register; left out, requests go over the network.
    """

    def __init__(self,
                 settings: TargetServiceRegisterSettings,
                 transport: httpx2.BaseTransport | None = None) -> None:
        self._settings = settings
        self._client = open_client(timeout=REQUEST_TIMEOUT_SECONDS, transport=transport)

    def close(self) -> None:
        """Closes the client the register is asked through."""
        self._client.close()

    def dependencies_of(self, service: str, /) -> list[ServiceDependency]:
        """What the register holds for `service`, asked and then mapped - see
        `what_a_service_depends_on` for what an entry becomes."""
        return what_a_service_depends_on(service, fetch=self._registered)

    def _registered(self, service: str, /) -> dict[str, Any]:
        return fetch_registered_service(service, self._settings, self._client)


def fetch_registered_service(
    service: str,
    settings: TargetServiceRegisterSettings,
    client: httpx2.Client
) -> dict[str, Any]:
    """Asks the register, through `client`, what it holds about one service.

    Any failure to get an answer - unreachable host, error status, a body that
    is not JSON or not an object - becomes `ServiceRegisterUnavailable`. None of them
    may become "it calls nothing".
    """
    path = _service_path(settings, service)
    url = f"{settings.service_registry_base_url}{path}"
    at = without_a_password(settings.service_registry_base_url,
                            configured_in="SERVICE_REGISTRY_BASE_URL")
    the_register = f"the service register at [{at}{path}]"

    try:
        response = client.get(url)
        raise_for_status(response)
    except REQUEST_FAILED as error:
        said = the_status_said(error, "the Target Service") or said_in_its_words(error)

        raise ServiceRegisterUnavailable(
            f"could not read {the_register}: {said}"
        ) from error

    try:
        body = response.json()
    except UNREADABLE as error:
        raise ServiceRegisterUnavailable(
            f"{the_register} answered no listing: {said_with_its_type(error)}"
        ) from error

    if not isinstance(body, dict):
        raise ServiceRegisterUnavailable(
            f"{the_register} answered no listing: {body!r:.200}"
        )

    return body


def what_a_service_depends_on(service: str,
                              fetch: FetchRegisteredService) -> list[ServiceDependency]:
    """The dependencies the register holds for this service, in its own order.

    An empty list for a service the register has no entry for, which is a real
    answer rather than a failure: the register holds nothing, and that is a fact
    about the register. What it must never be is the answer to an outage, which
    is what `ServiceRegisterUnavailable` exists to keep separate - and that exception
    passes through here untouched rather than being softened into an empty list.

    An ownership this system has never heard of comes through as written. Not
    refused, because one new word anywhere in the register would then stop Argus
    reading any of it and every incident would escalate over an entry that is
    not even wrong; and not corrected, because the word itself is the only thing
    that would explain afterwards why a service of the organisation's own was out
    of reach. `ServiceDependency.is_ours` is what makes that safe: it tests for
    the word that means ours, so anything unfamiliar withholds authority rather
    than granting it.

    Anything else that is not a register's listing fails, as the register not
    read rather than as one odd row, because that is what is true from a
    caller's point of view: what it asked for was the estate, and an estate it
    has been given part of is not one it can decide reachability from. The
    register always writes its dependencies, so a body without them - a
    gateway's error document answered 200 - is no listing rather than an empty
    estate. And a dependency with no name, or a name of spaces alone, is not a
    dependency: nothing can be addressed to it and nothing can be looked up by
    it, and reading it as one would put a nameless row in front of the model as
    though the register had described something.
    """
    listing = fetch(service)

    try:
        listed = listing[DEPENDENCIES_FIELD]

        if not isinstance(listed, list):
            raise TypeError(f"the dependencies are not a list: {listed!r:.200}")

        return [_a_dependency_from(entry) for entry in listed]
    except UNREADABLE as error:
        raise ServiceRegisterUnavailable(
            f"the service register's answer for [{service}] is not a listing: "
            f"{said_with_its_type(error)}"
        ) from error


def _a_dependency_from(entry: dict[str, Any]) -> ServiceDependency:
    """One register entry as the type Mitigation weighs, or the reason it is
    not one."""
    dependency = ServiceDependency(
        name=text_under(entry, NAME_FIELD),
        purpose=text_under(entry, PURPOSE_FIELD),
        host=text_under(entry, HOST_FIELD),
        owner=text_under(entry, OWNER_FIELD),
        ownership=text_under(entry, OWNERSHIP_FIELD)
    )

    if not dependency.name.strip():
        raise ValueError(f"an entry names nothing: {entry!r:.200}")

    return dependency


def _service_path(settings: TargetServiceRegisterSettings, service: str) -> str:
    """The path with the service named in it.

    A path naming no service formats to itself, exactly as the deploy reader's
    does, so a register with one route and no parameter is configurable without a
    second setting saying which kind it is.

    The name is quoted whole, since it is the model's to choose: a `?`, `#` or
    `/` left in it would ask another service's path, with a query, a fragment or
    another route, and answer that service's entry as this one's.
    """
    return settings.service_registry_service_path.format(service=quote(service, safe=""))
