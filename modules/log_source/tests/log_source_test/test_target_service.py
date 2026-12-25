"""The service's logs, as the demo Target Service serves them.

What the adapter decides is where it asks and what it does with an answer that
is not one. The address is the deployment's and the route the service's, and a
service answering an error must arrive as a failure - never as a service that
wrote nothing, which a window over it would read as a quiet incident.
"""

from __future__ import annotations

from http import HTTPStatus
from pathlib import Path
from typing import Any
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
    the_answer_was,
    the_error_mentioned,
)
from log_source import LogSourceUnavailable
from log_source.target_service import LOGS_PATH, TargetServiceLogSettings, target_service_logs
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from log_source_test.framework.target_service_world import (
    a_service_answering,
    a_service_holding,
)

SOME_ADDRESS = "http://target.invalid"
# An IPv6 host left unclosed: what the client refuses as no URL at all.
AN_ADDRESS_THAT_IS_NO_URL = "http://[::1"
SOME_LINES = ("2026-11-25T09:00:00Z INFO GET /account 200",
              "2026-11-25T09:00:01Z ERROR GET /account 500")


@pytest.mark.unit
def test_the_logs_are_asked_for_at_the_address_the_deployment_configured() -> None:
    Scenario() \
        .given(get := Mock(wraps=a_service_holding(SOME_LINES))) \
        .given(fetch := target_service_logs(_some_settings(SOME_ADDRESS), get=get)) \
        .when(lambda: fetch()) \
        .then(_the_url_asked_for(get, f"{SOME_ADDRESS}{LOGS_PATH}"))


@pytest.mark.unit
@pytest.mark.parametrize("an_error_status", [
    pytest.param(HTTPStatus.NOT_FOUND, id="404"),
    pytest.param(HTTPStatus.INTERNAL_SERVER_ERROR, id="500"),
    pytest.param(HTTPStatus.SERVICE_UNAVAILABLE, id="503")
])
def test_a_service_answering_an_error_status_is_unavailable_not_an_empty_log(
    an_error_status: HTTPStatus
) -> None:
    # "Could not ask" must never arrive as "it wrote nothing": a window cut out
    # of an empty log is a quiet minute, and a quiet minute is evidence. The
    # body is the lines, so only the status can be what refuses them.
    Scenario() \
        .given(fetch := target_service_logs(
            _some_settings(), get=a_service_answering(list(SOME_LINES), an_error_status)
        )) \
        .when(attempting(lambda: fetch())) \
        .then(an_error_was_raised(LogSourceUnavailable))


@pytest.mark.unit
def test_an_address_that_is_no_url_is_unavailable() -> None:
    # A deployment's typo, refused by the client before anything is asked - and
    # still a failure to get the lines, so still the port's.
    Scenario() \
        .given(fetch := target_service_logs(_some_settings(AN_ADDRESS_THAT_IS_NO_URL))) \
        .when(attempting(lambda: fetch())) \
        .then(an_error_was_raised(LogSourceUnavailable))


@pytest.mark.unit
@pytest.mark.parametrize("some_body", [
    pytest.param({"lines": list(SOME_LINES)}, id="an-object"),
    pytest.param([len(SOME_LINES), len(SOME_LINES[0])], id="a-list-of-numbers")
])
def test_a_body_that_is_not_a_list_of_lines_is_unavailable_not_lines(some_body: object) -> None:
    # The port promises lines or a failure. A body of any other shape, handed
    # on, would be taken for the lines the service wrote.
    Scenario() \
        .given(fetch := target_service_logs(_some_settings(),
                                            get=a_service_answering(some_body))) \
        .when(attempting(lambda: fetch())) \
        .then(an_error_was_raised(LogSourceUnavailable))


@pytest.mark.unit
def test_a_body_that_is_not_json_is_said_to_be_no_list_of_lines() -> None:
    # A login page answered 200. The service was reached; what it said is no
    # lines.
    Scenario() \
        .given(fetch := target_service_logs(
            _some_settings(),
            get=lambda url, **dont_care: httpx2.Response(
                HTTPStatus.OK, text="<html>login</html>", request=httpx2.Request("GET", url)
            )
        )) \
        .when(attempting(lambda: fetch())) \
        .then(all_of(
            an_error_was_raised(LogSourceUnavailable),
            the_error_mentioned("are not a list of lines: JSONDecodeError: ")
        ))


@pytest.mark.unit
def test_the_service_is_configured_by_the_variable_a_deployment_sets(
    tmp_path: Path
) -> None:
    # The name a deployment sets it by: renamed, that deployment silently
    # falls back to the default.
    some_url = "http://kuki.invalid:8181"
    an_env_file = tmp_path / ".env"
    an_env_file.write_text(f"TARGET_SERVICE_URL={some_url}\n", encoding="utf-8")

    Scenario() \
        .given(an_env_file) \
        .when(lambda: _settings_read_from(an_env_file).model_dump()) \
        .then(the_answer_was(as_handed(TargetServiceLogSettings)(target_service_url=some_url).model_dump()))


@pytest.mark.unit
def test_an_unconfigured_service_is_the_demos() -> None:
    # Spelled out, because a default derived from the declaration would agree
    # with it whatever it said. Read off the declared default rather than off
    # a `TargetServiceLogSettings()`, which would read the developer's own
    # environment.
    the_demos_service = "http://localhost:8080"

    Scenario() \
        .when(lambda: TargetServiceLogSettings.model_construct().model_dump()) \
        .then(the_answer_was({"target_service_url": the_demos_service}))


def _some_settings(address: str = SOME_ADDRESS) -> TargetServiceLogSettings:
    return as_handed(TargetServiceLogSettings)(target_service_url=address)


def _the_url_asked_for(get: Mock, expected: str) -> Assertion[Any]:
    def assertion(dont_care: Any) -> bool:
        asked = get.call_args.args[0] if get.call_args.args else None

        if asked != expected:
            raise AssertionError(
                f"Expected the service to be asked for [{expected}], and it was "
                f"asked for [{asked}]."
            )

        return True

    return assertion


def _settings_read_from(env_file: Path) -> TargetServiceLogSettings:
    """The log source's settings as read from `env_file` alone - everything else
    inherited, and nothing from the environment the suite runs in."""
    class ReadFromThatFile(TargetServiceLogSettings):
        model_config = SettingsConfigDict(env_file=env_file)

        @classmethod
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
