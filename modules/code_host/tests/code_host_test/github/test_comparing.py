"""What changed between two commits, as paths (spec §11).

The question a catch-up pass asks so it does not have to consider a repository
entire. Everything unchanged is already in the index under an id derived from
what it says, so a full pass embeds nothing it has seen before - but it still
asks the store, once per file, whether it holds it. At forty files that is
free; at a hundred thousand it is a hundred thousand round trips a cycle, and
this is what turns them into the handful that moved.

Two answers that are not the same and must never be confused: nothing changed,
and I cannot tell you what changed. GitHub lists at most three hundred files
for a comparison and says nothing about having stopped there, so a list at that
ceiling is not a list - and a caller handed it as though it were would index
three hundred files and leave the rest of a large push silently unindexed.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any
from unittest.mock import Mock

import httpx2
import pytest
from argus_testkit.assertions import (
    Assertion,
    all_of,
    an_error_was_raised,
    the_answer_was,
    the_error_mentioned,
)
from argus_testkit.scenario import Scenario, attempting
from code_host import RepositoryUnreadable
from code_host.github.comparing import (
    MOST_FILES_A_COMPARISON_LISTS,
    paths_changed_between,
)

from code_host_test.framework.refusals import a_refusal_of
from code_host_test.framework.requests import an_api_over, the_addresses_asked_of
from code_host_test.framework.settings import DONT_CARE_REPOSITORY, some_settings
from code_host_test.framework.waiting import it_waited_for_an_answer_for

AN_EARLIER_COMMIT = "3f1b9d2c8a7e6f5d4c3b2a1908f7e6d5c4b3a291"
THE_COMMIT_PUSHED = "77296acf1d2b4e5a6c7d8e9f0a1b2c3d4e5f6a7b"

DONT_CARE_BASE = AN_EARLIER_COMMIT
DONT_CARE_HEAD = THE_COMMIT_PUSHED

SOME_FILE_EDITED = "src/io_shop/spend_summary.py"
SOME_FILE_ADDED = "src/io_shop/discounts.py"
SOME_FILE_DELETED = "src/io_shop/old_discounts.py"
SOME_FILE_RENAMED_FROM = "src/io_shop/summaries.py"
SOME_FILE_RENAMED_TO = "src/io_shop/spending.py"

# How long GitHub is given to answer a request that names no longer wait: the client's
# own bound, which it opens under and no module here says again.
WHAT_ANY_REQUEST_WAITS_SECONDS = 10.0

# A template rather than a path: the only test that uses it wants three
# hundred distinct files and cares about nothing else about them.
A_NUMBERED_MODULE = "src/io_shop/module_{number}.py"


@pytest.mark.unit
def test_a_comparison_of_paths_is_waited_for_as_long_as_one_may_take() -> None:
    compared = a_comparison_of()

    Scenario() \
        .when(
            lambda: paths_changed_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(it_waited_for_an_answer_for(compared, WHAT_ANY_REQUEST_WAITS_SECONDS))


@pytest.mark.unit
def test_the_files_a_comparison_names_come_back_as_paths() -> None:
    compared = a_comparison_of(
        {"filename": SOME_FILE_EDITED, "status": "modified"},
        {"filename": SOME_FILE_ADDED, "status": "added"}
    )

    Scenario() \
        .when(
            lambda: paths_changed_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_the_paths_changed_are([
            SOME_FILE_EDITED, SOME_FILE_ADDED
        ]))


@pytest.mark.unit
def test_a_file_that_was_deleted_is_named_so_it_can_be_forgotten() -> None:
    # The path is what a re-index is driven by, and a deleted file is the one
    # case that has no source to re-read. Left out, its passages stay in the
    # store and go on being retrieved for code that is not there any more.
    compared = a_comparison_of(
        {"filename": SOME_FILE_DELETED, "status": "removed"}
    )

    Scenario() \
        .when(
            lambda: paths_changed_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_the_paths_changed_are([SOME_FILE_DELETED]))


@pytest.mark.unit
def test_a_renamed_file_names_both_where_it_was_and_where_it_is() -> None:
    # A rename is a deletion and an addition wearing one entry. Named only by
    # its new path, the passages under the old one are never forgotten - and
    # the index answers with a file the repository no longer has.
    compared = a_comparison_of({
        "filename": SOME_FILE_RENAMED_TO,
        "status": "renamed",
        "previous_filename": SOME_FILE_RENAMED_FROM
    })

    Scenario() \
        .when(
            lambda: paths_changed_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_the_paths_changed_are([
            SOME_FILE_RENAMED_TO, SOME_FILE_RENAMED_FROM
        ]))


@pytest.mark.unit
def test_two_commits_with_nothing_between_them_changed_nothing() -> None:
    # An empty list is an answer: there is no work. Distinct from not being
    # able to say, which is the next test and means the opposite.
    compared = a_comparison_of()

    Scenario() \
        .when(
            lambda: paths_changed_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_the_paths_changed_are([]))


@pytest.mark.unit
def test_a_comparison_too_large_to_list_says_it_cannot_say() -> None:
    # THE ONE THAT MATTERS ON A BIG PUSH. GitHub lists at most three hundred
    # files for a comparison and gives no flag saying it stopped - the answer
    # arrives well-formed, complete-looking and short. Read as complete, a
    # rebase or a formatting sweep leaves most of the repository unindexed
    # while the watermark records the index as current.
    compared = a_comparison_of(*(
        {"filename": A_NUMBERED_MODULE.format(number=number), "status": "modified"}
        for number in range(MOST_FILES_A_COMPARISON_LISTS)
    ))

    Scenario() \
        .when(
            lambda: paths_changed_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_nothing_can_be_said_about_what_changed())


@pytest.mark.unit
def test_a_comparison_that_could_not_be_made_raises() -> None:
    # Not an empty list. "Nothing changed" would have the catch-up pass record
    # the index as current over passages nobody updated, which is the one
    # outcome the watermark exists to prevent.
    refused = Mock()
    refused.side_effect = httpx2.ConnectError("no route to host")

    Scenario() \
        .when(
            attempting(
                lambda: paths_changed_between(
                    DONT_CARE_BASE,
                    DONT_CARE_HEAD,
                    some_settings(),
                    github=an_api_over(refused),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(an_error_was_raised(RepositoryUnreadable))


@pytest.mark.unit
def test_a_commit_the_repository_does_not_hold_says_it_cannot_say() -> None:
    # GitHub answers a comparison naming a commit it does not hold with 404 -
    # the commit the index was last brought to, once the history it sat on was
    # rewritten and collected, or the repository made again. Raised, every
    # pass after it fails the same way and the index never catches up; the
    # whole repository reconsidered is the way back. A repository that cannot
    # be read at all still fails, on the first file that pass reads.
    unheld = a_refusal_of(HTTPStatus.NOT_FOUND)

    Scenario() \
        .when(
            lambda: paths_changed_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(unheld),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_nothing_can_be_said_about_what_changed())


@pytest.mark.unit
def test_a_comparison_refused_for_any_other_reason_raises() -> None:
    # Only a commit not held is a question with no answer. A server failing is
    # one with an answer nobody got, and the next pass asks again.
    refused = a_refusal_of(HTTPStatus.INTERNAL_SERVER_ERROR)

    Scenario() \
        .when(
            attempting(
                lambda: paths_changed_between(
                    DONT_CARE_BASE,
                    DONT_CARE_HEAD,
                    some_settings(),
                    github=an_api_over(refused),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(an_error_was_raised(RepositoryUnreadable))


@pytest.mark.unit
def test_the_comparison_asked_for_is_the_one_between_the_two_commits() -> None:
    # Ordered, and it matters: reversed, the comparison describes undoing the
    # push rather than making it.
    compared = a_comparison_of()

    Scenario() \
        .when(
            lambda: paths_changed_between(
                AN_EARLIER_COMMIT,
                THE_COMMIT_PUSHED,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_the_request_ended_with(
            compared, f"/compare/{AN_EARLIER_COMMIT}...{THE_COMMIT_PUSHED}"
        ))


@pytest.mark.unit
def test_two_commits_on_different_lines_name_what_either_side_changed() -> None:
    # A comparison lists what the head changed since the two parted, and a
    # force-push that dropped the base's side lists nothing of it - so the
    # passages for what it dropped were left standing, and the index recorded
    # itself current over them. Asked the other way round too, every path that
    # can differ is named.
    compared = two_comparisons(
        {"status": "diverged", "files": [{"filename": SOME_FILE_ADDED, "status": "added"}]},
        {"status": "diverged", "files": [{"filename": SOME_FILE_EDITED,
                                          "status": "modified"}]})

    Scenario() \
        .when(
            lambda: paths_changed_between(
                AN_EARLIER_COMMIT,
                THE_COMMIT_PUSHED,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(all_of(
            _the_paths_changed_are([SOME_FILE_ADDED, SOME_FILE_EDITED]),
            _the_request_ended_with(compared,
                                    f"/compare/{THE_COMMIT_PUSHED}...{AN_EARLIER_COMMIT}")
        ))


@pytest.mark.unit
def test_a_side_too_large_to_list_says_it_cannot_say() -> None:
    # Either side cut off is a list that is not one.
    compared = two_comparisons(
        {"status": "behind", "files": []},
        {"status": "ahead", "files": [
            {"filename": A_NUMBERED_MODULE.format(number=number), "status": "modified"}
            for number in range(MOST_FILES_A_COMPARISON_LISTS)
        ]})

    Scenario() \
        .when(
            lambda: paths_changed_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_nothing_can_be_said_about_what_changed())


@pytest.mark.unit
def test_a_push_ahead_of_the_last_one_is_one_comparison() -> None:
    compared = a_comparison_of({"filename": SOME_FILE_EDITED, "status": "modified"})

    Scenario() \
        .when(
            lambda: paths_changed_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_only_one_comparison_was_asked(compared))


@pytest.mark.unit
@pytest.mark.parametrize(("answer", "place"), [
    ({"files": [{"filename": SOME_FILE_EDITED, "status": "modified"}]}, "status"),
    ({"status": None, "files": [{"filename": SOME_FILE_EDITED, "status": "modified"}]}, "status"),
    ({"status": "ahead", "files": [{"status": "modified"}]}, "files.0.filename"),
    ({"status": "ahead", "files": [{"filename": None, "status": "modified"}]},
     "files.0.filename")
], ids=["no-relation", "a-null-relation", "a-file-with-no-name", "a-file-with-a-null-name"])
def test_a_comparison_missing_what_says_what_changed_is_refused(answer: dict[str, Any],
                                                                place: str) -> None:
    # Read past, each leaves passages standing that the push changed: the other
    # side is never asked for, or a file that changed is never named - and the
    # index is recorded as current over them.
    compared = Mock()
    compared.return_value = httpx2.Response(status_code=200, json=answer)

    Scenario() \
        .when(
            attempting(
                lambda: paths_changed_between(
                    DONT_CARE_BASE,
                    DONT_CARE_HEAD,
                    some_settings(),
                    github=an_api_over(compared),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(all_of(
            an_error_was_raised(RepositoryUnreadable),
            the_error_mentioned(f"GitHub's answer is not in the shape it documents at {place}")
        ))


@pytest.mark.unit
def test_a_file_listed_with_no_status_is_refused() -> None:
    # GitHub documents a status on every file. Nothing here reads it, and an answer
    # without one is still not the answer GitHub documents.
    compared = a_comparison_of({"filename": SOME_FILE_EDITED})

    Scenario() \
        .when(
            attempting(
                lambda: paths_changed_between(
                    DONT_CARE_BASE,
                    DONT_CARE_HEAD,
                    some_settings(),
                    github=an_api_over(compared),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(all_of(
            an_error_was_raised(RepositoryUnreadable),
            the_error_mentioned("GitHub's answer is not in the shape it documents at "
                                "files.0.status")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("relation", ["ahead", "diverged"])
def test_a_comparison_with_no_list_of_files_says_it_cannot_say(relation: str) -> None:
    # GitHub may leave the list out, which is not a list of none: taken for one,
    # the index is recorded as current over whatever the push changed.
    compared = two_comparisons({"status": relation}, {"status": "ahead", "files": []})

    Scenario() \
        .when(
            lambda: paths_changed_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_nothing_can_be_said_about_what_changed())


@pytest.mark.unit
def test_a_push_that_went_back_names_the_other_side_with_no_list_of_its_own() -> None:
    # A head behind its base changed nothing since the two parted, so the list
    # that is missing is one of none.
    compared = two_comparisons(
        {"status": "behind"},
        {"status": "ahead",
         "files": [{"filename": SOME_FILE_EDITED, "status": "modified"}]}
    )

    Scenario() \
        .when(
            lambda: paths_changed_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_the_paths_changed_are([SOME_FILE_EDITED]))


@pytest.mark.unit
def test_an_other_side_with_no_list_of_files_says_it_cannot_say() -> None:
    compared = two_comparisons({"status": "behind", "files": []}, {"status": "ahead"})

    Scenario() \
        .when(
            lambda: paths_changed_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_nothing_can_be_said_about_what_changed())


@pytest.mark.unit
def test_a_commit_compared_with_itself_changed_nothing_with_no_list_to_say_so() -> None:
    compared = Mock()
    compared.return_value = httpx2.Response(status_code=200, json={"status": "identical"})

    Scenario() \
        .when(
            lambda: paths_changed_between(
                AN_EARLIER_COMMIT,
                AN_EARLIER_COMMIT,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_the_paths_changed_are([]))


@pytest.mark.unit
@pytest.mark.parametrize(("first", "second"), [
    ({"status": "ahead", "files": None}, {}),
    ({"status": "identical", "files": None}, {}),
    ({"status": "ahead", "files": {}}, {}),
    ({"status": "behind", "files": []}, {"status": "ahead", "files": None})
], ids=["a-null", "a-null-between-one-commit-and-itself", "an-object", "a-null-on-the-other-side"])
def test_a_comparison_whose_files_are_no_list_is_refused(first: dict[str, Any],
                                                         second: dict[str, Any]) -> None:
    # A list GitHub left out is documented; anything else in its place is not.
    compared = two_comparisons(first, second)

    Scenario() \
        .when(
            attempting(
                lambda: paths_changed_between(
                    DONT_CARE_BASE,
                    DONT_CARE_HEAD,
                    some_settings(),
                    github=an_api_over(compared),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(all_of(
            an_error_was_raised(RepositoryUnreadable),
            the_error_mentioned("GitHub's answer is not in the shape it documents at files")
        ))


def _the_paths_changed_are(paths: list[str]) -> Assertion[list[str] | None]:
    """Which files a pass has to reconsider, and no others."""
    def assertion(changed: list[str] | None) -> bool:
        if changed is None or sorted(changed) != sorted(paths):
            raise AssertionError(f"Expected the paths {sorted(paths)}, got {changed}.")

        return True

    return assertion


def _nothing_can_be_said_about_what_changed() -> Assertion[list[str] | None]:
    """The answer that means "consider the whole repository"."""
    def assertion(changed: list[str] | None) -> bool:
        if changed is not None:
            raise AssertionError(
                f"Expected no answer about what changed, got {changed}."
            )

        return True

    return assertion


def _the_request_ended_with(compared: Mock, path: str) -> Assertion[Any]:
    def assertion(dont_care_result: Any) -> bool:
        addressed = the_addresses_asked_of(compared)

        if not any(url.endswith(path) for url in addressed):
            raise AssertionError(
                f"Expected a request ending [{path}], got {addressed}."
            )

        return True

    return assertion


@pytest.mark.unit
def test_the_paths_changed_are_answered_whatever_became_of_the_file() -> None:
    # The index reads no status, so a word GitHub has newly come to use may not stop it.
    compared = a_comparison_of({"filename": SOME_FILE_EDITED, "status": "dont-care-word"})

    Scenario() \
        .when(
            lambda: paths_changed_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(the_answer_was([SOME_FILE_EDITED]))


def a_comparison_of(*files: dict[str, str]) -> Mock:
    """GitHub's answer for two commits, the second ahead of the first, carrying
    the entries it lists."""
    compared = Mock()
    compared.return_value = httpx2.Response(
        status_code=200,
        json={"status": "ahead", "files": list(files)}
    )

    return compared


def two_comparisons(first: dict[str, Any], second: dict[str, Any]) -> Mock:
    """GitHub's answers for the comparison asked, then for the same two commits
    the other way round."""
    compared = Mock()
    compared.side_effect = [
        httpx2.Response(status_code=200, json=answer)
        for answer in (first, second)
    ]

    return compared


def _only_one_comparison_was_asked(compared: Mock) -> Assertion[Any]:
    def assertion(dont_care_result: Any) -> bool:
        if compared.call_count != 1:
            raise AssertionError(
                f"Expected one comparison, and {compared.call_count} were asked: "
                f"{the_addresses_asked_of(compared)}."
            )

        return True

    return assertion
