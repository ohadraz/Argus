"""What is said beside a file Code-Fix reads that is not the file that ran.

The branch read can hold the revision that ran and have moved on since. Code-Fix
was told nothing then, and an explanation said every request had paid for a loop
the branch gained after the incident's revision. So each file read is compared
with the one that revision held, and where it is another the model is told so -
and told nothing where it is the same, or where nobody could tell.
"""

from __future__ import annotations

import logging
from unittest.mock import Mock, create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of, one_record_was_logged, the_answer_was
from codefix_agent.changed_since import how_files_changed_since
from codefix_agent.repository_at import RepositoryAt
from codefix_agent.retrieval import FileLister, FileReader

from codefix_agent_test.framework.repository import a_repository_at

# The service whose repository is read, the commit of the branch Code-Fix read every
# file at, and the revision that ran.
SOME_SERVICE = "payments"
SOME_COMMIT_READ = "8c1d4b07a2e95f3360d1c4e8b7a9f20e51d6c3a4"
SOME_REVISION = "53f02e9f6cb774f7f5869637bcc879941dcbc82d"
SOME_BRANCH = "main"
SOME_PATH = "src/io_shop/spend_summary.py"
SOME_CONTENT = "return sum(prices) // len(prices)\n"
SOME_OTHER_CONTENT = "return total // len(prices)\n"

NOTHING = ""


@pytest.mark.unit
def test_a_file_the_branch_has_changed_since_it_ran_is_said_to_differ() -> None:
    # The revision by name, and that a claim has to say which of the two it is
    # about: the file in front of the model is true of only one of them.
    list_files, read_file = _what_ran_held({SOME_PATH: SOME_OTHER_CONTENT})
    read = _the_repository_read(list_files, read_file)

    Scenario() \
        .when(
            lambda: how_files_changed_since(
                read=read, ran=read.at(SOME_REVISION), branch=SOME_BRANCH, holds_what_ran=True
            )(SOME_PATH, SOME_CONTENT)
        ) \
        .then(
            all_of(
                _it_says(SOME_REVISION),
                _it_says(f"a different version of this file: {SOME_BRANCH} has changed it since"),
                _it_says("Say which of the two each claim about this file is about.")
            )
        )


@pytest.mark.unit
def test_a_file_the_branch_has_gained_since_it_ran_is_said_to_have_been_absent() -> None:
    # Not a read that failed: the revision's own listing has no such file, so
    # nothing it does was part of what ran.
    list_files, read_file = _what_ran_held({})
    read = _the_repository_read(list_files, read_file)

    Scenario() \
        .when(
            lambda: how_files_changed_since(
                read=read, ran=read.at(SOME_REVISION), branch=SOME_BRANCH, holds_what_ran=True
            )(SOME_PATH, SOME_CONTENT)
        ) \
        .then(
            all_of(
                _it_says(SOME_REVISION),
                _it_says(f"no file at this path: {SOME_BRANCH} has gained it since")
            )
        )


@pytest.mark.unit
def test_a_file_that_is_the_file_that_ran_has_nothing_said_of_it() -> None:
    # A caveat on every file is one nobody reads on the file it is true of.
    list_files, read_file = _what_ran_held({SOME_PATH: SOME_CONTENT})
    read = _the_repository_read(list_files, read_file)

    Scenario() \
        .when(
            lambda: how_files_changed_since(
                read=read, ran=read.at(SOME_REVISION), branch=SOME_BRANCH, holds_what_ran=True
            )(SOME_PATH, SOME_CONTENT)
        ) \
        .then(
            the_answer_was(NOTHING)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("deployed", "holds_what_ran"), [
    (None, None),
    (SOME_COMMIT_READ, True),
    (SOME_REVISION, False),
    (SOME_REVISION, None)
], ids=["no-revision-known-to-have-run", "the-commit-read-is-what-ran",
        "the-opening-says-it-of-the-whole-branch", "nobody-could-tell-whether-it-is-held"])
def test_where_there_is_nothing_to_compare_nothing_is_said_and_nothing_read(
        *, deployed: str | None, holds_what_ran: bool | None) -> None:
    list_files, read_file = _what_ran_held({SOME_PATH: SOME_OTHER_CONTENT})
    read = _the_repository_read(list_files, read_file)

    Scenario() \
        .when(
            lambda: how_files_changed_since(
                read=read, ran=read.at(deployed) if deployed is not None else None,
                branch=SOME_BRANCH, holds_what_ran=holds_what_ran
            )(SOME_PATH, SOME_CONTENT)
        ) \
        .then(
            all_of(
                the_answer_was(NOTHING),
                _nothing_was_asked_of(list_files, read_file)
            )
        )


@pytest.mark.unit
def test_a_revision_whose_files_could_not_be_listed_has_nothing_said_of_them(
        caplog: pytest.LogCaptureFixture) -> None:
    # A file it lacked could not be told from one that failed to read, and the
    # fix goes on: this is said beside a read, never worth the attempt.
    list_files, read_file = _what_ran_held({SOME_PATH: SOME_OTHER_CONTENT})
    read = _the_repository_read(list_files, read_file)
    list_files.side_effect = RuntimeError("the repository could not be reached")
    caplog.set_level(logging.WARNING)

    Scenario() \
        .when(
            lambda: how_files_changed_since(
                read=read, ran=read.at(SOME_REVISION), branch=SOME_BRANCH, holds_what_ran=True
            )(SOME_PATH, SOME_CONTENT)
        ) \
        .then(
            all_of(
                the_answer_was(NOTHING),
                one_record_was_logged(caplog, "codefix_agent.changed_since", logging.WARNING,
                                      "could not list the revision that ran",
                                      failure=RuntimeError)
            )
        )


@pytest.mark.unit
def test_a_file_that_could_not_be_read_as_it_ran_has_nothing_said_of_it(
        caplog: pytest.LogCaptureFixture) -> None:
    # Told it differs, the model would hedge on a fact nobody established.
    list_files, read_file = _what_ran_held({SOME_PATH: SOME_OTHER_CONTENT})
    read = _the_repository_read(list_files, read_file)
    read_file.side_effect = RuntimeError("the repository could not be reached")
    caplog.set_level(logging.WARNING)

    Scenario() \
        .when(
            lambda: how_files_changed_since(
                read=read, ran=read.at(SOME_REVISION), branch=SOME_BRANCH, holds_what_ran=True
            )(SOME_PATH, SOME_CONTENT)
        ) \
        .then(
            all_of(
                the_answer_was(NOTHING),
                one_record_was_logged(caplog, "codefix_agent.changed_since", logging.WARNING,
                                      "could not read a file as it ran",
                                      values={"path": SOME_PATH}, failure=RuntimeError)
            )
        )


def _what_ran_held(files: dict[str, str]) -> tuple[Mock, Mock]:
    """The listing and the reader of a repository whose revision that ran held
    `files` - the only ref either is to be asked at, of the only service."""
    def listed(ref: str, /, *, service: str) -> list[str]:
        _asked_at_what_ran(ref, service)

        return list(files)

    def read(path: str, ref: str, /, *, service: str) -> str:
        _asked_at_what_ran(ref, service)

        return files[path]

    list_files: Mock = create_autospec(FileLister, instance=True, side_effect=listed)
    read_file: Mock = create_autospec(FileReader, instance=True, side_effect=read)

    return list_files, read_file


def _the_repository_read(list_files: Mock, read_file: Mock) -> RepositoryAt:
    """The repository at the commit read, asked through these."""
    return a_repository_at(SOME_COMMIT_READ, service=SOME_SERVICE,
                           list_files=list_files, read_file=read_file)


def _asked_at_what_ran(ref: str, service: str) -> None:
    if (ref, service) != (SOME_REVISION, SOME_SERVICE):
        raise AssertionError(f"Expected only [{SOME_SERVICE}] read at [{SOME_REVISION}], got "
                             f"[{service}] at [{ref}].")


def _it_says(expected: str) -> Assertion[str]:
    def assertion(said: str) -> bool:
        if expected not in said:
            raise AssertionError(f"Expected the notice to say [{expected}], got [{said}].")

        return True

    return assertion


def _nothing_was_asked_of(list_files: Mock, read_file: Mock) -> Assertion[str]:
    def assertion(dont_care_said: str) -> bool:
        if list_files.called or read_file.called:
            raise AssertionError(f"Expected nothing read of the revision that ran, got "
                                 f"{list_files.call_args_list} and {read_file.call_args_list}.")

        return True

    return assertion
