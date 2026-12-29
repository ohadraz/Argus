"""One service's repository at one commit, as Code-Fix reads it.

A read names only what it reads, so what it is made of - which service's
repository, and at which commit - is held here once: a fix reads two commits of
one repository, and a read of the wrong one is a claim about code that never ran.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import cast
from unittest.mock import Mock, call, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    attempting,
    the_answer_was,
    the_same_error_reached_the_caller,
)
from codefix_agent.repository_at import RepositoryAt
from codefix_agent.retrieval import (
    BranchMembership,
    CodeOutsideReader,
    FileLister,
    FileReader,
    IndexNotice,
    MeaningSearcher,
    SourceSearcher,
)
from fix_contract import CodeOutsideThePatch, SourceSearched

from codefix_agent_test.framework.repository import ReadersGiven, a_repository_at

SOME_SERVICE = "payments"
SOME_COMMIT = "8c1d4b07a2e95f3360d1c4e8b7a9f20e51d6c3a4"
SOME_OTHER_COMMIT = "53f02e9f6cb774f7f5869637bcc879941dcbc82d"
SOME_PATH = "src/io_shop/spend_summary.py"
SOME_CONTENT = "DIVISOR = 0\n"
SOME_QUERY = "DIVISOR"
SOME_DESCRIPTION = "where the monthly average is divided"
SOME_PATCH = {SOME_PATH: "DIVISOR = 1\n"}
WHAT_A_SEARCH_FOUND = SourceSearched(found=[f"{SOME_PATH}:1: DIVISOR = 0"], said=None)
WHAT_IS_OUTSIDE = CodeOutsideThePatch(uses=[], defined={}, gone={}, unread=[])


@pytest.mark.unit
@pytest.mark.parametrize(("asked", "reader", "protocol", "of_what", "answer"), [
    pytest.param(lambda repository: repository.paths(),
                 "list_files", FileLister, (), [SOME_PATH], id="its-paths"),
    pytest.param(lambda repository: repository.file(SOME_PATH),
                 "read_file", FileReader, (SOME_PATH,), SOME_CONTENT, id="a-file"),
    pytest.param(lambda repository: repository.lines_matching(SOME_QUERY),
                 "search", SourceSearcher, (SOME_QUERY,), WHAT_A_SEARCH_FOUND, id="a-search"),
    pytest.param(lambda repository: repository.passages_like(SOME_DESCRIPTION),
                 "search_by_meaning", MeaningSearcher, (SOME_DESCRIPTION,),
                 WHAT_A_SEARCH_FOUND, id="a-search-by-meaning"),
    pytest.param(lambda repository: repository.code_outside(SOME_PATCH),
                 "code_outside", CodeOutsideReader, (SOME_PATCH,), WHAT_IS_OUTSIDE,
                 id="the-code-outside-a-patch"),
    pytest.param(lambda repository: repository.index_notice(),
                 "index_notice", IndexNotice, (), "note: the index is behind.",
                 id="what-is-said-of-its-index")
])
def test_each_read_is_one_read_of_the_service_at_the_commit(
        asked: Callable[[RepositoryAt], object], reader: str, protocol: type,
        of_what: tuple[object, ...], answer: object) -> None:
    a_reader = create_autospec(protocol, instance=True, return_value=answer)
    a_repository = a_repository_at(SOME_COMMIT, service=SOME_SERVICE,
                                   **cast(ReadersGiven, {reader: a_reader}))

    Scenario() \
        .when(lambda: asked(a_repository)) \
        .then(all_of(the_answer_was(answer),
                     _it_was_asked_once(a_reader, *of_what, SOME_COMMIT)))


@pytest.mark.unit
def test_whether_it_holds_a_revision_is_asked_of_the_commit_about_the_revision() -> None:
    # Two commits side by side: the other way round it asks whether what ran
    # contains what was read, which is seldom so and says nothing.
    contains = create_autospec(BranchMembership, instance=True, return_value=True)
    a_repository = a_repository_at(SOME_COMMIT, service=SOME_SERVICE, contains=contains)

    Scenario() \
        .when(lambda: a_repository.holds(SOME_OTHER_COMMIT)) \
        .then(all_of(the_answer_was(expected=True),
                     _it_was_asked_once(contains, SOME_COMMIT, SOME_OTHER_COMMIT)))


@pytest.mark.unit
def test_the_repository_at_another_commit_is_read_there() -> None:
    read_file = create_autospec(FileReader, instance=True, return_value=SOME_CONTENT)
    a_repository = a_repository_at(SOME_COMMIT, service=SOME_SERVICE, read_file=read_file)

    Scenario() \
        .when(lambda: a_repository.at(SOME_OTHER_COMMIT).file(SOME_PATH)) \
        .then(all_of(the_answer_was(SOME_CONTENT),
                     _it_was_asked_once(read_file, SOME_PATH, SOME_OTHER_COMMIT)))


@pytest.mark.unit
def test_a_read_that_fails_is_raised_as_it_came() -> None:
    # What a failure means is each caller's to say: a tool's answer to the model,
    # a paragraph left out, a file not compared.
    some_failure = ConnectionError("no route to the read tier")
    read_file = create_autospec(FileReader, instance=True, side_effect=some_failure)
    a_repository = a_repository_at(SOME_COMMIT, service=SOME_SERVICE, read_file=read_file)

    Scenario() \
        .when(attempting(lambda: a_repository.file(SOME_PATH))) \
        .then(the_same_error_reached_the_caller(some_failure))


def _it_was_asked_once(reader: Mock, *of_what: object) -> Assertion[object]:
    """One call of `reader`, about `of_what`, for the service."""
    def assertion(dont_care_answer: object) -> bool:
        expected = [call(*of_what, service=SOME_SERVICE)]

        if reader.call_args_list != expected:
            raise AssertionError(f"Expected one read, {expected}, got {reader.call_args_list}.")

        return True

    return assertion
