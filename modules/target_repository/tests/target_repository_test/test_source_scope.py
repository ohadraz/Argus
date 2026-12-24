"""Which of a repository's files are the service, and which are around it.

A deployment points Argus at a repository and says which directories of it hold
the service - its source, its tests, and the configuration it is deployed and
observed with. Everything else is scenery - a scenario harness, somebody's
notebook - and reading it is worse than not reading it: the
demo repository ships the shop beside the rig that stages incidents against it,
and an agent that reads the rig is reading how its own incidents are made.

The rule has a package of its own because two modules ask it and must agree. The
substring channel skips a file it will not match against, and the index skips
the same file rather than embedding it; the two answering differently would
make what a model can find depend on which tool it happened to reach for.

A directory, and not the beginning of a string: a service in `services/pay` is not
the one in `services/payments`. None at all admits everything rather than nothing: a
deployment that scoped nothing has a repository that is all service, and answering
it with no files at all would report an empty repository.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from target_repository import belongs_to_the_service, the_directories_of, the_prefixes_of

SOME_SERVICE_DIRECTORY = "src/io_shop"
SOME_SERVICE_MODULE = "spend_summary.py"
SOME_SERVICE_PATH = f"{SOME_SERVICE_DIRECTORY}/{SOME_SERVICE_MODULE}"
SOME_HARNESS_PATH = "src/target_app/scenarios.py"
SOME_TESTS_DIRECTORY = "tests/io_shop"
SOME_TEST_PATH = f"{SOME_TESTS_DIRECTORY}/test_{SOME_SERVICE_MODULE}"

# A repository that is all service names no directory of it.
THE_WHOLE_REPOSITORY: tuple[str, ...] = ()


@pytest.mark.unit
def test_a_file_under_a_configured_directory_is_the_services_own() -> None:
    Scenario() \
        .given(the_service_lives_in := (SOME_SERVICE_DIRECTORY,)) \
        .when(
            lambda: belongs_to_the_service(SOME_SERVICE_PATH, the_service_lives_in)
        ) \
        .then(_the_path_was_in_scope())


@pytest.mark.unit
def test_a_file_outside_every_configured_directory_is_not() -> None:
    # The one this rule exists for. The harness that stages incidents sits in
    # the same repository as the shop, and a fix agent reading it is reading
    # the answer sheet.
    Scenario() \
        .given(the_service_lives_in := (SOME_SERVICE_DIRECTORY,)) \
        .when(
            lambda: belongs_to_the_service(SOME_HARNESS_PATH, the_service_lives_in)
        ) \
        .then(_the_path_was_out_of_scope())


@pytest.mark.unit
def test_a_file_under_the_second_of_several_directories_is_the_services_own() -> None:
    # A service and the tests that cover it are both the service, and they do
    # not live in one directory.
    Scenario() \
        .given(the_service_lives_in := (SOME_SERVICE_DIRECTORY, SOME_TESTS_DIRECTORY)) \
        .when(
            lambda: belongs_to_the_service(SOME_TEST_PATH, the_service_lives_in)
        ) \
        .then(_the_path_was_in_scope())


@pytest.mark.unit
def test_a_file_of_a_directory_whose_name_only_begins_the_same_is_not() -> None:
    # Two services beside each other in one repository. Compared as text, one's
    # incident would be searched, and proposed a fix, in the other's code.
    a_file_of_the_service_beside_it = "services/payments/refunds.py"

    Scenario() \
        .given(the_service_lives_in := ("services/pay",)) \
        .when(
            lambda: belongs_to_the_service(a_file_of_the_service_beside_it, the_service_lives_in)
        ) \
        .then(_the_path_was_out_of_scope())


@pytest.mark.unit
def test_a_directory_written_with_a_slash_at_its_end_is_the_same_directory() -> None:
    Scenario() \
        .given(the_service_lives_in := (f"{SOME_SERVICE_DIRECTORY}/",)) \
        .when(
            lambda: belongs_to_the_service(SOME_SERVICE_PATH, the_service_lives_in)
        ) \
        .then(_the_path_was_in_scope())


@pytest.mark.unit
def test_a_repository_that_scoped_nothing_is_all_service() -> None:
    # The ordinary deployment: Argus is pointed at a service's own repository,
    # and there is nothing in it that is not the service.
    Scenario() \
        .when(
            lambda: belongs_to_the_service(SOME_HARNESS_PATH, THE_WHOLE_REPOSITORY)
        ) \
        .then(_the_path_was_in_scope())


@pytest.mark.unit
def test_the_prefixes_of_a_scope_are_read_as_the_rule_reads_them() -> None:
    # What a store is asked to match by when the scope is applied inside a
    # search rather than to its answer. Read any other way, a passage the
    # substring channel answers from would be one the index never offers.
    Scenario() \
        .given(the_service_lives_in := (SOME_SERVICE_DIRECTORY, f"{SOME_TESTS_DIRECTORY}/")) \
        .when(lambda: the_prefixes_of(the_service_lives_in)) \
        .then(the_answer_was((f"{SOME_SERVICE_DIRECTORY}/", f"{SOME_TESTS_DIRECTORY}/")))


@pytest.mark.unit
def test_a_repository_that_scoped_nothing_names_no_prefix() -> None:
    # No prefix is no condition: everything is the service's, as the rule says.
    Scenario() \
        .when(lambda: the_prefixes_of(THE_WHOLE_REPOSITORY)) \
        .then(the_answer_was(()))


@pytest.mark.unit
def test_a_directory_is_named_the_same_with_a_slash_at_its_end_and_without() -> None:
    # What an index is named for: two spellings of one scope would be two indexes of
    # the same files.
    Scenario() \
        .given(the_service_lives_in := (SOME_SERVICE_DIRECTORY, f"{SOME_TESTS_DIRECTORY}/")) \
        .when(lambda: the_directories_of(the_service_lives_in)) \
        .then(the_answer_was((SOME_SERVICE_DIRECTORY, SOME_TESTS_DIRECTORY)))


def _the_path_was_in_scope() -> Assertion[bool]:
    return _path_in_scope(expected=True)


def _the_path_was_out_of_scope() -> Assertion[bool]:
    return _path_in_scope(expected=False)


def _path_in_scope(*, expected: bool) -> Assertion[bool]:
    def judged(*, in_scope: object) -> str:
        return "the service's own" if in_scope else "out of scope"

    def answered(actual: object) -> bool:
        if actual != expected:
            raise AssertionError(
                f"Expected the path to be judged {judged(in_scope=expected)}, "
                f"and it was judged {judged(in_scope=actual)}."
            )

        return True

    return answered
