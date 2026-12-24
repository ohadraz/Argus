"""The Target Service's repository as a deployment names it.

The variable a deployment sets is the claim: the class and the package it is
declared in may be named anything, and a renamed variable is a deployment that
silently reads the default.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from argus_testkit import Scenario, as_handed, the_answer_was
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict
from target_repository import RepositorySettings, SuiteNaming, TargetRepository

# The environment variable the service's source paths are read from - spelled
# out rather than imported, because the name a deployment's `.env` holds is the
# claim.
THE_SOURCE_PATHS = "SERVICE_SOURCE_PATHS"


@pytest.mark.unit
def test_an_environment_naming_the_service_source_paths_is_read(tmp_path: Path) -> None:
    some_paths = "src/io_shop,deploy"
    an_env_file = tmp_path / ".env"
    an_env_file.write_text(f"{THE_SOURCE_PATHS}={some_paths}\n", encoding="utf-8")

    Scenario() \
        .given(an_env_file) \
        .when(lambda: _settings_read_from(an_env_file).service_source_paths) \
        .then(the_answer_was(some_paths))


@pytest.mark.unit
def test_the_repository_is_the_one_the_settings_describe_under_the_name_it_is_given() -> None:
    # The scope as it was written, spaces and order included: the index's
    # collection is named from it, and a scope changed on the way is a whole
    # index built again.
    some_name = "some-owner/some-repository"
    some_branch = "some-branch"
    some_paths = "src/io_shop, deploy"
    some_naming = SuiteNaming(("check_*.py",))
    some_settings = as_handed(RepositorySettings)(deployed_branch=some_branch,
                                                  service_source_paths=some_paths)

    Scenario() \
        .given(some_settings) \
        .when(lambda: some_settings.the_repository(name=some_name, suite_naming=some_naming)) \
        .then(the_answer_was(TargetRepository(name=some_name,
                                              deployed_branch=some_branch,
                                              source_paths=some_paths,
                                              suite_naming=some_naming)))


def _settings_read_from(env_file: Path) -> RepositorySettings:
    """The repository's settings as read from `env_file` alone - every validator
    inherited, and nothing from the environment the suite runs in."""
    class ReadFromThatFile(RepositorySettings):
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
            process's own environment - which on a CI runner already names a
            repository, an API and more of its own, and would outrank the file."""
            return init_settings, dotenv_settings

    return ReadFromThatFile()
