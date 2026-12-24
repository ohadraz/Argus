"""One repository as Argus reads it, and what a caller that needs one is told where
there is none.

A directory is a name somebody wrote by hand, and one no file could be in is matched
by nothing: the service it was meant to name would never be read, and an empty
answer is all anybody would see.
"""

from __future__ import annotations

from unittest.mock import Mock, create_autospec

import pytest
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from target_repository import (
    NoRepositoryDeclared,
    RepositoryOf,
    SuiteNaming,
    TargetRepository,
    the_repository_holding,
)

SOME_SERVICE = "payments-api"
SOME_DIRECTORY = "src/payments"

# Where a person corrects it, named as they would look for it.
THE_DECLARATION = "TARGET_REPOSITORIES"


@pytest.mark.unit
@pytest.mark.parametrize("names_nothing", [
    "",
    "  ",
    "/",
    "/src",
    "./src",
    "../src",
    "src//payments",
    " src",
    "src ",
    "src\\payments",
    "src/*",
    "services/pay?"
], ids=["empty", "blank", "the-root", "from-the-root", "from-here", "from-above",
        "a-part-left-empty", "a-space-before", "a-space-after", "a-backslash",
        "any-directory", "any-letter"])
def test_a_directory_no_file_could_be_in_is_refused(names_nothing: str) -> None:
    # Beside one that names a directory, because that is where it would go unseen:
    # the service would be read in the other alone.
    Scenario() \
        .when(
            attempting(lambda: _a_repository_read_in(SOME_DIRECTORY, names_nothing))
        ) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(f"[{names_nothing}]")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("directory", ["src/payments/", "app/[slug]", ".github"],
                         ids=["a-slash-at-its-end", "a-name-in-brackets", "a-name-with-a-dot"])
def test_a_directory_spelled_as_one_may_be_is_kept_as_it_was_written(directory: str) -> None:
    Scenario() \
        .when(
            lambda: _a_repository_read_in(directory).source_paths
        ) \
        .then(
            the_answer_was((directory,))
        )


@pytest.mark.unit
def test_a_caller_that_needs_the_repository_of_a_service_is_handed_it() -> None:
    the_repository = _a_repository_read_in(SOME_DIRECTORY)

    Scenario() \
        .given(
            repository_of := _answering(the_repository)
        ) \
        .when(
            lambda: the_repository_holding(SOME_SERVICE, repository_of)
        ) \
        .then(all_of(
            the_answer_was(the_repository),
            lambda _: _it_was_asked_of(repository_of, SOME_SERVICE)
        ))


@pytest.mark.unit
def test_a_caller_that_needs_the_repository_of_a_service_with_none_is_told_what_to_correct(
) -> None:
    Scenario() \
        .given(
            repository_of := _answering(None)
        ) \
        .when(
            attempting(lambda: the_repository_holding(SOME_SERVICE, repository_of))
        ) \
        .then(all_of(
            an_error_was_raised(NoRepositoryDeclared),
            the_error_mentioned(SOME_SERVICE),
            the_error_mentioned(THE_DECLARATION)
        ))


def _a_repository_read_in(*directories: str) -> TargetRepository:
    return TargetRepository(name="dont-care/repository",
                            deployed_branch="dont-care-branch",
                            source_paths=directories,
                            suite_naming=SuiteNaming(("dont_care_*.py",)))


def _answering(repository: TargetRepository | None) -> Mock:
    """The question of which repository holds a service, answered the same for any."""
    repository_of: Mock = create_autospec(RepositoryOf, instance=True, return_value=repository)

    return repository_of


def _it_was_asked_of(repository_of: Mock, service: str) -> bool:
    asked = [each.args for each in repository_of.call_args_list]

    if asked != [(service,)]:
        raise AssertionError(f"Expected one repository asked for, [{service}]'s, and those "
                             f"asked for were {asked}.")

    return True
