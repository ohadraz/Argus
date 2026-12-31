"""The pull request prose names, held to the one the record holds.

The record holds at most one pull request - the draft Code-Fix opened. So any
pull request prose names is that one, and is written by its name: a number of
its own is one it was handed by another run, as a replay's recording was by the
run that recorded it, and a document saying it names a pull request nobody can
open.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from fix_contract import OpenedPullRequest
from grounded_writing.pull_requests import the_pull_request_named

DONT_CARE_REPOSITORY_ADDRESS = "https://github.invalid/acme/shop"
DONT_CARE_BRANCH = "argus/fix-abc"

# The pull request the record holds, and Argus's name for it.
SOME_PULL_REQUEST_NUMBER = 1
SOME_PULL_REQUEST = OpenedPullRequest(
    number=SOME_PULL_REQUEST_NUMBER,
    url=f"{DONT_CARE_REPOSITORY_ADDRESS}/pull/{SOME_PULL_REQUEST_NUMBER}",
    branch=DONT_CARE_BRANCH)
ITS_NAME = f"PR #{SOME_PULL_REQUEST_NUMBER}"
# The pull request a replay's recording names: the one the recording run opened.
SOME_OTHER_RUNS_NUMBER = 356
SOME_OTHER_RUNS_REPOSITORY_ADDRESS = "https://github.com/acme/shop"

# Where a number that names no pull request sits beside the other run's.
DONT_CARE_ITEM_NUMBER = 4


@pytest.mark.unit
@pytest.mark.parametrize("named", [
    f"PR #{SOME_OTHER_RUNS_NUMBER}",
    f"pull request #{SOME_OTHER_RUNS_NUMBER}",
    f"Pull request #{SOME_OTHER_RUNS_NUMBER}",
    f"{SOME_OTHER_RUNS_REPOSITORY_ADDRESS}/pull/{SOME_OTHER_RUNS_NUMBER}"
], ids=["by-argus-s-name", "in-words", "in-words-opening-a-sentence", "by-its-address"])
def test_prose_naming_another_pull_request_names_the_record_s(named: str) -> None:
    # An executive overview was once replayed naming the recording run's draft.
    Scenario() \
        .when(
            lambda: the_pull_request_named(_a_draft_fix_awaiting_review(named),
                                           SOME_PULL_REQUEST)
        ) \
        .then(
            the_answer_was(_a_draft_fix_awaiting_review(ITS_NAME))
        )


@pytest.mark.unit
@pytest.mark.parametrize("before_its_number", ["-/merge_requests", "pull-requests"])
def test_an_address_is_known_by_the_word_the_record_s_own_host_puts_in_one(
    before_its_number: str
) -> None:
    # Known by one host's word alone, the other run's address would stand in the
    # document of a team on any other.
    the_record_s = OpenedPullRequest(
        number=SOME_PULL_REQUEST_NUMBER,
        url=f"{DONT_CARE_REPOSITORY_ADDRESS}/{before_its_number}/{SOME_PULL_REQUEST_NUMBER}",
        branch=DONT_CARE_BRANCH)
    another_run_s = (f"{SOME_OTHER_RUNS_REPOSITORY_ADDRESS}/{before_its_number}/"
                     f"{SOME_OTHER_RUNS_NUMBER}")

    Scenario() \
        .when(
            lambda: the_pull_request_named(_a_draft_fix_awaiting_review(another_run_s),
                                           the_record_s)
        ) \
        .then(
            the_answer_was(_a_draft_fix_awaiting_review(ITS_NAME))
        )


@pytest.mark.unit
def test_prose_naming_a_pull_request_where_the_record_holds_none_is_left_as_written() -> None:
    # Nothing here can say which one it meant.
    a_sentence_naming_one = _a_draft_fix_awaiting_review(f"PR #{SOME_OTHER_RUNS_NUMBER}")

    Scenario() \
        .when(
            lambda: the_pull_request_named(a_sentence_naming_one, None)
        ) \
        .then(
            the_answer_was(a_sentence_naming_one)
        )


@pytest.mark.unit
def test_a_number_naming_no_pull_request_is_left_as_written() -> None:
    # "#356" alone, or a ticket's number, is no pull request's name.
    a_sentence_of_other_numbers = (f"Ticket #{SOME_OTHER_RUNS_NUMBER} and item "
                                   f"#{DONT_CARE_ITEM_NUMBER} are open.")

    Scenario() \
        .when(
            lambda: the_pull_request_named(a_sentence_of_other_numbers, SOME_PULL_REQUEST)
        ) \
        .then(
            the_answer_was(a_sentence_of_other_numbers)
        )


def _a_draft_fix_awaiting_review(pull_request: str) -> str:
    return f"A draft fix, {pull_request}, awaits review."
