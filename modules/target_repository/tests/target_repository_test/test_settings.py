"""The repositories a deployment declares, one entry for each service.

The variable a deployment sets is the claim: the class and the package it is
declared in may be named anything, and a renamed variable is a deployment that
will not start. What the declaration refuses, it refuses as a process starts: read
instead, each would have Argus read the wrong code or none, and nothing would say
so.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import override

import pytest
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict
from target_repository import (
    DeclaredRepository,
    RepositorySettings,
    SuiteNaming,
    TargetRepository,
)

# The environment variable the repositories are declared in - spelled out rather
# than imported, because the name a deployment's `.env` holds is the claim.
THE_DECLARATION = "TARGET_REPOSITORIES"

# One entry as a deployment writes it, key by key.
SOME_SERVICE = "payments-api"
SOME_REPOSITORY = "some-owner/payments"
SOME_BRANCH = "release"
SOME_DIRECTORIES = ("src/payments", "deploy")
SOME_TEST_FILES = ("check_*.py",)
SOME_ENTRY: dict[str, object] = {
    "service": SOME_SERVICE,
    "repository": SOME_REPOSITORY,
    "deployed_branch": SOME_BRANCH,
    "source_paths": list(SOME_DIRECTORIES),
    "test_files": list(SOME_TEST_FILES)
}

# A second service, for the cases about two of them.
ANOTHER_SERVICE = "checkout"
ANOTHER_REPOSITORY = "some-owner/checkout"
OTHER_DIRECTORIES = ("src/checkout",)


@pytest.mark.unit
def test_a_service_is_held_in_the_repository_its_entry_declares(tmp_path: Path) -> None:
    an_env_file = _an_env_file(tmp_path, [SOME_ENTRY])

    Scenario() \
        .given(an_env_file) \
        .when(lambda: _settings_read_from(an_env_file).of(SOME_SERVICE)) \
        .then(the_answer_was(TargetRepository(name=SOME_REPOSITORY,
                                              deployed_branch=SOME_BRANCH,
                                              source_paths=SOME_DIRECTORIES,
                                              suite_naming=SuiteNaming(SOME_TEST_FILES))))


@pytest.mark.unit
def test_a_service_with_no_entry_is_held_in_none() -> None:
    # Answered and not raised, and never with the only repository there is: an
    # incident on a service nobody declared would be looked into in another's code.
    some_settings = _declaring(_an_entry(service=SOME_SERVICE))

    Scenario() \
        .given(some_settings) \
        .when(lambda: some_settings.of(ANOTHER_SERVICE)) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_two_services_in_two_repositories_are_each_held_in_their_own() -> None:
    some_settings = _declaring(
        _an_entry(service=SOME_SERVICE, repository=SOME_REPOSITORY),
        _an_entry(service=ANOTHER_SERVICE, repository=ANOTHER_REPOSITORY)
    )

    Scenario() \
        .given(some_settings) \
        .when(lambda: [_the_name_of(some_settings.of(service))
                       for service in (SOME_SERVICE, ANOTHER_SERVICE)]) \
        .then(the_answer_was([SOME_REPOSITORY, ANOTHER_REPOSITORY]))


@pytest.mark.unit
def test_two_services_in_directories_of_one_repository_are_two_that_are_read() -> None:
    # Each is an index of its own, so each is gone over.
    some_settings = _declaring(
        _an_entry(service=SOME_SERVICE, source_paths=SOME_DIRECTORIES),
        _an_entry(service=ANOTHER_SERVICE, source_paths=OTHER_DIRECTORIES)
    )

    Scenario() \
        .given(some_settings) \
        .when(lambda: [repository.source_paths for repository in some_settings.repositories]) \
        .then(the_answer_was([SOME_DIRECTORIES, OTHER_DIRECTORIES]))


@pytest.mark.unit
def test_two_services_read_in_the_same_directories_are_one_that_is_read() -> None:
    # One index serves both, and gone over twice it would be built for nobody.
    some_settings = _declaring(_an_entry(service=SOME_SERVICE),
                               _an_entry(service=ANOTHER_SERVICE))

    Scenario() \
        .given(some_settings) \
        .when(lambda: len(some_settings.repositories)) \
        .then(the_answer_was(1))


@pytest.mark.unit
def test_a_deployment_that_declares_none_has_none(tmp_path: Path) -> None:
    an_env_file = _an_env_file(tmp_path, [])

    Scenario() \
        .given(an_env_file) \
        .when(lambda: _settings_read_from(an_env_file).repositories) \
        .then(the_answer_was(()))


@pytest.mark.unit
def test_a_deployment_that_does_not_say_is_refused(tmp_path: Path) -> None:
    # Declaring none is said with an empty list. Taken for that, a deployment that
    # set only the variables this took the place of would start knowing no
    # repository, and look for no fix.
    an_env_file = tmp_path / ".env"
    an_env_file.write_text("", encoding="utf-8")

    Scenario() \
        .given(an_env_file) \
        .when(attempting(lambda: _settings_read_from(an_env_file))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(THE_DECLARATION.lower())
        ))


@pytest.mark.unit
@pytest.mark.parametrize("key", sorted(SOME_ENTRY))
def test_an_entry_that_leaves_a_key_out_is_refused(tmp_path: Path, key: str) -> None:
    an_entry_without_it = {name: held for name, held in SOME_ENTRY.items() if name != key}
    an_env_file = _an_env_file(tmp_path, [an_entry_without_it])

    Scenario() \
        .given(an_env_file) \
        .when(attempting(lambda: _settings_read_from(an_env_file))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(key)
        ))


@pytest.mark.unit
def test_an_entry_with_a_key_nobody_reads_is_refused(tmp_path: Path) -> None:
    # Beside every key that is read, so nothing else is wrong with it: ignored, it
    # would be something a deployment asked for and never got.
    a_key_nobody_reads = "source_path"
    an_env_file = _an_env_file(tmp_path, [{**SOME_ENTRY, a_key_nobody_reads: "src"}])

    Scenario() \
        .given(an_env_file) \
        .when(attempting(lambda: _settings_read_from(an_env_file))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(a_key_nobody_reads)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("key", ["service", "repository", "deployed_branch"])
@pytest.mark.parametrize("held", ["", "  ", " with-a-space-before", "with-a-space-after "],
                         ids=["empty", "blank", "a-space-before", "a-space-after"])
def test_a_name_that_would_match_nothing_is_refused(tmp_path: Path, key: str, held: str) -> None:
    an_env_file = _an_env_file(tmp_path, [{**SOME_ENTRY, key: held}])

    Scenario() \
        .given(an_env_file) \
        .when(attempting(lambda: _settings_read_from(an_env_file))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(key)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("key", "names_nothing"), [
    ("source_paths", "/src"),
    ("test_files", "checks\\*.py")
])
def test_a_directory_or_a_pattern_that_names_nothing_is_refused_as_a_process_starts(
    tmp_path: Path, key: str, names_nothing: str
) -> None:
    # Which ones name nothing is each rule's own to say. What is held here is when:
    # refused as the repository is first asked for, it would be in an incident.
    an_env_file = _an_env_file(tmp_path, [{**SOME_ENTRY, key: [names_nothing]}])

    Scenario() \
        .given(an_env_file) \
        .when(attempting(lambda: _settings_read_from(an_env_file))) \
        .then(an_error_was_raised(ValidationError))


@pytest.mark.unit
def test_a_service_declared_twice_is_refused() -> None:
    Scenario() \
        .when(attempting(lambda: _declaring(
            _an_entry(service=SOME_SERVICE, repository=SOME_REPOSITORY),
            _an_entry(service=SOME_SERVICE, repository=ANOTHER_REPOSITORY)
        ))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(SOME_SERVICE)
        ))


@pytest.mark.unit
def test_a_repository_declared_on_two_branches_is_refused() -> None:
    # What commit a repository is at is kept once, so an index of each branch would
    # be brought to the other's commit.
    another_branch = "main"

    Scenario() \
        .when(attempting(lambda: _declaring(
            _an_entry(service=SOME_SERVICE, deployed_branch=SOME_BRANCH),
            _an_entry(service=ANOTHER_SERVICE, deployed_branch=another_branch)
        ))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(SOME_BRANCH),
            the_error_mentioned(another_branch)
        ))


@pytest.mark.unit
def test_a_repository_declared_under_two_spellings_is_refused() -> None:
    # One repository to its host, which compares no case, and two to whoever keeps
    # what commit it is at by its name: a push would bring one of them up to date.
    the_same_in_another_case = SOME_REPOSITORY.upper()

    Scenario() \
        .when(attempting(lambda: _declaring(
            _an_entry(service=SOME_SERVICE, repository=SOME_REPOSITORY),
            _an_entry(service=ANOTHER_SERVICE, repository=the_same_in_another_case)
        ))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(the_same_in_another_case)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("retired", ["DEPLOYED_BRANCH", "SERVICE_SOURCE_PATHS"])
@pytest.mark.parametrize("held", ["some-value", ""], ids=["set", "set-to-nothing"])
def test_a_variable_the_declaration_took_the_place_of_is_refused(
    tmp_path: Path, retired: str, held: str
) -> None:
    # Beside a declaration that is right, because that is where it would go unseen:
    # whoever set it would go on thinking it is what is read.
    an_env_file = _an_env_file(tmp_path, [SOME_ENTRY], f"{retired}={held}")

    Scenario() \
        .given(an_env_file) \
        .when(attempting(lambda: _settings_read_from(an_env_file))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(retired),
            the_error_mentioned(THE_DECLARATION)
        ))


def _an_entry(service: str = SOME_SERVICE,
              repository: str = SOME_REPOSITORY,
              deployed_branch: str = SOME_BRANCH,
              source_paths: tuple[str, ...] = SOME_DIRECTORIES) -> DeclaredRepository:
    return DeclaredRepository(service=service,
                              repository=repository,
                              deployed_branch=deployed_branch,
                              source_paths=source_paths,
                              test_files=SOME_TEST_FILES)


def _declaring(*entries: DeclaredRepository) -> RepositorySettings:
    return as_handed(RepositorySettings)(target_repositories=entries)


def _the_name_of(repository: TargetRepository | None) -> str | None:
    return repository.name if repository is not None else None


def _an_env_file(tmp_path: Path, entries: list[dict[str, object]], *beside: str) -> Path:
    """A deployment's `.env`, declaring `entries` as one writes them: a JSON list on
    one line, with any other lines beside it."""
    an_env_file = tmp_path / ".env"
    an_env_file.write_text("\n".join([f"{THE_DECLARATION}={json.dumps(entries)}", *beside, ""]),
                           encoding="utf-8")

    return an_env_file


def _settings_read_from(env_file: Path) -> RepositorySettings:
    """The declaration as read from `env_file` alone - every validator inherited, and
    nothing from the environment the suite runs in."""
    class ReadFromThatFile(RepositorySettings):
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
            process's own environment - which may declare repositories of its own,
            and would outrank the file."""
            return init_settings, dotenv_settings

    return ReadFromThatFile()
