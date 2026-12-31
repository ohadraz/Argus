"""What GitHub's settings refuse to start on - the name a service's source paths once
went by, and two credentials at once - and what they do not. And which hosts keep the
repositories the API they name answers for.

The name is spelled in GitHub's namespace, so GitHub's settings refuse it. Read from a
`.env` written for the case, because a name in a deployment's file is the claim.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
    the_logged_error_left_out,
)
from code_host.github import GitHubReadSettings, GitHubSettings
from code_host.github.settings import the_hosts_served
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from code_host_test.framework.settings import some_settings

# The environment variable a service's source paths were once read from, and the
# one whose entries say them now - spelled out rather than imported, because the
# names a deployment's `.env` holds are the claim.
THE_RETIRED_NAME = "GITHUB_SOURCE_PATHS"
WHERE_THEY_ARE_SAID_NOW = "TARGET_REPOSITORIES"

EACH_TIERS_SETTINGS = [pytest.param(GitHubReadSettings, id="read"),
                       pytest.param(GitHubSettings, id="write")]


@pytest.mark.unit
@pytest.mark.parametrize("held", [pytest.param("src", id="some-paths"),
                                  pytest.param("", id="empty")])
@pytest.mark.parametrize("reading", EACH_TIERS_SETTINGS)
def test_an_environment_still_naming_the_retired_source_paths_is_refused(
    tmp_path: Path, held: str, reading: type[GitHubReadSettings | GitHubSettings]
) -> None:
    # A name nothing declares is ignored, so whoever set it would go on thinking it
    # narrows what is read. Refused at the start instead, naming where that is said;
    # empty too, since it still says the deployment meant to set this.
    an_env_file = tmp_path / ".env"
    an_env_file.write_text(f"{THE_RETIRED_NAME}={held}\n", encoding="utf-8")

    Scenario() \
        .given(an_env_file) \
        .when(attempting(lambda: _settings_read_from(reading, an_env_file))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(WHERE_THEY_ARE_SAID_NOW)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("reading", EACH_TIERS_SETTINGS)
def test_an_environment_naming_a_repository_in_github_s_own_variable_starts(
    tmp_path: Path, reading: type[GitHubReadSettings | GitHubSettings]
) -> None:
    # No longer read, and not refused as the source paths are: GitHub Actions sets
    # it on every runner, to the repository whose workflow is running.
    some_api = "https://github.some-company.example/api/v3"
    an_env_file = tmp_path / ".env"
    an_env_file.write_text(f"GITHUB_REPOSITORY=some-owner/some-repository\n"
                           f"GITHUB_API_URL={some_api}\n", encoding="utf-8")

    Scenario() \
        .given(an_env_file) \
        .when(lambda: _settings_read_from(reading, an_env_file).github_api_url) \
        .then(the_answer_was(some_api))


@pytest.mark.unit
@pytest.mark.parametrize("signed_in_as", ["bobi:kuki-password", "kuki-password"],
                         ids=["a-user-and-a-password", "a-user-alone"])
@pytest.mark.parametrize(("reading", "token_in"), [
    pytest.param(GitHubReadSettings, "GITHUB_READ_TOKEN", id="read"),
    pytest.param(GitHubSettings, "GITHUB_TOKEN", id="write")
])
def test_a_password_in_github_s_address_beside_a_token_is_refused(
    tmp_path: Path, reading: type[GitHubReadSettings | GitHubSettings], token_in: str,
    signed_in_as: str
) -> None:
    # The password would be sent and the token never, and GitHub's refusal reads as a
    # token that is wrong. Said by the two settings, and by nothing they hold.
    some_token = "ghp_kuki-token"
    an_env_file = tmp_path / ".env"
    an_env_file.write_text(f"GITHUB_API_URL=https://{signed_in_as}@github.invalid\n"
                           f"{token_in}={some_token}\n", encoding="utf-8")

    Scenario() \
        .given(an_env_file) \
        .when(attempting(lambda: _settings_read_from(reading, an_env_file))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("GITHUB_API_URL"),
            the_error_mentioned(token_in),
            the_logged_error_left_out("kuki-password"),
            the_logged_error_left_out(some_token)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("reading", EACH_TIERS_SETTINGS)
def test_a_password_in_github_s_address_with_no_token_is_taken(
    tmp_path: Path, reading: type[GitHubReadSettings | GitHubSettings]
) -> None:
    some_api = "https://bobi:kuki-password@github.invalid"
    an_env_file = tmp_path / ".env"
    an_env_file.write_text(f"GITHUB_API_URL={some_api}\n", encoding="utf-8")

    Scenario() \
        .given(an_env_file) \
        .when(lambda: _settings_read_from(reading, an_env_file).github_api_url) \
        .then(the_answer_was(some_api))


@pytest.mark.unit
@pytest.mark.parametrize(("api", "its_own_host"), [
    pytest.param("https://github.some-company.example/api/v3", "github.some-company.example",
                 id="under a path of the host it serves"),
    pytest.param("https://GitHub.some-company.example:8443/api/v3/",
                 "github.some-company.example", id="on a port, in capitals"),
    pytest.param("https://api.some-company.example/api/v3", "api.some-company.example",
                 id="under a path of a host that is itself named api"),
    pytest.param("https://api.some-company.ghe.example", "some-company.ghe.example",
                 id="before the host it serves"),
    pytest.param("https://api.some-company.ghe.example/", "some-company.ghe.example",
                 id="before the host it serves, ending in a slash")
])
def test_the_hosts_served_are_github_s_own_and_the_one_its_api_answers_for(
    api: str, its_own_host: str
) -> None:
    Scenario() \
        .given(settings := some_settings(api_url=api)) \
        .when(lambda: the_hosts_served(settings)) \
        .then(the_answer_was(frozenset({"github.com", "ssh.github.com", its_own_host})))


@pytest.mark.unit
@pytest.mark.parametrize("api", ["https://api.github.com", "https://api.github.com/"],
                         ids=["as it is by default", "ending in a slash"])
def test_the_hosts_served_where_the_api_is_github_s_own_are_github_s_alone(api: str) -> None:
    Scenario() \
        .given(settings := some_settings(api_url=api)) \
        .when(lambda: the_hosts_served(settings)) \
        .then(the_answer_was(frozenset({"github.com", "ssh.github.com"})))


def _settings_read_from(reading: type[GitHubReadSettings | GitHubSettings],
                        env_file: Path) -> GitHubReadSettings | GitHubSettings:
    """One tier's settings as read from `env_file` alone - every validator the
    tier has, and nothing from the environment the suite runs in."""
    from_that_file = type("ReadFromThatFile", (reading,), {
        "model_config": SettingsConfigDict(env_file=env_file),
        "settings_customise_sources": classmethod(_the_file_alone)
    })
    read: GitHubReadSettings | GitHubSettings = from_that_file()

    return read


def _the_file_alone(cls: type[BaseSettings],
                    settings_cls: type[BaseSettings],
                    init_settings: PydanticBaseSettingsSource,
                    env_settings: PydanticBaseSettingsSource,
                    dotenv_settings: PydanticBaseSettingsSource,
                    file_secret_settings: PydanticBaseSettingsSource
                    ) -> tuple[PydanticBaseSettingsSource, ...]:
    """What is handed over and what the file says, and never the process's own
    environment - which on a CI runner already names a repository, an API and
    more of its own, and would outrank the file."""
    return init_settings, dotenv_settings
