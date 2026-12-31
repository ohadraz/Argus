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
from unittest.mock import Mock

import httpx2
import pytest
from argus_testkit.assertions import (
    Assertion,
    all_of,
    an_error_was_raised,
    the_answer_was,
    the_error_mentioned,
    the_logged_error_left_out,
)
from argus_testkit.scenario import Scenario, attempting
from code_host import RepositoryUnreadable
from code_host.github.heads import the_head_of, the_looks_an_hour

from code_host_test.framework.requests import (
    an_api_over,
    the_addresses_asked_of,
    the_requests_to,
)
from code_host_test.framework.settings import DONT_CARE_REPOSITORY, some_settings

THE_DEPLOYED_BRANCH = "main"
THE_COMMIT_IT_POINTS_AT = "77296acf1d2b4e5a6c7d8e9f0a1b2c3d4e5f6a7b"

DONT_CARE_BRANCH = "main"

# What GitHub says an answer goes by, and its answer where it is still that one: no body,
# and nothing counted under a token.
SOME_ETAG = 'W/"some-answer"'
NOT_MODIFIED = httpx2.Response(status_code=304)


@pytest.mark.unit
def test_the_commit_a_branch_points_at_is_answered() -> None:
    repository = a_branch_at(THE_COMMIT_IT_POINTS_AT)

    Scenario() \
        .when(
            lambda: the_head_of(
                DONT_CARE_BRANCH, some_settings(), github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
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
                THE_DEPLOYED_BRANCH, some_settings(), github=an_api_over(repository),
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
    refused = Mock()
    refused.side_effect = httpx2.ConnectError("no route to host")

    Scenario() \
        .when(
            attempting(
                lambda: the_head_of(
                    DONT_CARE_BRANCH, some_settings(), github=an_api_over(refused),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(an_error_was_raised(RepositoryUnreadable))


@pytest.mark.unit
def test_a_refused_read_is_said_without_the_password_in_github_s_address() -> None:
    # Said by what every read of GitHub says its failure with, so held here for them all.
    some_password = "kuki-password"
    settings = some_settings(f"http://bobi:{some_password}@github.invalid", read_token="")

    refusing = Mock(return_value=httpx2.Response(401))

    Scenario() \
        .when(
            attempting(
                lambda: the_head_of(
                    DONT_CARE_BRANCH, settings, github=an_api_over(refusing),
                    repository=DONT_CARE_REPOSITORY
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
    repository = Mock()
    repository.return_value = httpx2.Response(status_code=200, json=answer)

    Scenario() \
        .when(
            attempting(
                lambda: the_head_of(
                    DONT_CARE_BRANCH, some_settings(), github=an_api_over(repository),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(all_of(
            an_error_was_raised(RepositoryUnreadable),
            the_error_mentioned("GitHub's answer is not in the shape it documents at sha"),
            the_logged_error_left_out(THE_COMMIT_IT_POINTS_AT)
        ))


@pytest.mark.unit
def test_a_branch_asked_after_again_is_asked_for_only_if_it_has_moved() -> None:
    # The loop that keeps the index asks on every pass. Under a token GitHub counts no
    # answer of "not modified", so an idle day costs none of the hour's requests, which
    # an incident reads out of too.
    github = Mock(side_effect=[an_answer_at(THE_COMMIT_IT_POINTS_AT, etag=SOME_ETAG),
                               NOT_MODIFIED])
    api = an_api_over(github)

    Scenario() \
        .given(the_head_of(DONT_CARE_BRANCH, some_settings(), github=api,
                           repository=DONT_CARE_REPOSITORY)) \
        .when(lambda: the_head_of(DONT_CARE_BRANCH, some_settings(), github=api,
                                  repository=DONT_CARE_REPOSITORY)) \
        .then(all_of(
            _the_head_is(THE_COMMIT_IT_POINTS_AT),
            _each_was_asked_unless_it_was_still(github, [None, SOME_ETAG])
        ))


@pytest.mark.unit
def test_a_branch_that_moved_is_answered_where_it_moved_to_and_asked_by_that_after() -> None:
    a_later_etag = 'W/"a-later-answer"'
    a_later_commit = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"
    github = Mock(side_effect=[an_answer_at(THE_COMMIT_IT_POINTS_AT, etag=SOME_ETAG),
                               an_answer_at(a_later_commit, etag=a_later_etag),
                               NOT_MODIFIED])
    api = an_api_over(github)

    def asked() -> str:
        return the_head_of(DONT_CARE_BRANCH, some_settings(), github=api,
                           repository=DONT_CARE_REPOSITORY)

    Scenario() \
        .given(asked(), asked()) \
        .when(asked) \
        .then(all_of(
            _the_head_is(a_later_commit),
            _each_was_asked_unless_it_was_still(github, [None, SOME_ETAG, a_later_etag])
        ))


@pytest.mark.unit
def test_one_branch_is_never_asked_after_by_another_s_answer() -> None:
    # Asked by it, a branch of the same commit could be answered "not modified", and be
    # read as pointing where the other does.
    github = Mock(side_effect=[an_answer_at(THE_COMMIT_IT_POINTS_AT, etag=SOME_ETAG),
                               an_answer_at(THE_COMMIT_IT_POINTS_AT, etag=SOME_ETAG)])
    api = an_api_over(github)

    Scenario() \
        .given(the_head_of("some-branch", some_settings(), github=api,
                           repository=DONT_CARE_REPOSITORY)) \
        .when(lambda: the_head_of("another-branch", some_settings(), github=api,
                                  repository=DONT_CARE_REPOSITORY)) \
        .then(_each_was_asked_unless_it_was_still(github, [None, None]))


@pytest.mark.unit
@pytest.mark.parametrize(("api_url", "token", "looks"), [
    ("https://api.github.com", "", 60),
    ("https://api.github.com/", "", 60),
    ("https://api.github.com", "some-token", None),
    ("https://github.some-company.invalid/api/v3", "", None)
], ids=["no-token", "no-token-and-a-slash", "a-token", "an-address-of-its-operator-s"])
def test_an_unmoved_branch_is_counted_only_where_github_is_asked_without_a_token(
        api_url: str, token: str, looks: int | None) -> None:
    Scenario() \
        .given(settings := some_settings(api_url, read_token=token)) \
        .when(lambda: the_looks_an_hour(settings)) \
        .then(the_answer_was(looks))


def _each_was_asked_unless_it_was_still(github: Mock,
                                        etags: list[str | None]) -> Assertion[Any]:
    """Each request, by the answer it named as the one it had - `None` where it named
    none."""
    def assertion(dont_care_result: Any) -> bool:
        named = [each.headers.get("If-None-Match") for each in the_requests_to(github)]

        if named != etags:
            raise AssertionError(
                f"Expected the requests to name {etags} as the answers already held, "
                f"got {named}."
            )

        return True

    return assertion


def _the_head_is(sha: str) -> Assertion[str]:
    def assertion(answered: str) -> bool:
        if answered != sha:
            raise AssertionError(f"Expected the head at [{sha}], got [{answered}].")

        return True

    return assertion


def _the_request_ended_with(repository: Mock, path: str) -> Assertion[Any]:
    def assertion(dont_care_result: Any) -> bool:
        addressed = the_addresses_asked_of(repository)

        if not any(url.endswith(path) for url in addressed):
            raise AssertionError(
                f"Expected a request ending [{path}], got {addressed}."
            )

        return True

    return assertion


def an_answer_at(sha: str, etag: str) -> httpx2.Response:
    """GitHub's answer for a branch, and what that answer goes by."""
    return httpx2.Response(status_code=200, headers={"ETag": etag}, json={"sha": sha})


def a_branch_at(sha: str) -> Mock:
    """GitHub's answer for a branch: the commit it points at, among much else."""
    repository = Mock()
    repository.return_value = httpx2.Response(
        status_code=200,
        json={"sha": sha, "commit": {"message": "a commit somebody pushed"}}
    )

    return repository
