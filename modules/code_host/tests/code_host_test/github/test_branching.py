"""Putting a proposed fix on a branch of its own (spec §7.4, §13).

The half of Code-Fix's outward act that touches code. It writes to a branch and
only ever to a branch: `main` is not reachable from here, so the worst a wrong
patch can do is exist somewhere nobody is running.

The fix arrives as **one commit**. Every file it names goes into a single tree
written on top of the base, and the branch is created last, pointing at the
finished commit - so a reviewer reads one change rather than one commit per
file, and a patch is on a branch whole or not there at all.

It writes whatever the fix names, tests included. A fix that comes with the test
that exposes the bug is the fix a person can trust, so nothing here second-
guesses which paths a patch may touch - what stops a bad change is that it lands
on a branch nobody runs, and that a person has to merge it.

And it can be asked twice. A call whose answer was lost on its way back to the
walk is asked again over a new session, and by then the branch is there - at a
commit of its own, since GitHub dates a commit as it writes it and the second
asking writes another. So the branch is looked for before it is created, and
told apart by what it holds: at the tree this call wrote, it is the fix already
written; at any other, it is somebody else's work under the name, and is left
alone.

It is cut from the commit it is handed, never from wherever a branch points when
it is asked. So every asking of one fix writes one tree, and a second asking
after the base moved on still finds its own branch.
"""

from __future__ import annotations

import logging
import time
from typing import Any
from unittest.mock import Mock, create_autospec

import httpx2
import pytest
from argus_testkit.assertions import (
    Assertion,
    all_of,
    an_error_was_raised,
    the_answer_was,
    the_error_mentioned,
)
from argus_testkit.logs import one_record_was_logged
from argus_testkit.scenario import Scenario, attempting, calling
from code_host import BranchNotWritten
from code_host.github.branching import commit_to_new_branch
from core import AUTHORIZATION_HEADER

from code_host_test.framework.assertions import the_error_did_not_mention
from code_host_test.framework.github import A_BRANCH_THAT_EXISTS_STATUS
from code_host_test.framework.requests import (
    Answers,
    an_api_over,
    reads_and_writes,
    the_addresses_asked_of,
    the_requests_to,
    what_was_sent_in,
)
from code_host_test.framework.settings import DONT_CARE_REPOSITORY, some_repository_settings

DONT_CARE_BRANCH = "argus/dont-care"
DONT_CARE_MESSAGE = "dont care message"
DONT_CARE_FILES = {"src/io_shop/spend_summary.py": "dont care content"}

SOME_BASE_COMMIT = "9f4c1e7b2a3d5c8e1f0b6a4d2c9e7b5a3f1d8c6e"
SOME_BASE_TREE = "1b2c3d4e5f60718293a4b5c6d7e8f9a0b1c2d3e4"
# Where the base branch points once it has moved on past the commit a fix was
# cut from, and the tree that commit holds.
SOME_BASE_BRANCH = "main"
SOME_MOVED_HEAD = "c6e9f4c1e7b2a3d5c8e1f0b6a4d2c9e7b5a3f1d8"
SOME_MOVED_TREE = "e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3"
SOME_WRITTEN_TREE = "7e6d5c4b3a291807f6e5d4c3b2a190817263f5e4"
SOME_WRITTEN_COMMIT = "3f1d8c6e9f4c1e7b2a3d5c8e1f0b6a4d2c9e7b5a"
# The commit an earlier asking of the same call wrote - another sha for the same
# fix, since a commit is dated as it is written - and a tree that is not the fix.
SOME_EARLIER_COMMIT = "5a3f1d8c6e9f4c1e7b2a3d5c8e1f0b6a4d2c9e7b"
SOME_OTHER_TREE = "0a1b2c3d4e5f60718293a4b5c6d7e8f9a0b1c2d3"
# A directory of the base, and one inside it, by the ids they are opened by.
SOME_DIRECTORY = "2c3d4e5f60718293a4b5c6d7e8f9a0b1c2d3e4f5"
SOME_DIRECTORY_IN_IT = "3d4e5f60718293a4b5c6d7e8f9a0b1c2d3e4f5a6"
DONT_CARE_SHA = "4e5f60718293a4b5c6d7e8f9a0b1c2d3e4f5a6b7"

# What a tree says each thing in it is, as git writes it.
ORDINARY_MODE = "100644"
EXECUTABLE_MODE = "100755"
LINK_MODE = "120000"
DIRECTORY_MODE = "040000"

# What a branch holding somebody else's work is refused with, in the tier's words.
OTHER_WORK_UNDER_THE_NAME = (
    "the branch already exists, at a commit whose tree is not the one this call wrote"
)

# The logger a look that failed is said by.
THE_RETRIES_LOGGER = "code_host.github.retries"

TREES = "/git/trees"
COMMITS = "/git/commits"
REFS = "/git/refs"
# Every file of the base, asked for in one listing.
THE_WHOLE_BASE = f"{SOME_BASE_COMMIT}?recursive=1"
# Where the base's commit is read, for the tree it points at.
COMMITS_READ = f"{COMMITS}/{SOME_BASE_COMMIT}"

# What GitHub says refusing a request to create a branch that already exists -
# whose status is the framework's, shared with the retry's suite.
A_BRANCH_THAT_EXISTS_SAID = "Reference already exists"
# And what it answers a request for a ref or a commit it does not have.
NOTHING_THERE_STATUS = 404
NOTHING_THERE_SAID = "Not Found"
# Reasons that GitHub's words for a status do not hold: one read back in a failure
# came from the body of the answer.
NOTHING_THERE_SAID_WHY = "No commit found for SHA"
SOME_TREE_REFUSAL = "tree entry is not valid"
SOME_COMMIT_REFUSAL = "parents are not valid"
SOME_LISTING_REFUSAL = "Resource not accessible by personal access token"
# What GitHub's servers answer when one of them cannot reach another.
A_GATEWAY_FAULT_STATUS = 502

# Retries - tries after the first - for the cases where a write is made again.
SOME_RETRIES = 2
# A write GitHub failed once is made twice: the try it failed, and the next.
THE_FAILED_TRY_AND_THE_NEXT = 2


@pytest.mark.unit
def test_the_whole_fix_arrives_as_one_commit() -> None:
    # A reviewer reads a fix, not a file at a time. Writing each path on its own
    # made a commit per file - three files, three commits, all carrying the same
    # message - so the change had to be read as a diff against a base rather
    # than as the thing it is.
    some_files = {
        "src/io_shop/spend_summary.py": "the patched module",
        "tests/io_shop/test_spend_summary.py": "the regression test it brings",
        "tests/io_shop/test_account_page.py": "the page test it touched"
    }
    repository = a_repository_holding(SOME_BASE_COMMIT)

    Scenario() \
        .when(
            lambda: commit_to_new_branch(
                branch=DONT_CARE_BRANCH,
                base_commit=SOME_BASE_COMMIT,
                files=some_files,
                message=DONT_CARE_MESSAGE,
                settings=some_repository_settings(),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _exactly_one_commit_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_fix_written_with_no_credential_configured_carries_none() -> None:
    # GitHub then refuses it in its own words. "Bearer" with nothing after it
    # is refused before the request leaves, in words that name no credential.
    repository = a_repository_holding(SOME_BASE_COMMIT)

    Scenario() \
        .when(
            lambda: commit_to_new_branch(
                branch=DONT_CARE_BRANCH,
                base_commit=SOME_BASE_COMMIT,
                files=DONT_CARE_FILES,
                message=DONT_CARE_MESSAGE,
                settings=some_repository_settings(token=""),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _no_request_carried_a_credential(repository)
            )
        )


@pytest.mark.unit
def test_a_fix_gets_a_branch_of_its_own_pointing_at_the_commit_it_became() -> None:
    some_branch = "argus/fix-monthly-spend-divisor"
    repository = a_repository_holding(SOME_BASE_COMMIT)

    Scenario() \
        .when(
            lambda: commit_to_new_branch(
                branch=some_branch,
                base_commit=SOME_BASE_COMMIT,
                files=DONT_CARE_FILES,
                message=DONT_CARE_MESSAGE,
                settings=some_repository_settings(),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _a_branch_was_created(repository, some_branch, at=SOME_WRITTEN_COMMIT)
            )
        )


@pytest.mark.unit
def test_the_fix_is_cut_from_the_commit_it_was_handed_and_no_base_head_is_read() -> None:
    # The base commit is the caller's, read once just before it claimed the
    # fix and kept with it: read here as well, the head could have moved past
    # it, and a fix asked again would be cut from another commit and refused by
    # its own branch. The one branch looked for is the fix's own.
    some_branch = "argus/fix-monthly-spend-divisor"
    repository = a_repository_holding(SOME_BASE_COMMIT)

    Scenario() \
        .when(
            lambda: commit_to_new_branch(
                branch=some_branch,
                base_commit=SOME_BASE_COMMIT,
                files=DONT_CARE_FILES,
                message=DONT_CARE_MESSAGE,
                settings=some_repository_settings(),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _a_request_was_made_to(repository.get, f"/git/commits/{SOME_BASE_COMMIT}"),
                _the_only_branch_read_was(repository, some_branch)
            )
        )


@pytest.mark.unit
def test_the_commit_sits_on_top_of_the_code_it_fixes() -> None:
    # On top of the base rather than beside it, in both halves: the tree is
    # written over the base's own tree, so files the fix did not name survive,
    # and the commit names the base as its parent. A commit with no parent is a
    # root commit, which shares no history with the branch it is proposed
    # against and cannot be merged into it.
    repository = a_repository_holding(SOME_BASE_COMMIT)

    Scenario() \
        .when(
            lambda: commit_to_new_branch(
                branch=DONT_CARE_BRANCH,
                base_commit=SOME_BASE_COMMIT,
                files=DONT_CARE_FILES,
                message=DONT_CARE_MESSAGE,
                settings=some_repository_settings(),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _the_tree_was_written_over(repository, SOME_BASE_TREE),
                _the_commit_was_a_child_of(repository, SOME_BASE_COMMIT),
                _the_commit_points_at_the_tree(repository, SOME_WRITTEN_TREE)
            )
        )


@pytest.mark.unit
def test_every_file_in_the_fix_is_in_the_tree_the_commit_points_at() -> None:
    some_files = {
        "src/io_shop/spend_summary.py": "the patched module",
        "tests/io_shop/test_regression.py": "the regression test it brings"
    }
    repository = a_repository_holding(SOME_BASE_COMMIT)

    Scenario() \
        .when(
            lambda: commit_to_new_branch(
                branch=DONT_CARE_BRANCH,
                base_commit=SOME_BASE_COMMIT,
                files=some_files,
                message=DONT_CARE_MESSAGE,
                settings=some_repository_settings(),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _a_file_was_written(
                    repository,
                    "src/io_shop/spend_summary.py",
                    content="the patched module",
                    mode=ORDINARY_MODE
                ),
                _a_file_was_written(
                    repository,
                    "tests/io_shop/test_regression.py",
                    content="the regression test it brings",
                    mode=ORDINARY_MODE
                )
            )
        )


@pytest.mark.unit
def test_a_file_that_could_be_run_still_can_be_once_it_is_fixed() -> None:
    # Written as an ordinary file, a script an image starts with no longer starts
    # it, once a person merges the fix.
    some_script = "deploy/entrypoint.sh"
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.get.side_effect = _reading_and_listing({
        THE_WHOLE_BASE: _a_listing(_an_entry(some_script, EXECUTABLE_MODE))
    })

    Scenario() \
        .when(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files={some_script: "the patched script"},
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            _a_file_was_written(repository, some_script,
                                content="the patched script", mode=EXECUTABLE_MODE)
        )


@pytest.mark.unit
def test_a_file_the_fix_adds_cannot_be_run() -> None:
    some_new_file = "deploy/migrate.sh"
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.get.side_effect = _reading_and_listing({
        THE_WHOLE_BASE: _a_listing(_an_entry("deploy/entrypoint.sh", EXECUTABLE_MODE))
    })

    Scenario() \
        .when(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files={some_new_file: "the script it adds"},
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            _a_file_was_written(repository, some_new_file,
                                content="the script it adds", mode=ORDINARY_MODE)
        )


@pytest.mark.unit
def test_a_link_the_fix_writes_becomes_a_file() -> None:
    # What a link holds is the address it points at. Kept as one, the whole
    # content of the file would be read as an address.
    some_link = "src/io_shop/settings.py"
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.get.side_effect = _reading_and_listing({
        THE_WHOLE_BASE: _a_listing(_an_entry(some_link, LINK_MODE))
    })

    Scenario() \
        .when(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files={some_link: "the patched module"},
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            _a_file_was_written(repository, some_link,
                                content="the patched module", mode=ORDINARY_MODE)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("answer", "status_code", "said"), [
    pytest.param({"message": SOME_LISTING_REFUSAL}, 403, SOME_LISTING_REFUSAL, id="refused"),
    pytest.param({"tree": []}, 200, "not in the shape it documents at truncated",
                 id="not-saying-whether-it-is-whole"),
    pytest.param({"tree": [{"path": "deploy/entrypoint.sh", "mode": None}], "truncated": False},
                 200, "not in the shape it documents at tree.0.mode", id="a-file-with-no-mode")
])
def test_a_base_whose_files_cannot_be_listed_has_nothing_written_over_it(
        answer: dict[str, Any], status_code: int, said: str) -> None:
    # Whether a file can be run is then not known, and a fix is not written on a
    # guess of it.
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.get.side_effect = _reading_and_listing({THE_WHOLE_BASE: answer},
                                                      status_code=status_code)

    Scenario() \
        .when(attempting(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(BranchNotWritten),
                the_error_mentioned(said),
                _nothing_was_written(repository)
            )
        )


@pytest.mark.unit
def test_a_file_a_listing_cut_short_leaves_out_is_looked_for_directory_by_directory() -> None:
    # GitHub cuts the listing of a very large repository short and says so. Read as
    # whole, a script it left out is a file the fix adds.
    some_script = "services/shop/entrypoint.sh"
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.get.side_effect = _reading_and_listing({
        THE_WHOLE_BASE: _a_listing(_an_entry("services", DIRECTORY_MODE, SOME_DIRECTORY),
                                   cut_short=True),
        SOME_BASE_COMMIT: _a_listing(_an_entry("services", DIRECTORY_MODE, SOME_DIRECTORY)),
        SOME_DIRECTORY: _a_listing(_an_entry("shop", DIRECTORY_MODE, SOME_DIRECTORY_IN_IT)),
        SOME_DIRECTORY_IN_IT: _a_listing(_an_entry("entrypoint.sh", EXECUTABLE_MODE))
    })

    Scenario() \
        .when(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files={some_script: "the patched script"},
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            _a_file_was_written(repository, some_script,
                                content="the patched script", mode=EXECUTABLE_MODE)
        )


@pytest.mark.unit
@pytest.mark.parametrize("some_new_file", ["jobs/nightly/clean.sh", "services/clean.sh"],
                         ids=["in-a-directory-that-is-not-there", "in-one-that-is"])
def test_a_file_in_no_directory_of_a_listing_cut_short_is_one_the_fix_adds(
        some_new_file: str) -> None:
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.get.side_effect = _reading_and_listing({
        THE_WHOLE_BASE: _a_listing(cut_short=True),
        SOME_BASE_COMMIT: _a_listing(_an_entry("services", DIRECTORY_MODE, SOME_DIRECTORY)),
        SOME_DIRECTORY: _a_listing(_an_entry("entrypoint.sh", EXECUTABLE_MODE))
    })

    Scenario() \
        .when(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files={some_new_file: "the script it adds"},
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            _a_file_was_written(repository, some_new_file,
                                content="the script it adds", mode=ORDINARY_MODE)
        )


@pytest.mark.unit
def test_a_file_a_listing_cut_short_does_name_is_not_looked_for_again() -> None:
    some_script = "deploy/entrypoint.sh"
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.get.side_effect = _reading_and_listing({
        THE_WHOLE_BASE: _a_listing(_an_entry(some_script, EXECUTABLE_MODE), cut_short=True)
    })

    Scenario() \
        .when(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files={some_script: "the patched script"},
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            all_of(
                _a_file_was_written(repository, some_script,
                                    content="the patched script", mode=EXECUTABLE_MODE),
                _the_listings_asked_for_were(repository, [THE_WHOLE_BASE])
            )
        )


@pytest.mark.unit
def test_a_directory_opened_for_one_file_is_not_opened_again_for_the_next() -> None:
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.get.side_effect = _reading_and_listing({
        THE_WHOLE_BASE: _a_listing(cut_short=True),
        SOME_BASE_COMMIT: _a_listing(_an_entry("deploy", DIRECTORY_MODE, SOME_DIRECTORY)),
        SOME_DIRECTORY: _a_listing(_an_entry("entrypoint.sh", EXECUTABLE_MODE),
                                   _an_entry("migrate.sh", EXECUTABLE_MODE))
    })

    Scenario() \
        .when(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files={"deploy/entrypoint.sh": "dont care",
                   "deploy/migrate.sh": "dont care"},
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            _the_listings_asked_for_were(repository,
                                         [THE_WHOLE_BASE, SOME_BASE_COMMIT, SOME_DIRECTORY])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("directory", "said"), [
    pytest.param({"tree": [], "truncated": True}, "came back cut short", id="cut-short"),
    pytest.param({"message": SOME_LISTING_REFUSAL}, "not in the shape it documents",
                 id="out-of-shape")
])
def test_a_directory_that_cannot_be_listed_whole_leaves_nothing_written(
        directory: dict[str, Any], said: str) -> None:
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.get.side_effect = _reading_and_listing({
        THE_WHOLE_BASE: _a_listing(cut_short=True),
        SOME_BASE_COMMIT: _a_listing(_an_entry("deploy", DIRECTORY_MODE, SOME_DIRECTORY)),
        SOME_DIRECTORY: directory
    })

    Scenario() \
        .when(attempting(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files={"deploy/entrypoint.sh": "dont care"},
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(BranchNotWritten),
                the_error_mentioned(said),
                _nothing_was_written(repository)
            )
        )


@pytest.mark.unit
def test_the_fix_is_committed_under_the_message_it_was_given() -> None:
    some_message = "fix: the monthly figure divides by an empty month"
    repository = a_repository_holding(SOME_BASE_COMMIT)

    Scenario() \
        .when(
            lambda: commit_to_new_branch(
                branch=DONT_CARE_BRANCH,
                base_commit=SOME_BASE_COMMIT,
                files=DONT_CARE_FILES,
                message=some_message,
                settings=some_repository_settings(),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _the_commit_was_written_as(repository, some_message)
            )
        )


@pytest.mark.unit
def test_the_branch_appears_only_once_the_commit_is_whole() -> None:
    # Nothing anyone can reach exists until the last call: a tree and a commit
    # are unreachable objects until a ref points at one. A branch created first
    # and written to file by file can be found half-patched, and a pull request
    # opened from it proposes a change nobody wrote.
    repository = a_repository_holding(SOME_BASE_COMMIT)

    Scenario() \
        .when(
            lambda: commit_to_new_branch(
                branch=DONT_CARE_BRANCH,
                base_commit=SOME_BASE_COMMIT,
                files=DONT_CARE_FILES,
                message=DONT_CARE_MESSAGE,
                settings=some_repository_settings(),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _the_branch_was_created_last(repository)
            )
        )


@pytest.mark.unit
def test_a_tree_the_repository_refuses_leaves_no_branch_behind() -> None:
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.post.side_effect = _refusing(
        TREES, status_code=422, saying=SOME_TREE_REFUSAL
    )

    Scenario() \
        .when(attempting(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(BranchNotWritten),
                the_error_mentioned(SOME_TREE_REFUSAL),
                _no_branch_was_created(repository)
            )
        )


@pytest.mark.unit
def test_a_commit_the_repository_refuses_leaves_no_branch_behind() -> None:
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.post.side_effect = _refusing(
        COMMITS, status_code=422, saying=SOME_COMMIT_REFUSAL
    )

    Scenario() \
        .when(attempting(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(BranchNotWritten),
                the_error_mentioned(SOME_COMMIT_REFUSAL),
                _no_branch_was_created(repository)
            )
        )


@pytest.mark.unit
def test_a_repository_that_refuses_the_branch_is_not_reported_as_written() -> None:
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.post.side_effect = _refusing_a_branch_that_exists()

    Scenario() \
        .when(attempting(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(BranchNotWritten),
                the_error_mentioned(A_BRANCH_THAT_EXISTS_SAID)
            )
        )


@pytest.mark.unit
def test_an_unreachable_repository_is_not_reported_as_written() -> None:
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.get.side_effect = httpx2.ConnectError("connection refused")

    Scenario() \
        .when(attempting(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(BranchNotWritten)
            )
        )


@pytest.mark.unit
def test_an_unreachable_repository_is_said_without_the_password_in_its_address() -> None:
    some_password = "kuki-password"
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.get.side_effect = httpx2.ConnectError("connection refused")

    Scenario() \
        .when(attempting(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(f"http://bobi:{some_password}@github.invalid",
                                              token=""),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(BranchNotWritten),
                the_error_mentioned("[http://github.invalid/repos/"),
                the_error_did_not_mention(some_password)
            )
        )


@pytest.mark.unit
def test_a_base_whose_commit_cannot_be_read_is_not_reported_as_written() -> None:
    # The tree has to be written over the base's own, so a base commit that
    # cannot be read is not a detail to work around: a tree written over
    # nothing would propose a repository containing only the patched files.
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.get.side_effect = _reading_but_refusing_the_commit(SOME_BASE_COMMIT)

    Scenario() \
        .when(attempting(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(BranchNotWritten),
                the_error_mentioned(NOTHING_THERE_SAID_WHY),
                _no_branch_was_created(repository)
            )
        )


@pytest.mark.unit
def test_a_write_github_failed_for_a_moment_is_made_on_the_next_try() -> None:
    # A tree and a commit are objects nothing points at until the branch does,
    # so one written twice is one more object nobody reads.
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.post.side_effect = _failing_once(TREES, status_code=502)

    Scenario() \
        .when(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(retries=SOME_RETRIES),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            all_of(
                _a_branch_was_created(repository, DONT_CARE_BRANCH, at=SOME_WRITTEN_COMMIT),
                _written_times(repository, TREES, THE_FAILED_TRY_AND_THE_NEXT)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("failing", "asked_for"), [
    pytest.param(COMMITS_READ, f"the tree of [{SOME_BASE_COMMIT}] in [{DONT_CARE_REPOSITORY}]",
                 id="the-base-tree"),
    pytest.param(f"{TREES}/{THE_WHOLE_BASE}",
                 f"the files of [{SOME_BASE_COMMIT}] in [{DONT_CARE_REPOSITORY}]",
                 id="the-listing"),
    pytest.param(TREES, f"a new tree in [{DONT_CARE_REPOSITORY}]", id="a-tree"),
    pytest.param(COMMITS, f"a new commit in [{DONT_CARE_REPOSITORY}]", id="a-commit"),
    pytest.param(REFS, f"the branch [{DONT_CARE_BRANCH}] in [{DONT_CARE_REPOSITORY}]",
                 id="the-branch")
])
def test_a_request_made_again_is_logged_saying_which_it_was_and_of_which_repository(
    failing: str,
    asked_for: str,
    caplog: pytest.LogCaptureFixture
) -> None:
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.get.side_effect = _failing_once(failing, status_code=502,
                                               answering=_reading(SOME_BASE_COMMIT))
    repository.post.side_effect = _failing_once(failing, status_code=502)

    Scenario() \
        .when(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(retries=SOME_RETRIES),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            one_record_was_logged(caplog, "code_host.github.retries", logging.WARNING,
                                  "request to GitHub failed, trying again",
                                  values={"asked_for": asked_for})
        )


@pytest.mark.unit
def test_a_branch_github_created_while_answering_500_is_not_created_again() -> None:
    # A 500 can come back for a ref the server created. Asked for again, it is
    # refused as one that already exists - so the branch is looked for first,
    # and one holding the tree this call wrote is the branch written.
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.post.side_effect = _failing_once(REFS, status_code=500)
    repository.get.side_effect = _reading_and_finding_once_created(
        repository, DONT_CARE_BRANCH, at=SOME_WRITTEN_COMMIT
    )

    Scenario() \
        .when(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(retries=SOME_RETRIES),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            all_of(
                the_answer_was(DONT_CARE_BRANCH),
                _written_times(repository, REFS, 1)
            )
        )


@pytest.mark.unit
def test_a_look_github_failed_is_logged_rather_than_read_as_no_branch(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A 502 says nothing of whether the branch is there. The write is made all the
    # same, and where it is then refused, the line is what says the branch may be
    # the fix that was written.
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.get.side_effect = _failing_once(
        f"/git/ref/heads/{DONT_CARE_BRANCH}", status_code=A_GATEWAY_FAULT_STATUS,
        answering=_reading(SOME_BASE_COMMIT))

    Scenario() \
        .when(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            all_of(
                the_answer_was(DONT_CARE_BRANCH),
                one_record_was_logged(caplog, THE_RETRIES_LOGGER, logging.WARNING,
                                      "could not look for a write GitHub may have carried out",
                                      failure=httpx2.HTTPStatusError)
            )
        )


@pytest.mark.unit
def test_a_branch_that_is_not_there_yet_is_no_failed_look(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Every fix's first look is answered 404, and a warning on each would hide the
    # one that means something.
    Scenario() \
        .given(repository := a_repository_holding(SOME_BASE_COMMIT)) \
        .when(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            all_of(
                the_answer_was(DONT_CARE_BRANCH),
                _nothing_was_logged_by(THE_RETRIES_LOGGER, caplog)
            )
        )


@pytest.mark.unit
def test_a_branch_an_earlier_asking_wrote_with_this_fix_is_answered_as_written() -> None:
    # The second asking of a call whose answer was lost on its way back. Its
    # tree is this one's - the same files over the same base - though its
    # commit is not. Asked to create the branch, GitHub refuses one that
    # exists, and a fix that is on its branch is reported as one that is not.
    some_branch = "argus/fix-monthly-spend-divisor"
    repository = a_repository_holding(SOME_BASE_COMMIT)
    _refused_as_existing_and_found_already(repository, some_branch,
                                           at=SOME_EARLIER_COMMIT, whose_tree=SOME_WRITTEN_TREE)

    Scenario() \
        .when(lambda: commit_to_new_branch(
            branch=some_branch,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            all_of(
                the_answer_was(some_branch),
                _written_times(repository, REFS, 0)
            )
        )


@pytest.mark.unit
def test_a_branch_an_earlier_asking_wrote_is_logged_as_written_at_that_asking_s_commit(
    caplog: pytest.LogCaptureFixture
) -> None:
    # What the branch points at is the earlier asking's commit, not the one
    # this asking wrote and nothing points at - so that is the commit said.
    some_branch = "argus/fix-monthly-spend-divisor"

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            repository := a_repository_holding(SOME_BASE_COMMIT),
            calling(lambda: _refused_as_existing_and_found_already(
                repository, some_branch, at=SOME_EARLIER_COMMIT, whose_tree=SOME_WRITTEN_TREE
            ))
        ) \
        .when(
            lambda: commit_to_new_branch(
                branch=some_branch,
                base_commit=SOME_BASE_COMMIT,
                files=DONT_CARE_FILES,
                message=DONT_CARE_MESSAGE,
                settings=some_repository_settings(),
                github=an_api_over(repository),
                sleep=repository.sleep,
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            one_record_was_logged(caplog, "code_host.github.branching", logging.INFO,
                                  "branch written",
                                  values={"repository": DONT_CARE_REPOSITORY,
                                          "branch": some_branch,
                                          "commit": SOME_EARLIER_COMMIT})
        )


@pytest.mark.unit
def test_a_branch_an_earlier_asking_wrote_before_the_base_moved_on_is_answered_as_written(
) -> None:
    # The same fix asked again once the base branch has moved past the commit
    # it was cut from - a step run again minutes later, on a live repository.
    # Written over the commit it is handed, it writes the tree the earlier
    # asking wrote, and finds its own branch rather than refusing it.
    some_branch = "argus/fix-monthly-spend-divisor"
    repository = a_repository_holding(SOME_BASE_COMMIT)
    _refused_as_existing_and_found_already(repository, some_branch,
                                           at=SOME_EARLIER_COMMIT, whose_tree=SOME_WRITTEN_TREE,
                                           base_moved_to=SOME_MOVED_HEAD)

    Scenario() \
        .when(lambda: commit_to_new_branch(
            branch=some_branch,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            all_of(
                the_answer_was(some_branch),
                _the_tree_was_written_over(repository, SOME_BASE_TREE),
                _written_times(repository, REFS, 0)
            )
        )


@pytest.mark.unit
def test_a_branch_holding_other_work_under_the_name_is_refused_plainly_and_left_alone() -> None:
    # Another fix under the name, or the name was somebody else's first:
    # either way the branch holds a tree this call did not write, and
    # proposing it would propose work nobody reviewed as this fix. Refused in
    # words that say so, naming the branch a person has to look at.
    some_branch = "argus/fix-monthly-spend-divisor"
    repository = a_repository_holding(SOME_BASE_COMMIT)
    _refused_as_existing_and_found_already(repository, some_branch,
                                           at=SOME_EARLIER_COMMIT, whose_tree=SOME_OTHER_TREE)

    Scenario() \
        .when(attempting(lambda: commit_to_new_branch(
            branch=some_branch,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(BranchNotWritten),
                the_error_mentioned(OTHER_WORK_UNDER_THE_NAME),
                the_error_mentioned(some_branch),
                _written_times(repository, REFS, 0)
            )
        )


@pytest.mark.unit
def test_a_write_github_failed_is_said_in_github_s_own_terms() -> None:
    # The HTTP library's own sentence named the address a second time and sent
    # a reader to a Mozilla page about status codes. What failed is GitHub's
    # answer, and that is what the error says.
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.post.side_effect = _refusing(TREES, status_code=500, saying="")

    Scenario() \
        .when(attempting(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(BranchNotWritten),
                the_error_mentioned("GitHub answered 500 Internal Server Error"),
                the_error_did_not_mention("for url"),
                the_error_did_not_mention("developer.mozilla.org")
            )
        )


@pytest.mark.unit
def test_a_branch_written_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # Not a change to anything running, but the one thing this tier leaves in
    # somebody else's repository - so where it is, and what it points at.
    some_branch = "argus/fix-monthly-spend-divisor"

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            repository := a_repository_holding(SOME_BASE_COMMIT)
        ) \
        .when(
            lambda: commit_to_new_branch(
                branch=some_branch,
                base_commit=SOME_BASE_COMMIT,
                files=DONT_CARE_FILES,
                message=DONT_CARE_MESSAGE,
                settings=some_repository_settings(),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            one_record_was_logged(caplog, "code_host.github.branching", logging.INFO,
                                  "branch written",
                                  values={"repository": DONT_CARE_REPOSITORY,
                                          "branch": some_branch,
                                          "commit": SOME_WRITTEN_COMMIT})
        )


def _nothing_was_logged_by(logger: str, captured: pytest.LogCaptureFixture) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        said = [record.getMessage() for record in captured.records if record.name == logger]

        if said:
            raise AssertionError(f"Expected [{logger}] to log nothing, got {said}.")

        return True

    return assertion


def _exactly_one_commit_was_written(repository: _Repository) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        written = _posted(repository, COMMITS)

        if len(written) != 1:
            raise AssertionError(
                f"Expected the fix to arrive as one commit, got {len(written)}: "
                f"{[said.get('message') for said in written]}."
            )

        return True

    return assertion


def _a_branch_was_created(repository: _Repository,
                          branch: str,
                          *,
                          at: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        body = _the_one(_posted(repository, REFS), "branch")
        expected_ref = f"refs/heads/{branch}"

        if body.get("ref") != expected_ref:
            raise AssertionError(
                f"Expected a branch created as [{expected_ref}], "
                f"got [{body.get('ref')}]."
            )

        if body.get("sha") != at:
            raise AssertionError(
                f"Expected the branch pointing at [{at}], got [{body.get('sha')}]."
            )

        return True

    return assertion


def _a_request_was_made_to(call: Mock, path: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        addressed = the_addresses_asked_of(call)

        if not any(url.endswith(path) for url in addressed):
            raise AssertionError(
                f"Expected a request ending [{path}], got {addressed}."
            )

        return True

    return assertion


def _the_only_branch_read_was(repository: _Repository, branch: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        read = {address.split("/git/ref/heads/")[1]
                for address in the_addresses_asked_of(repository.get)
                if "/git/ref/heads/" in address}

        if read != {branch}:
            raise AssertionError(
                f"Expected the fix's own branch [{branch}] to be the only branch read, "
                f"got {sorted(read)}."
            )

        return True

    return assertion


def _the_tree_was_written_over(repository: _Repository, base_tree: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        body = _the_one(_posted(repository, TREES), "tree")

        if body.get("base_tree") != base_tree:
            raise AssertionError(
                f"Expected the tree written over [{base_tree}], "
                f"got [{body.get('base_tree')}]."
            )

        return True

    return assertion


def _the_commit_was_a_child_of(repository: _Repository, parent: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        body = _the_one(_posted(repository, COMMITS), "commit")

        if body.get("parents") != [parent]:
            raise AssertionError(
                f"Expected the commit's parents [{[parent]}], got {body.get('parents')}."
            )

        return True

    return assertion


def _the_commit_points_at_the_tree(repository: _Repository, tree: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        body = _the_one(_posted(repository, COMMITS), "commit")

        if body.get("tree") != tree:
            raise AssertionError(
                f"Expected the commit pointing at tree [{tree}], got [{body.get('tree')}]."
            )

        return True

    return assertion


def _a_file_was_written(repository: _Repository,
                        path: str,
                        *,
                        content: str,
                        mode: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        body = _the_one(_posted(repository, TREES), "tree")
        entries = body.get("tree", [])

        for entry in entries:
            if entry.get("path") != path:
                continue

            if entry.get("content") != content:
                raise AssertionError(
                    f"Expected [{path}] written as [{content!r}], "
                    f"got [{entry.get('content')!r}]."
                )

            if entry.get("mode") != mode:
                raise AssertionError(
                    f"Expected [{path}] written with mode [{mode}], "
                    f"got [{entry.get('mode')}]."
                )

            return True

        raise AssertionError(
            f"Expected [{path}] in the tree, got {[said.get('path') for said in entries]}."
        )

    return assertion


def _the_commit_was_written_as(repository: _Repository, message: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        body = _the_one(_posted(repository, COMMITS), "commit")

        if body.get("message") != message:
            raise AssertionError(
                f"Expected the commit message [{message!r}], "
                f"got [{body.get('message')!r}]."
            )

        return True

    return assertion


def _the_branch_was_created_last(repository: _Repository) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        addressed = the_addresses_asked_of(repository.post)

        if not addressed or not addressed[-1].endswith(REFS):
            raise AssertionError(
                f"Expected the branch created last, the writes were {addressed}."
            )

        return True

    return assertion


@pytest.mark.unit
@pytest.mark.parametrize("a_commit", [
    {"sha": SOME_BASE_COMMIT}, {"sha": SOME_BASE_COMMIT, "tree": None},
    {"sha": SOME_BASE_COMMIT, "tree": {}}, {"sha": SOME_BASE_COMMIT, "tree": {"sha": None}}
], ids=["no-tree", "a-null-tree", "a-tree-with-no-id", "a-tree-with-a-null-id"])
def test_a_base_whose_tree_is_not_named_has_nothing_written_over_it(
        a_commit: dict[str, Any]) -> None:
    # Read as text, a null is a tree called `None`, and the fix would be written
    # over it.
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.get.side_effect = lambda dont_care_request: _an_answer(a_commit)

    Scenario() \
        .when(attempting(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(BranchNotWritten),
                the_error_mentioned("GitHub's answer is not in the shape it documents at tree"),
                _nothing_was_written(repository)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("endpoint", [TREES, COMMITS], ids=["the-tree", "the-commit"])
@pytest.mark.parametrize("answer", [{}, {"sha": None}], ids=["no-id", "a-null-id"])
def test_an_object_written_and_not_named_leaves_no_branch_behind(endpoint: str,
                                                                 answer: dict[str, Any]) -> None:
    # There is nothing to point the next write at: a branch would be asked for at
    # a commit called `None`.
    repository = a_repository_holding(SOME_BASE_COMMIT)
    repository.post.side_effect = _writing_but_answering(endpoint, answer)

    Scenario() \
        .when(attempting(lambda: commit_to_new_branch(
            branch=DONT_CARE_BRANCH,
            base_commit=SOME_BASE_COMMIT,
            files=DONT_CARE_FILES,
            message=DONT_CARE_MESSAGE,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(BranchNotWritten),
                the_error_mentioned("GitHub's answer is not in the shape it documents at sha"),
                _no_branch_was_created(repository)
            )
        )


def _writing_but_answering(endpoint: str, answer: dict[str, Any]) -> Answers:
    """A repository that takes every write, and answers one endpoint's with
    `answer`."""
    answering = _writing()

    def answered(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)

        if url.endswith(endpoint):
            return _an_answer(answer, status_code=201)

        return answering(request)

    return answered


def _nothing_was_written(repository: _Repository) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        written = the_addresses_asked_of(repository.post)

        if written:
            raise AssertionError(f"Expected nothing to be written, and {written} were.")

        return True

    return assertion


def _no_branch_was_created(repository: _Repository) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        created = _posted(repository, REFS)

        if created:
            raise AssertionError(
                f"Expected no branch to be created, {len(created)} was: {created}."
            )

        return True

    return assertion


def _posted(repository: _Repository, to: str) -> list[dict[str, Any]]:
    """Every body sent to one endpoint, in the order it was sent."""
    return [
        what_was_sent_in(made)
        for made in the_requests_to(repository.post)
        if str(made.url).endswith(to)
    ]


def _the_one(written: list[dict[str, Any]], what: str) -> dict[str, Any]:
    """The single body an endpoint was sent, or a failure naming how many it got.

    Most of what this module does happens exactly once, so "which one did you
    mean" is never the right question - a second tree or a second commit is the
    defect itself, and reading `[0]` would hide it.
    """
    if len(written) != 1:
        raise AssertionError(f"Expected one {what} to be written, got {len(written)}.")

    return written[0]


def _an_answer(body: dict[str, Any], status_code: int = 200) -> httpx2.Response:
    return httpx2.Response(status_code=status_code, json=body)


def _reading(commit: str, base_moved_to: str | None = None) -> Answers:
    """Answers the reads by the URL asked for rather than by their order.

    A list of canned responses has to be re-counted every time the module reads
    one more thing, and re-counted wrongly it passes a ref answer off as a
    commit - which is a green test for code that cannot work.

    `commit` is the base a fix is cut from, holding `SOME_BASE_TREE`. Where
    `base_moved_to` is given, the base branch has moved on to it, a commit
    holding another tree - answered, so that a fix cut from wherever the branch
    points would be cut from it. Any other branch is answered as GitHub answers
    a branch that does not exist, since the branch a fix is written to is
    looked for before it is created.
    """
    def answer(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)

        if base_moved_to is not None and url.endswith(f"/git/ref/heads/{SOME_BASE_BRANCH}"):
            return _an_answer({"object": {"sha": base_moved_to}})

        if "/git/ref/heads/" in url:
            return _an_answer({"message": NOTHING_THERE_SAID}, status_code=NOTHING_THERE_STATUS)

        if f"/git/commits/{commit}" in url:
            return _an_answer({"sha": commit, "tree": {"sha": SOME_BASE_TREE}})

        if base_moved_to is not None and f"/git/commits/{base_moved_to}" in url:
            return _an_answer({"sha": base_moved_to, "tree": {"sha": SOME_MOVED_TREE}})

        if url.endswith(f"{TREES}/{THE_WHOLE_BASE}"):
            return _an_answer(_a_listing())

        raise AssertionError(f"Nothing here reads [{url}].")

    return answer


def _an_entry(path: str, mode: str, sha: str = DONT_CARE_SHA) -> dict[str, Any]:
    """One entry of a listing, as GitHub names a file or a directory in one."""
    return {
        "path": path,
        "mode": mode,
        "type": "tree" if mode == DIRECTORY_MODE else "blob",
        "sha": sha
    }


def _a_listing(*entries: dict[str, Any], cut_short: bool = False) -> dict[str, Any]:
    return {"sha": DONT_CARE_SHA, "tree": list(entries), "truncated": cut_short}


def _reading_and_listing(listings: dict[str, dict[str, Any]], *, status_code: int = 200) -> Answers:
    """The reads, and each listing named answered with what is held under its
    address: `THE_WHOLE_BASE`, or a tree's own id where it is asked for one
    directory deep. One that is not named is not there."""
    answering = _reading(SOME_BASE_COMMIT)

    def answer(request: httpx2.Request) -> httpx2.Response:
        _, listed, asked_for = str(request.url).partition(f"{TREES}/")

        if not listed:
            return answering(request)

        if asked_for not in listings:
            return _an_answer({"message": NOTHING_THERE_SAID}, status_code=NOTHING_THERE_STATUS)

        return _an_answer(listings[asked_for], status_code=status_code)

    return answer


def _the_listings_asked_for_were(repository: _Repository, expected: list[str]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        asked_for = [address.split(f"{TREES}/")[1]
                     for address in the_addresses_asked_of(repository.get)
                     if f"{TREES}/" in address]

        if asked_for != expected:
            raise AssertionError(f"Expected the listings {expected} asked for, got {asked_for}.")

        return True

    return assertion


def _reading_but_refusing_the_commit(commit: str) -> Answers:
    answering = _reading(commit)

    def answer(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)

        if f"/git/commits/{commit}" in url:
            return _an_answer({"message": NOTHING_THERE_SAID_WHY}, status_code=NOTHING_THERE_STATUS)

        return answering(request)

    return answer


def _writing() -> Answers:
    """Answers the three writes by the URL written to, for the same reason."""
    def answer(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)

        if url.endswith(TREES):
            return _an_answer({"sha": SOME_WRITTEN_TREE}, status_code=201)

        if url.endswith(COMMITS):
            return _an_answer({"sha": SOME_WRITTEN_COMMIT}, status_code=201)

        if url.endswith(REFS):
            return _an_answer(
                {"ref": f"refs/heads/{DONT_CARE_BRANCH}"}, status_code=201
            )

        raise AssertionError(f"Nothing here writes to [{url}].")

    return answer


def _refusing(endpoint: str, *, status_code: int, saying: str) -> Answers:
    """A repository that answers every write but the one endpoint named."""
    answering = _writing()

    def answer(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)

        if url.endswith(endpoint):
            return _an_answer({"message": saying}, status_code=status_code)

        return answering(request)

    return answer


def _refusing_a_branch_that_exists() -> Answers:
    """A repository that answers every write but the branch, which it refuses
    as GitHub refuses a branch already there."""
    return _refusing(REFS, status_code=A_BRANCH_THAT_EXISTS_STATUS,
                     saying=A_BRANCH_THAT_EXISTS_SAID)


def _refused_as_existing_and_found_already(repository: _Repository,
                                           branch: str,
                                           *,
                                           at: str,
                                           whose_tree: str,
                                           base_moved_to: str | None = None) -> None:
    """`branch` there before anything was asked, at `at`, a commit whose tree
    is `whose_tree` - and a request to create it refused as one that exists.
    The base branch has moved on to `base_moved_to`, where one is given."""
    repository.post.side_effect = _refusing_a_branch_that_exists()
    repository.get.side_effect = _reading_and_finding_already(branch, at=at,
                                                              whose_tree=whose_tree,
                                                              base_moved_to=base_moved_to)


def _failing_once(endpoint: str,
                  *,
                  status_code: int,
                  answering: Answers | None = None) -> Answers:
    """A repository whose first request to the endpoint named fails, and which
    answers every other as `answering` does - a write, where that is not said."""
    answering = answering or _writing()
    failed: list[str] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)

        if url.endswith(endpoint) and not failed:
            failed.append(url)
            return _an_answer({}, status_code=status_code)

        return answering(request)

    return answer


def _reading_and_finding_once_created(repository: _Repository,
                                      branch: str,
                                      *,
                                      at: str) -> Answers:
    """The reads, and the branch named not there until it was asked for - and
    then found pointing at `at`, the commit this call wrote."""
    answering = _reading(SOME_BASE_COMMIT)

    def answer(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)

        if url.endswith(f"/git/ref/heads/{branch}") and _posted(repository, REFS):
            return _an_answer({"object": {"sha": at}})

        if url.endswith(f"/git/commits/{at}"):
            return _an_answer({"sha": at, "tree": {"sha": SOME_WRITTEN_TREE}})

        return answering(request)

    return answer


def _reading_and_finding_already(branch: str,
                                 *,
                                 at: str,
                                 whose_tree: str,
                                 base_moved_to: str | None = None) -> Answers:
    """The reads, and the branch named there before anything was asked -
    pointing at `at`, a commit whose tree is `whose_tree`."""
    answering = _reading(SOME_BASE_COMMIT, base_moved_to=base_moved_to)

    def answer(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)

        if url.endswith(f"/git/ref/heads/{branch}"):
            return _an_answer({"object": {"sha": at}})

        if url.endswith(f"/git/commits/{at}"):
            return _an_answer({"sha": at, "tree": {"sha": whose_tree}})

        return answering(request)

    return answer


def _written_times(repository: _Repository, to: str, times: int) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        written = _posted(repository, to)

        if len(written) != times:
            raise AssertionError(
                f"Expected [{to}] written {times} times, it was written {len(written)}."
            )

        return True

    return assertion


def _no_request_carried_a_credential(repository: _Repository) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        carried = [
            made.headers[AUTHORIZATION_HEADER]
            for made in [*the_requests_to(repository.get), *the_requests_to(repository.post)]
            if AUTHORIZATION_HEADER in made.headers
        ]

        if carried:
            raise AssertionError(
                f"Expected no request to carry a credential, {len(carried)} carried {carried}."
            )

        return True

    return assertion


class _Repository:
    def __init__(self) -> None:
        self.get = Mock()
        self.post = Mock()
        self.sleep: Any = create_autospec(time.sleep)

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        """What answers it: `get` a read, `post` a write."""
        return reads_and_writes(get=self.get, post=self.post)(request)


def a_repository_holding(commit: str) -> _Repository:
    """A repository holding `commit`, that answers every call successfully."""
    repository = _Repository()
    repository.get.side_effect = _reading(commit)
    repository.post.side_effect = _writing()

    return repository
