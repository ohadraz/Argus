"""Where a branch currently points (spec §11).

What the catch-up pass asks when nothing has told it anything. A push webhook
records where the repository went, but a deployment that has never received a
delivery - no tunnel, a webhook nobody configured, a secret that does not match
- has no record at all, and an index that waited to be told would then never be
built. Asking is what makes the catch-up pass level-triggered rather than
edge-triggered wearing a reconciler's name.

One call, one string. It is deliberately not a way to read anything: the
answer is a commit id, and everything that reads code at that commit is
elsewhere in this module.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import create_autospec

import httpx2
import pytest
from argus_testkit.assertions import (
    Assertion,
    all_of,
    an_error_was_raised,
    the_error_mentioned,
    the_logged_error_left_out,
)
from argus_testkit.scenario import Scenario, attempting
from code_host import RepositoryUnreadable
from code_host.github.heads import the_head_of

from code_host_test.framework.settings import DONT_CARE_REPOSITORY, some_settings

THE_DEPLOYED_BRANCH = "main"
THE_COMMIT_IT_POINTS_AT = "77296acf1d2b4e5a6c7d8e9f0a1b2c3d4e5f6a7b"

DONT_CARE_BRANCH = "main"


@pytest.mark.unit
def test_the_commit_a_branch_points_at_is_answered() -> None:
    repository = a_branch_at(THE_COMMIT_IT_POINTS_AT)

    Scenario() \
        .when(
            lambda: the_head_of(
                DONT_CARE_BRANCH, some_settings(), get=repository, repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_the_head_is(THE_COMMIT_IT_POINTS_AT))


@pytest.mark.unit
def test_a_branch_is_asked_for_as_a_branch_and_not_as_a_name() -> None:
    # A tag and a branch can carry the same name, and the API takes either
    # under a bare ref. Asked without saying which, a repository holding a
    # `main` tag from some release would have the index built at whatever that
    # tag froze rather than at what is deployed.
    repository = a_branch_at(THE_COMMIT_IT_POINTS_AT)

    Scenario() \
        .when(
            lambda: the_head_of(
                THE_DEPLOYED_BRANCH, some_settings(), get=repository,
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_the_request_ended_with(
            repository, f"/commits/heads/{THE_DEPLOYED_BRANCH}"
        ))


@pytest.mark.unit
def test_a_branch_that_could_not_be_read_is_refused_rather_than_answered() -> None:
    # Nothing sensible is available to answer instead. An empty string would
    # be compared against the indexed commit, differ from it, and have the
    # catch-up pass try to build an index at a commit that does not exist - every
    # pass, forever.
    refused = create_autospec(httpx2.get)
    refused.side_effect = httpx2.ConnectError("no route to host")

    Scenario() \
        .when(
            attempting(
                lambda: the_head_of(
                    DONT_CARE_BRANCH, some_settings(), get=refused, repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(an_error_was_raised(RepositoryUnreadable))


@pytest.mark.unit
def test_a_refused_read_is_said_without_the_password_in_github_s_address() -> None:
    # Said by what every read of GitHub says its failure with, so held here for them all.
    some_password = "kuki-password"
    settings = some_settings(f"http://bobi:{some_password}@github.invalid")

    def refusing(url: str, **dont_care: Any) -> httpx2.Response:
        return httpx2.Response(401, request=httpx2.Request("GET", url))

    Scenario() \
        .when(
            attempting(
                lambda: the_head_of(
                    DONT_CARE_BRANCH, settings, get=refusing, repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(all_of(
            an_error_was_raised(RepositoryUnreadable),
            the_error_mentioned("answered 401 Unauthorized"),
            the_logged_error_left_out(some_password)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("answer", [
    {}, {"sha": None}, {"sha": [THE_COMMIT_IT_POINTS_AT]}
], ids=["missing", "null", "not-text"])
def test_an_answer_that_names_no_commit_is_refused_by_the_field_that_should(
        answer: dict[str, Any]) -> None:
    # Read as text, a null is a head at the commit `None`: it differs from the
    # indexed one, so every pass would try to build an index at it. And the field
    # alone is said - what the answer held instead is not for a log.
    repository = create_autospec(httpx2.get)
    repository.return_value = httpx2.Response(
        status_code=200, json=answer, request=httpx2.Request("GET", "http://github.invalid/")
    )

    Scenario() \
        .when(
            attempting(
                lambda: the_head_of(
                    DONT_CARE_BRANCH, some_settings(), get=repository,
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(all_of(
            an_error_was_raised(RepositoryUnreadable),
            the_error_mentioned("GitHub's answer is not in the shape it documents at sha"),
            the_logged_error_left_out(THE_COMMIT_IT_POINTS_AT)
        ))


def _the_head_is(sha: str) -> Assertion[str]:
    def assertion(answered: str) -> bool:
        if answered != sha:
            raise AssertionError(f"Expected the head at [{sha}], got [{answered}].")

        return True

    return assertion


def _the_request_ended_with(repository: Any, path: str) -> Assertion[Any]:
    def assertion(dont_care_result: Any) -> bool:
        addressed = [made.args[0] for made in repository.call_args_list]

        if not any(url.endswith(path) for url in addressed):
            raise AssertionError(
                f"Expected a request ending [{path}], got {addressed}."
            )

        return True

    return assertion


def a_branch_at(sha: str) -> Any:
    """GitHub's answer for a branch: the commit it points at, among much else."""
    repository = create_autospec(httpx2.get)
    repository.return_value = httpx2.Response(
        status_code=200,
        json={"sha": sha, "commit": {"message": "a commit somebody pushed"}},
        request=httpx2.Request("GET", "http://github.invalid/")
    )

    return repository
