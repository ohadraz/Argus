"""How each service is deployed, as a deployment of Argus declares it.

The variable a deployment sets is the claim, and what the declaration refuses it
refuses as a process starts: found out later, it would be found out by a change made to
the wrong deployment, or to more of one than somebody allowed.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from deployment_platform import DeployedServiceSettings
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

# The environment variable the services are declared in - spelled out rather than
# imported, because the name a deployment's `.env` holds is the claim.
THE_DECLARATION = "DEPLOYED_SERVICES"

# The most replicas Argus may ask for where nothing is declared.
THE_MOST_UNLESS_DECLARED = 12

SOME_SERVICE = "checkout"
ANOTHER_SERVICE = "payments"
SOME_LIMIT = 40


@pytest.mark.unit
def test_a_service_may_be_taken_as_far_as_its_entry_says(tmp_path: Path) -> None:
    an_env_file = _an_env_file(tmp_path, [{"service": SOME_SERVICE, "most_replicas": SOME_LIMIT}])

    Scenario() \
        .given(an_env_file) \
        .when(lambda: _settings_read_from(an_env_file).of(SOME_SERVICE).most_replicas) \
        .then(the_answer_was(SOME_LIMIT))


@pytest.mark.unit
@pytest.mark.parametrize("beside", [
    pytest.param([], id="nothing-declared"),
    pytest.param([{"service": ANOTHER_SERVICE, "most_replicas": SOME_LIMIT}],
                 id="another-service-declared"),
    pytest.param([{"service": SOME_SERVICE}], id="an-entry-that-says-nothing")
])
def test_a_service_nothing_is_said_of_may_be_taken_as_far_as_any(
    tmp_path: Path, beside: list[dict[str, object]]
) -> None:
    an_env_file = _an_env_file(tmp_path, beside)

    Scenario() \
        .given(an_env_file) \
        .when(lambda: _settings_read_from(an_env_file).of(SOME_SERVICE).most_replicas) \
        .then(the_answer_was(THE_MOST_UNLESS_DECLARED))


@pytest.mark.unit
def test_a_deployment_that_declares_no_service_starts(tmp_path: Path) -> None:
    an_env_file = tmp_path / ".env"
    an_env_file.write_text("", encoding="utf-8")

    Scenario() \
        .given(an_env_file) \
        .when(lambda: _settings_read_from(an_env_file).of(SOME_SERVICE).most_replicas) \
        .then(the_answer_was(THE_MOST_UNLESS_DECLARED))


@pytest.mark.unit
def test_an_entry_with_a_key_nobody_reads_is_refused(tmp_path: Path) -> None:
    # Ignored, it would be a limit somebody set and Argus never kept.
    a_key_nobody_reads = "max_replicas"
    an_env_file = _an_env_file(tmp_path, [{"service": SOME_SERVICE, a_key_nobody_reads: 4}])

    Scenario() \
        .given(an_env_file) \
        .when(attempting(lambda: _settings_read_from(an_env_file))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(a_key_nobody_reads)
        ))


@pytest.mark.unit
def test_an_entry_that_names_no_service_is_refused(tmp_path: Path) -> None:
    an_env_file = _an_env_file(tmp_path, [{"most_replicas": SOME_LIMIT}])

    Scenario() \
        .given(an_env_file) \
        .when(attempting(lambda: _settings_read_from(an_env_file))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("service")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("key", ["service"])
@pytest.mark.parametrize("held", ["", "  ", " with-a-space-before", "with-a-space-after "],
                         ids=["empty", "blank", "a-space-before", "a-space-after"])
def test_a_name_that_would_match_nothing_is_refused(tmp_path: Path, key: str, held: str) -> None:
    an_env_file = _an_env_file(tmp_path, [{"service": SOME_SERVICE, key: held}])

    Scenario() \
        .given(an_env_file) \
        .when(attempting(lambda: _settings_read_from(an_env_file))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(key)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("no_limit", [0, -1])
def test_a_limit_no_deployment_could_run_under_is_refused(tmp_path: Path, no_limit: int) -> None:
    an_env_file = _an_env_file(tmp_path, [{"service": SOME_SERVICE, "most_replicas": no_limit}])

    Scenario() \
        .given(an_env_file) \
        .when(attempting(lambda: _settings_read_from(an_env_file))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("most_replicas")
        ))


@pytest.mark.unit
def test_a_service_declared_twice_is_refused(tmp_path: Path) -> None:
    # Which of the two limits holds is nobody's to guess.
    an_env_file = _an_env_file(tmp_path, [{"service": SOME_SERVICE, "most_replicas": SOME_LIMIT},
                                          {"service": SOME_SERVICE}])

    Scenario() \
        .given(an_env_file) \
        .when(attempting(lambda: _settings_read_from(an_env_file))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(f"[{SOME_SERVICE}] is declared twice")
        ))


def _an_env_file(tmp_path: Path, entries: list[dict[str, object]]) -> Path:
    """A deployment's `.env`, declaring `entries` as one writes them: a JSON list on
    one line."""
    an_env_file = tmp_path / ".env"
    an_env_file.write_text(f"{THE_DECLARATION}={json.dumps(entries)}\n", encoding="utf-8")

    return an_env_file


def _settings_read_from(env_file: Path) -> DeployedServiceSettings:
    """The declaration as read from `env_file` alone - every validator inherited, and
    nothing from the environment the suite runs in."""
    class ReadFromThatFile(DeployedServiceSettings):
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
