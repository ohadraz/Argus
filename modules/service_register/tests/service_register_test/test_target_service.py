"""The register as the demo Target Service keeps one, on its wire.

What the port promises - a service's dependencies as written, an ownership
nobody knows kept, nothing for a service with no entry, and an outage never an
empty estate - is the port's suite's (`test_port.py`). What is here is what only
this register's wire can be asked: where the question goes, and which answers
are not a register's at all. Each of those is `ServiceRegisterUnavailable` rather than
an estate, because an estate read from part of an answer is not one reachability
can be decided from.
"""

from __future__ import annotations

import traceback
from http import HTTPStatus
from pathlib import Path
from typing import Any, override
from unittest.mock import Mock

import httpx2
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    on_a_small_stack,
    the_answer_was,
    the_error_left_out,
    the_error_mentioned,
    the_logged_error_left_out,
)
from evidence_contract import Ownership, ServiceDependency
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict
from service_register import ServiceRegisterUnavailable
from service_register.target_service import (
    DEPENDENCIES_FIELD,
    HOST_FIELD,
    NAME_FIELD,
    TargetServiceRegister,
    TargetServiceRegisterSettings,
)
from service_register_double import RegisterState

from service_register_test.framework.register_world import (
    SERVICE_FIELD,
    Answers,
    a_listing_as_the_register_writes,
    a_register_answering,
    a_register_holding,
    a_register_nothing_reaches,
    an_entry_as_the_register_writes,
)

SOME_SERVICE = "io-shop"
SOME_BASE_URL = "http://registry.invalid"
# A host with an empty label, which no name can be spelled as: the client takes the
# URL, and fails to encode the host only as it dials.
AN_ADDRESS_WHOSE_HOST_CANNOT_BE_SPELLED = "http://registry..invalid"
SOME_SERVICE_PATH = "/registry/services/{service}"

SOME_DEPENDENCY = ServiceDependency(name="io-pricing", purpose="prices a basket",
                                    host="io-pricing.example", owner="the pricing team",
                                    ownership=Ownership.INTERNAL)


@pytest.mark.unit
def test_the_register_is_asked_about_the_service_at_the_configured_path() -> None:
    # The path is a template, as the deploy reader's is, so the demo's route and
    # a real register's are the same setting with different values.
    Scenario() \
        .given(some_settings := _some_registry_settings()) \
        .given(asked := Mock(wraps=a_register_holding(RegisterState(), some_settings))) \
        .given(register := TargetServiceRegister(some_settings,
                                                 transport=httpx2.MockTransport(asked))) \
        .when(lambda: register.dependencies_of(SOME_SERVICE)) \
        .then(_the_url_asked_for(
            asked, f"{SOME_BASE_URL}{SOME_SERVICE_PATH.format(service=SOME_SERVICE)}"
        ))


@pytest.mark.unit
@pytest.mark.parametrize("an_error_status", [
    pytest.param(HTTPStatus.NOT_FOUND, id="404"),
    pytest.param(HTTPStatus.INTERNAL_SERVER_ERROR, id="500"),
    pytest.param(HTTPStatus.SERVICE_UNAVAILABLE, id="503")
])
def test_a_register_answering_an_error_status_is_unavailable(an_error_status: HTTPStatus) -> None:
    # The body is a listing, so only the status can be what refuses it.
    Scenario() \
        .given(register := TargetServiceRegister(
            _some_registry_settings(),
            transport=httpx2.MockTransport(a_register_answering(
                a_listing_as_the_register_writes(SOME_SERVICE, (SOME_DEPENDENCY,)), an_error_status
            ))
        )) \
        .when(attempting(lambda: register.dependencies_of(SOME_SERVICE))) \
        .then(all_of(
            an_error_was_raised(ServiceRegisterUnavailable),
            # And not in the HTTP library's sentence, which says the address again.
            the_error_mentioned(f"the Target Service answered {an_error_status.value} "
                                f"{an_error_status.phrase}"),
            the_error_left_out("for url")
        ))


@pytest.mark.unit
def test_a_register_nobody_answers_at_is_unavailable_and_says_why() -> None:
    Scenario() \
        .given(register := TargetServiceRegister(
            _some_registry_settings(),
            transport=httpx2.MockTransport(a_register_nothing_reaches())
        )) \
        .when(attempting(lambda: register.dependencies_of(SOME_SERVICE))) \
        .then(all_of(
            an_error_was_raised(ServiceRegisterUnavailable),
            the_error_mentioned("]: connection refused")
        ))


@pytest.mark.unit
def test_an_address_whose_host_cannot_be_spelled_is_unavailable() -> None:
    # A deployment's typo, refused by the client before anything is asked - and
    # still a register that could not be read, so still the port's failure.
    Scenario() \
        .given(register := TargetServiceRegister(as_handed(TargetServiceRegisterSettings)(
            service_registry_base_url=AN_ADDRESS_WHOSE_HOST_CANNOT_BE_SPELLED,
            service_registry_service_path=SOME_SERVICE_PATH
        ))) \
        .when(attempting(lambda: register.dependencies_of(SOME_SERVICE))) \
        .then(an_error_was_raised(ServiceRegisterUnavailable))


def _a_listing_of(*entries: object) -> dict[str, Any]:
    return {SERVICE_FIELD: SOME_SERVICE, DEPENDENCIES_FIELD: list(entries)}


def _an_entry_with(field: str, value: object) -> dict[str, Any]:
    return {**an_entry_as_the_register_writes(SOME_DEPENDENCY), field: value}


def _an_entry_without(field: str) -> dict[str, Any]:
    return {key: value for key, value in an_entry_as_the_register_writes(SOME_DEPENDENCY).items()
            if key != field}


@pytest.mark.unit
@pytest.mark.parametrize("some_body", [
    pytest.param([an_entry_as_the_register_writes(SOME_DEPENDENCY)], id="a-list"),
    pytest.param(None, id="null"),
    pytest.param(SOME_SERVICE, id="a-string"),
    pytest.param({SERVICE_FIELD: SOME_SERVICE}, id="no-dependencies"),
    pytest.param({SERVICE_FIELD: SOME_SERVICE, DEPENDENCIES_FIELD: None},
                 id="dependencies-null"),
    pytest.param({SERVICE_FIELD: SOME_SERVICE, DEPENDENCIES_FIELD: {}},
                 id="dependencies-an-object"),
    pytest.param({SERVICE_FIELD: SOME_SERVICE, DEPENDENCIES_FIELD: ""},
                 id="dependencies-a-string"),
    pytest.param({SERVICE_FIELD: SOME_SERVICE, DEPENDENCIES_FIELD: 0},
                 id="dependencies-a-number"),
    pytest.param(_a_listing_of(SOME_DEPENDENCY.name), id="an-entry-that-is-a-string"),
    pytest.param(_a_listing_of(_an_entry_without(HOST_FIELD)), id="an-entry-missing-a-field"),
    pytest.param(_a_listing_of(_an_entry_with(NAME_FIELD, len(SOME_DEPENDENCY.name))),
                 id="a-name-that-is-a-number"),
    pytest.param(_a_listing_of(_an_entry_with(NAME_FIELD, None)), id="a-name-null"),
    pytest.param(_a_listing_of(_an_entry_with(NAME_FIELD, "")), id="no-name"),
    pytest.param(_a_listing_of(_an_entry_with(NAME_FIELD, "   ")), id="a-name-of-spaces")
])
def test_an_answer_that_is_not_a_register_listing_is_unavailable(some_body: object) -> None:
    # Part of an estate is not one reachability can be decided from; a body
    # with no dependencies - a gateway's error document answered 200 - is no
    # listing, never an empty estate; and a row with no name is nothing a
    # mitigation can be addressed to.
    Scenario() \
        .given(register := TargetServiceRegister(
            _some_registry_settings(),
            transport=httpx2.MockTransport(a_register_answering(some_body))
        )) \
        .when(attempting(lambda: register.dependencies_of(SOME_SERVICE))) \
        .then(an_error_was_raised(ServiceRegisterUnavailable))


@pytest.mark.unit
@pytest.mark.parametrize(("an_entry", "said"), [
    pytest.param(_an_entry_without(HOST_FIELD), f"KeyError: '{HOST_FIELD}'", id="missing"),
    pytest.param(_an_entry_with(HOST_FIELD, None),
                 f"TypeError: [{HOST_FIELD}] is NoneType, not text", id="null"),
    pytest.param(_an_entry_with(HOST_FIELD, [SOME_DEPENDENCY.purpose]),
                 f"TypeError: [{HOST_FIELD}] is list, not text", id="not-text")
])
def test_an_entry_that_cannot_be_read_is_said_by_the_registers_own_field(
        an_entry: dict[str, Any], said: str) -> None:
    # With the type of what failed, since the field alone says nothing of what
    # went wrong, and without what the entry held.
    Scenario() \
        .given(register := TargetServiceRegister(
            _some_registry_settings(),
            transport=httpx2.MockTransport(a_register_answering(_a_listing_of(an_entry)))
        )) \
        .when(attempting(lambda: register.dependencies_of(SOME_SERVICE))) \
        .then(all_of(
            an_error_was_raised(ServiceRegisterUnavailable),
            the_error_mentioned(f"is not a listing: {said}"),
            _its_logged_chain_left_out(SOME_DEPENDENCY.purpose)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("body", "kind"), [
    pytest.param("<html>login</html>", "JSONDecodeError", id="a-page"),
    # Lists inside lists, past what the parser follows, which it says by no `ValueError`.
    pytest.param("[" * 100_000, "RecursionError", id="nested-too-deep-to-parse")
])
def test_a_body_that_is_not_json_is_said_to_be_no_listing(
    body: str, kind: str
) -> None:
    # A login page answered 200. The register was read; what it said is no
    # listing.
    Scenario() \
        .given(register := TargetServiceRegister(
            _some_registry_settings(),
            transport=httpx2.MockTransport(
                lambda dont_care: httpx2.Response(HTTPStatus.OK, text=body)
            )
        )) \
        .when(attempting(on_a_small_stack(lambda: register.dependencies_of(SOME_SERVICE)))) \
        .then(all_of(
            an_error_was_raised(ServiceRegisterUnavailable),
            the_error_mentioned(f"answered no listing: {kind}: ")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("answers", [
    pytest.param(a_register_nothing_reaches(), id="nobody-answers"),
    pytest.param(lambda dont_care: httpx2.Response(HTTPStatus.OK, text="<html>login</html>"),
                 id="a-page"),
    pytest.param(lambda dont_care: httpx2.Response(HTTPStatus.UNAUTHORIZED),
                 id="an-error-status"),
    pytest.param(a_register_answering([]), id="no-listing")
])
def test_no_failure_says_the_password_in_the_register_s_address(answers: Answers) -> None:
    some_password = "kuki-password"

    Scenario() \
        .given(register := TargetServiceRegister(as_handed(TargetServiceRegisterSettings)(
            service_registry_base_url=f"http://bobi:{some_password}@register.invalid",
            service_registry_service_path=SOME_SERVICE_PATH
        ), transport=httpx2.MockTransport(answers))) \
        .when(attempting(lambda: register.dependencies_of(SOME_SERVICE))) \
        .then(all_of(
            an_error_was_raised(ServiceRegisterUnavailable),
            the_error_mentioned("[http://register.invalid/"),
            the_error_left_out(some_password),
            the_logged_error_left_out(some_password)
        ))


@pytest.mark.unit
def test_a_register_that_was_closed_is_asked_nothing_more() -> None:
    # Closed as the process that opened it ends, and its connections with it.
    asked = Mock(wraps=a_register_answering(_a_listing_of()))
    register = TargetServiceRegister(_some_registry_settings(),
                                     transport=httpx2.MockTransport(asked))
    register.close()

    Scenario() \
        .given(register) \
        .when(attempting(lambda: register.dependencies_of(SOME_SERVICE))) \
        .then(lambda dont_care: _nothing_was_asked(asked))


def _nothing_was_asked(register: Mock) -> bool:
    if register.called:
        raise AssertionError(f"Expected the register not to be asked, got [{register.call_args}].")

    return True


def _its_logged_chain_left_out(held: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        logged = "".join(traceback.format_exception(error)) if error is not None else ""

        if held in logged:
            raise AssertionError(f"Expected the logged failure to leave out [{held}], got {logged}")

        return True

    return assertion


@pytest.mark.unit
def test_the_register_carries_where_it_is_and_no_credential() -> None:
    # The settings carry exactly two fields, and the absence is as deliberate as
    # the presence: no credential. A register of what calls what is not secret
    # inside the organisation keeping it, and a field for one here would be a
    # field the read tier could be handed a mutating token in. Read off the
    # declared defaults rather than off a `TargetServiceRegisterSettings()`,
    # which would read the developer's own environment.
    Scenario() \
        .given() \
        .when(lambda: TargetServiceRegisterSettings.model_construct()) \
        .then(
            _it_carries_exactly({
                "service_registry_base_url",
                "service_registry_service_path"
            }),
            _the_path_names_the_service_it_is_asked_about()
        )


@pytest.mark.unit
def test_the_register_is_configured_by_the_variables_a_deployment_sets(
    tmp_path: Path
) -> None:
    # The names a deployment sets them by: one renamed, that deployment
    # silently falls back to its default.
    some_base_url = "http://kuki.invalid:8181"
    some_service_path = "/buki/{service}/calls"
    an_env_file = tmp_path / ".env"
    an_env_file.write_text(f"SERVICE_REGISTRY_BASE_URL={some_base_url}\n"
                           f"SERVICE_REGISTRY_SERVICE_PATH={some_service_path}\n",
                           encoding="utf-8")

    Scenario() \
        .given(an_env_file) \
        .when(lambda: _settings_read_from(an_env_file).model_dump()) \
        .then(the_answer_was(as_handed(TargetServiceRegisterSettings)(
            service_registry_base_url=some_base_url,
            service_registry_service_path=some_service_path
        ).model_dump()))


@pytest.mark.unit
@pytest.mark.parametrize("handed", [
    pytest.param({}, id="left-out"),
    pytest.param({"service_registry_base_url": ""}, id="left-empty")
])
def test_a_register_nobody_said_the_address_of_is_refused(handed: dict[str, str]) -> None:
    # Taken for the demo's, the process would start, and the first incident would
    # be what found out.
    Scenario() \
        .given(handed) \
        .when(attempting(
            lambda: as_handed(TargetServiceRegisterSettings).model_validate(handed)
        )) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("service_registry_base_url")
        ))


@pytest.mark.unit
def test_a_route_of_the_register_s_that_names_anything_else_is_refused_as_it_is_read() -> None:
    # Read as it stands, the first incident would be what found out, by a bare `KeyError`.
    a_route_over_another_name = "/registry/services/{name}"

    Scenario() \
        .given(a_route_over_another_name) \
        .when(attempting(lambda: as_handed(TargetServiceRegisterSettings)(
            service_registry_base_url=SOME_BASE_URL,
            service_registry_service_path=a_route_over_another_name
        ))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("service_registry_service_path"),
            the_error_mentioned("{service}")
        ))


@pytest.mark.unit
def test_a_register_said_only_the_address_of_is_asked_by_the_demos_route() -> None:
    # Spelled out, because a default derived from the declaration would agree
    # with it whatever it said.
    the_demos_route = "/registry/services/{service}"

    Scenario() \
        .when(lambda: as_handed(TargetServiceRegisterSettings)(
            service_registry_base_url=SOME_BASE_URL
        ).service_registry_service_path) \
        .then(the_answer_was(the_demos_route))


def _some_registry_settings() -> TargetServiceRegisterSettings:
    return as_handed(TargetServiceRegisterSettings)(service_registry_base_url=SOME_BASE_URL,
                                                    service_registry_service_path=SOME_SERVICE_PATH)


def _it_carries_exactly(field_names: set[str]) -> Assertion[TargetServiceRegisterSettings]:
    def assertion(settings: TargetServiceRegisterSettings) -> bool:
        carried = set(type(settings).model_fields)

        if carried != field_names:
            raise AssertionError(
                f"Expected the settings to carry exactly {sorted(field_names)}, and "
                f"they carry {sorted(carried)}."
            )

        return True

    return assertion


def _the_path_names_the_service_it_is_asked_about(
) -> Assertion[TargetServiceRegisterSettings]:
    """That the configured path has somewhere to put a service name.

    A path with no placeholder formats to itself, which is deliberate - a
    register with one route stays configurable - but the deployment default is
    the demo's, and that one is per service. A default that quietly asked the
    same URL for every service would have every incident read one service's
    dependencies.
    """
    def assertion(settings: TargetServiceRegisterSettings) -> bool:
        if "{service}" not in settings.service_registry_service_path:
            raise AssertionError(
                f"The configured register path "
                f"[{settings.service_registry_service_path}] names no service, "
                f"so every service would be looked up at the same URL."
            )

        return True

    return assertion


def _the_url_asked_for(register: Mock, expected: str) -> Assertion[Any]:
    def assertion(dont_care: Any) -> bool:
        asked = str(register.call_args.args[0].url) if register.call_args else None

        if asked != expected:
            raise AssertionError(
                f"Expected the register to be asked for [{expected}], and it "
                f"was asked for [{asked}]."
            )

        return True

    return assertion


def _settings_read_from(env_file: Path) -> TargetServiceRegisterSettings:
    """The register's settings as read from `env_file` alone - everything else
    inherited, and nothing from the environment the suite runs in."""
    class ReadFromThatFile(TargetServiceRegisterSettings):
        model_config = SettingsConfigDict(env_file=env_file)

        @classmethod
        @override
        def settings_customise_sources(cls,
                                       settings_cls: type[BaseSettings],
                                       init_settings: PydanticBaseSettingsSource,
                                       env_settings: PydanticBaseSettingsSource,
                                       dotenv_settings: PydanticBaseSettingsSource,
                                       file_secret_settings: PydanticBaseSettingsSource
                                       ) -> tuple[PydanticBaseSettingsSource, ...]:
            """What is handed over and what the file says, and never the
            process's own environment, which would outrank the file."""
            return init_settings, dotenv_settings

    return ReadFromThatFile()
