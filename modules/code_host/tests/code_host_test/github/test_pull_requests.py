"""Opening the draft pull request a code fix is proposed as (spec §7.4, §13).

The one write whose guardrail is what it *cannot* do. A pull request
Argus opened is a proposal; a pull request merged is a deploy, and that is the
line the autonomy tiers are drawn at - so the thing asserted hardest here is
that what gets opened is a draft, every time and with no parameter that could
make it anything else.

It can be asked twice: a call whose answer was lost on its way back to the walk
is asked again over a new session, and by then the pull request is open. So
what is open from the branch is looked for before one is asked for, every time.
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
    the_error_mentioned,
    the_logged_error_left_out,
)
from argus_testkit.logs import one_record_was_logged
from argus_testkit.scenario import Scenario, attempting, calling
from code_host import PullRequestNotOpened
from code_host.github.pull_requests import open_pull_request
from core import AUTHORIZATION_HEADER, BEARER_SCHEME

from code_host_test.framework.assertions import the_error_did_not_mention
from code_host_test.framework.requests import (
    Answers,
    an_api_over,
    reads_and_writes,
    the_last_request_to,
    the_requests_to,
    what_was_sent_in,
)
from code_host_test.framework.settings import DONT_CARE_REPOSITORY, some_repository_settings

DONT_CARE_BRANCH = "dont-care-branch"
DONT_CARE_BASE = "main"
DONT_CARE_TITLE = "dont care title"
DONT_CARE_BODY = "dont care body"

# Retries - tries after the first - for the cases where a pull request is asked
# for again.
SOME_RETRIES = 2
# A request GitHub failed once is made twice: the try it failed, and the next.
THE_FAILED_TRY_AND_THE_NEXT = 2


@pytest.mark.unit
def test_a_fix_is_proposed_from_its_own_branch_against_the_one_it_fixes() -> None:
    some_branch = "argus/fix-monthly-spend-divisor"
    some_base = "main"
    repository = a_repository_that_opens_pull_requests()

    Scenario() \
        .when(
            lambda: open_pull_request(
                head_branch=some_branch,
                base_branch=some_base,
                title=DONT_CARE_TITLE,
                body=DONT_CARE_BODY,
                settings=some_repository_settings(),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _the_request_asked_to_merge(repository, some_branch, into=some_base)
            )
        )


@pytest.mark.unit
def test_a_proposed_fix_is_opened_as_a_draft() -> None:
    # The guardrail, and the reason this module exists rather than a general
    # "call GitHub" tool: a draft cannot be merged by clicking once, so the step
    # from proposal to deploy stays a thing a human does deliberately (§13).
    # There is no parameter for this - it is not the caller's to decide.
    repository = a_repository_that_opens_pull_requests()

    Scenario() \
        .when(
            lambda: open_pull_request(
                head_branch=DONT_CARE_BRANCH,
                base_branch=DONT_CARE_BASE,
                title=DONT_CARE_TITLE,
                body=DONT_CARE_BODY,
                settings=some_repository_settings(),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _the_request_body_said(repository, "draft", expected=True)
            )
        )


@pytest.mark.unit
def test_a_proposed_fix_carries_the_words_it_was_given() -> None:
    # A human is the whole audience for a draft nobody may merge. A PR that
    # arrived titled by this module rather than by the agent that reasoned about
    # the fault would be a proposal with its reasoning stripped off.
    some_title = "fix: the monthly figure divides by an empty month"
    some_body = "Traced from incident 41: `total_this_month_cents // 0`."
    repository = a_repository_that_opens_pull_requests()

    Scenario() \
        .when(
            lambda: open_pull_request(
                head_branch=DONT_CARE_BRANCH,
                base_branch=DONT_CARE_BASE,
                title=some_title,
                body=some_body,
                settings=some_repository_settings(),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _the_request_body_said(repository, "title", some_title),
                _the_request_body_said(repository, "body", some_body)
            )
        )


@pytest.mark.unit
def test_a_proposed_fix_addresses_the_repository_it_is_proposed_to() -> None:
    some_repository = "io-shop/argus-target-service"
    some_api_url = "https://api.github.invalid"
    repository = a_repository_that_opens_pull_requests()

    Scenario() \
        .when(
            lambda: open_pull_request(
                head_branch=DONT_CARE_BRANCH,
                base_branch=DONT_CARE_BASE,
                title=DONT_CARE_TITLE,
                body=DONT_CARE_BODY,
                settings=some_repository_settings(api_url=some_api_url),
                github=an_api_over(repository),
                repository=some_repository
            )
        ) \
        .then(
            all_of(
                _the_request_went_to(
                    repository, f"{some_api_url}/repos/{some_repository}/pulls"
                )
            )
        )


@pytest.mark.unit
def test_a_proposed_fix_is_written_under_the_credential_that_can_write() -> None:
    # Scoped to the target service's repository alone (§15.1): Argus proposes
    # changes to the shop, never to itself. A credential that could reach this
    # repo would make that a matter of what the agent chose to type.
    some_token = "ghp_some-repository-token"
    repository = a_repository_that_opens_pull_requests()

    Scenario() \
        .when(
            lambda: open_pull_request(
                head_branch=DONT_CARE_BRANCH,
                base_branch=DONT_CARE_BASE,
                title=DONT_CARE_TITLE,
                body=DONT_CARE_BODY,
                settings=some_repository_settings(token=some_token),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _the_request_was_authorized_with(repository, f"{BEARER_SCHEME} {some_token}")
            )
        )


@pytest.mark.unit
def test_a_pull_request_opened_with_no_credential_configured_carries_none() -> None:
    # GitHub then refuses it in its own words. "Bearer" with nothing after it
    # is refused before the request leaves, in words that name no credential.
    repository = a_repository_that_opens_pull_requests()

    Scenario() \
        .when(
            lambda: open_pull_request(
                head_branch=DONT_CARE_BRANCH,
                base_branch=DONT_CARE_BASE,
                title=DONT_CARE_TITLE,
                body=DONT_CARE_BODY,
                settings=some_repository_settings(token=""),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _the_request_was_authorized_with(repository, None)
            )
        )


@pytest.mark.unit
def test_an_opened_pull_request_carries_where_a_human_can_read_it() -> None:
    # The number and the link are the whole point of the return value: this is
    # the one action in the walk that finishes with somebody else's turn, and an
    # agent that could not say where to go would have proposed nothing anyone
    # could find.
    some_number = 41
    some_url = "https://github.invalid/io-shop/argus-target-service/pull/41"
    repository = a_repository_that_opens_pull_requests(
        number=some_number, url=some_url
    )

    Scenario() \
        .when(
            lambda: open_pull_request(
                head_branch=DONT_CARE_BRANCH,
                base_branch=DONT_CARE_BASE,
                title=DONT_CARE_TITLE,
                body=DONT_CARE_BODY,
                settings=some_repository_settings(),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            all_of(
                _the_pull_request_is_numbered(some_number),
                _the_pull_request_is_readable_at(some_url)
            )
        )


@pytest.mark.unit
def test_a_repository_that_refuses_is_not_reported_as_a_pull_request_opened() -> None:
    # Same reason a flag that never landed raises: the caller's next move is to
    # tell a human where to look, and a fix reported as proposed but never
    # opened is an incident closed on a link to nothing.
    repository = a_repository_that_opens_pull_requests()
    repository.post.return_value = httpx2.Response(
        status_code=422,
        json={"message": "No commits between main and argus/fix"}
    )

    Scenario() \
        .when(attempting(lambda: open_pull_request(
            head_branch=DONT_CARE_BRANCH,
            base_branch=DONT_CARE_BASE,
            title=DONT_CARE_TITLE,
            body=DONT_CARE_BODY,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(PullRequestNotOpened)
            )
        )


@pytest.mark.unit
def test_a_refusal_carries_what_the_repository_said_was_wrong() -> None:
    # The status alone is not a diagnosis. GitHub answers 422 to a dozen
    # different mistakes - a body past its length limit, a head branch that does
    # not exist, a diff with nothing in it - and says which in the response it
    # sends. Dropping that leaves an operator with "422" and a walk nobody can
    # explain, which is what happened: a fix was refused for a reason that took
    # reading the model's own recorded answer to find.
    #
    # The message rather than the whole body, because a body is a JSON document
    # and this sentence is read in a timeline.
    said_what_was_wrong = "body is too long (maximum is 65536 characters)"
    repository = a_repository_that_opens_pull_requests()
    repository.post.return_value = httpx2.Response(
        status_code=422,
        json={"message": "Validation Failed", "errors": [
            {"resource": "PullRequest", "field": "body",
             "message": said_what_was_wrong}
        ]}
    )

    Scenario() \
        .when(attempting(lambda: open_pull_request(
            head_branch=DONT_CARE_BRANCH,
            base_branch=DONT_CARE_BASE,
            title=DONT_CARE_TITLE,
            body=DONT_CARE_BODY,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(PullRequestNotOpened),
                the_error_mentioned(said_what_was_wrong)
            )
        )


@pytest.mark.unit
def test_an_unreachable_repository_is_not_reported_as_a_pull_request_opened() -> None:
    some_transport_error = httpx2.ConnectError("connection refused")
    repository = a_repository_that_opens_pull_requests()
    repository.post.side_effect = some_transport_error

    Scenario() \
        .when(attempting(lambda: open_pull_request(
            head_branch=DONT_CARE_BRANCH,
            base_branch=DONT_CARE_BASE,
            title=DONT_CARE_TITLE,
            body=DONT_CARE_BODY,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(PullRequestNotOpened)
            )
        )


@pytest.mark.unit
def test_a_repository_answering_without_a_pull_request_is_not_reported_as_one() -> None:
    # A 200 carrying nothing usable is the failure that looks like success. It
    # is what a proxy, a rate-limit page or a changed API returns, and taking
    # the number as absent-but-fine would record a proposal with no proposal
    # behind it.
    repository = a_repository_that_opens_pull_requests()
    repository.post.return_value = httpx2.Response(status_code=200, json={})

    Scenario() \
        .when(attempting(lambda: open_pull_request(
            head_branch=DONT_CARE_BRANCH,
            base_branch=DONT_CARE_BASE,
            title=DONT_CARE_TITLE,
            body=DONT_CARE_BODY,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(PullRequestNotOpened)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("answer", [
    pytest.param(httpx2.ConnectError("connection refused"), id="nobody-answers"),
    pytest.param(httpx2.Response(200, text="<html>login</html>"), id="a-page"),
    pytest.param(httpx2.Response(200, json={}), id="no-pull-request"),
    pytest.param(httpx2.Response(401), id="an-error-status")
])
def test_no_failure_says_the_password_in_github_s_address(
    answer: httpx2.Response | httpx2.ConnectError
) -> None:
    some_password = "kuki-password"
    repository = a_repository_that_opens_pull_requests()
    repository.post.side_effect = [answer]

    Scenario() \
        .when(attempting(lambda: open_pull_request(
            head_branch=DONT_CARE_BRANCH,
            base_branch=DONT_CARE_BASE,
            title=DONT_CARE_TITLE,
            body=DONT_CARE_BODY,
            settings=some_repository_settings(f"http://bobi:{some_password}@github.invalid",
                                              token=""),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(PullRequestNotOpened),
                the_error_mentioned("[http://github.invalid/repos/"),
                the_logged_error_left_out(some_password)
            )
        )


@pytest.mark.unit
def test_an_answer_with_no_pull_request_is_said_with_no_more_than_its_beginning() -> None:
    # Whole, it goes into the incident's record and the log.
    an_answer = {"message": "k" * 6_000}
    repository = a_repository_that_opens_pull_requests()
    repository.post.side_effect = [httpx2.Response(200, json=an_answer)]

    Scenario() \
        .when(attempting(lambda: open_pull_request(
            head_branch=DONT_CARE_BRANCH,
            base_branch=DONT_CARE_BASE,
            title=DONT_CARE_TITLE,
            body=DONT_CARE_BODY,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(PullRequestNotOpened),
                the_error_mentioned(f"got [{str(an_answer)[:200]}]")
            )
        )


@pytest.mark.unit
def test_a_pull_request_github_failed_to_open_for_a_moment_is_opened_on_the_next_try() -> None:
    # GitHub answered 500 to one pull request in a live run, during an incident
    # of its own, and the fix Code-Fix had written was reported as one that
    # could not be proposed. A server's passing fault is not a refusal.
    some_number = 41
    repository = a_repository_that_opens_pull_requests(number=some_number)
    repository.post.side_effect = [_github_failed(500), repository.post.return_value]
    repository.get.return_value = _the_pull_requests_open([])

    Scenario() \
        .when(lambda: open_pull_request(
            head_branch=DONT_CARE_BRANCH,
            base_branch=DONT_CARE_BASE,
            title=DONT_CARE_TITLE,
            body=DONT_CARE_BODY,
            settings=some_repository_settings(retries=SOME_RETRIES),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            all_of(
                _the_pull_request_is_numbered(some_number),
                _pull_requests_asked_for(repository, THE_FAILED_TRY_AND_THE_NEXT)
            )
        )


@pytest.mark.unit
def test_a_pull_request_asked_for_again_is_logged_naming_its_branch_and_repository(
    caplog: pytest.LogCaptureFixture
) -> None:
    repository = a_repository_that_opens_pull_requests()
    repository.post.side_effect = [_github_failed(500), repository.post.return_value]
    repository.get.return_value = _the_pull_requests_open([])

    Scenario() \
        .when(lambda: open_pull_request(
            head_branch=DONT_CARE_BRANCH,
            base_branch=DONT_CARE_BASE,
            title=DONT_CARE_TITLE,
            body=DONT_CARE_BODY,
            settings=some_repository_settings(retries=SOME_RETRIES),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            one_record_was_logged(
                caplog, "code_host.github.retries", logging.WARNING,
                "request to GitHub failed, trying again",
                values={"asked_for": f"a pull request from [{DONT_CARE_BRANCH}] in "
                                     f"[{DONT_CARE_REPOSITORY}]"}
            )
        )


@pytest.mark.unit
def test_a_pull_request_opened_despite_a_500_is_read_back_rather_than_opened_again() -> None:
    # A 500 can come back for a request the server carried out. Asked for
    # again, the pull request is refused as one that already exists - so what
    # is open is looked for first, and an open one from the branch is the one.
    some_number = 7
    some_url = f"https://github.invalid/dont-care/dont-care/pull/{some_number}"
    repository = a_repository_that_opens_pull_requests()
    repository.post.side_effect = [_github_failed(500)]
    repository.get.side_effect = _open_once_asked_for(
        repository, [{"number": some_number, "html_url": some_url}]
    )

    Scenario() \
        .when(lambda: open_pull_request(
            head_branch=DONT_CARE_BRANCH,
            base_branch=DONT_CARE_BASE,
            title=DONT_CARE_TITLE,
            body=DONT_CARE_BODY,
            settings=some_repository_settings(retries=SOME_RETRIES),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            all_of(
                _the_pull_request_is_numbered(some_number),
                _the_pull_request_is_readable_at(some_url),
                _pull_requests_asked_for(repository, 1),
                _the_open_pull_requests_were_looked_for(
                    repository, head=f"dont-care:{DONT_CARE_BRANCH}", base=DONT_CARE_BASE
                )
            )
        )


@pytest.mark.unit
def test_a_pull_request_already_open_from_the_branch_is_read_back_rather_than_opened() -> None:
    # The second asking of a call whose answer was lost on its way back: the
    # pull request is open before this asking asks for it. Asked for again,
    # GitHub refuses one that exists, and a fix that was proposed is reported
    # as one that could not be.
    some_number = 7
    some_url = f"https://github.invalid/dont-care/dont-care/pull/{some_number}"
    repository = a_repository_that_opens_pull_requests()
    repository.get.return_value = _the_pull_requests_open(
        [{"number": some_number, "html_url": some_url}]
    )

    Scenario() \
        .when(lambda: open_pull_request(
            head_branch=DONT_CARE_BRANCH,
            base_branch=DONT_CARE_BASE,
            title=DONT_CARE_TITLE,
            body=DONT_CARE_BODY,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        )) \
        .then(
            all_of(
                _the_pull_request_is_numbered(some_number),
                _the_pull_request_is_readable_at(some_url),
                _pull_requests_asked_for(repository, 0)
            )
        )


@pytest.mark.unit
def test_a_pull_request_github_failed_to_open_is_said_in_github_s_own_terms() -> None:
    # The HTTP library's own sentence named the address a second time and sent
    # a reader to a Mozilla page about status codes, on the timeline line and
    # the move after it both. What failed is GitHub's answer, and that is what
    # the error says.
    repository = a_repository_that_opens_pull_requests()
    repository.post.return_value = _github_failed(500)

    Scenario() \
        .when(attempting(lambda: open_pull_request(
            head_branch=DONT_CARE_BRANCH,
            base_branch=DONT_CARE_BASE,
            title=DONT_CARE_TITLE,
            body=DONT_CARE_BODY,
            settings=some_repository_settings(),
            github=an_api_over(repository),
            sleep=repository.sleep,
            repository=DONT_CARE_REPOSITORY
        ))) \
        .then(
            all_of(
                an_error_was_raised(PullRequestNotOpened),
                the_error_mentioned("GitHub answered 500 Internal Server Error"),
                the_error_did_not_mention("for url"),
                the_error_did_not_mention("developer.mozilla.org")
            )
        )


@pytest.mark.unit
def test_a_pull_request_opened_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # The proposal a person is now expected to read, and where to read it.
    some_url = "https://github.invalid/io-shop/argus-target-service/pull/41"

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            repository := a_repository_that_opens_pull_requests(url=some_url)
        ) \
        .when(
            lambda: open_pull_request(
                head_branch=DONT_CARE_BRANCH,
                base_branch=DONT_CARE_BASE,
                title=DONT_CARE_TITLE,
                body=DONT_CARE_BODY,
                settings=some_repository_settings(),
                github=an_api_over(repository),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            one_record_was_logged(caplog, "code_host.github.pull_requests", logging.INFO,
                                  "pull request opened",
                                  values={"pull_request": some_url})
        )


def _the_request_asked_to_merge(repository: _Repository,
                                branch: str,
                                *,
                                into: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        body = _request_body(repository)

        if body.get("head") != branch:
            raise AssertionError(
                f"Expected the pull request to come from [{branch}], "
                f"got [{body.get('head')}]."
            )

        if body.get("base") != into:
            raise AssertionError(
                f"Expected the pull request to target [{into}], "
                f"got [{body.get('base')}]."
            )

        return True

    return assertion


def _the_request_body_said(repository: _Repository,
                           field: str,
                           expected: Any) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        said = _request_body(repository).get(field)

        if said != expected:
            raise AssertionError(
                f"Expected the request's [{field}] to be [{expected!r}], "
                f"got [{said!r}]."
            )

        return True

    return assertion


def _the_request_went_to(repository: _Repository, url: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        addressed = str(the_last_request_to(repository.post).url)

        if addressed != url:
            raise AssertionError(f"Expected a request to [{url}], got [{addressed}].")

        return True

    return assertion


def _the_request_was_authorized_with(repository: _Repository,
                                     credential: str | None) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        sent = the_last_request_to(repository.post).headers.get(AUTHORIZATION_HEADER)

        if sent != credential:
            raise AssertionError(
                f"Expected the request to authorize with [{credential}], got [{sent}]."
            )

        return True

    return assertion


def _the_pull_request_is_numbered(number: int) -> Assertion[Any]:
    def assertion(opened: Any) -> bool:
        if opened.number != number:
            raise AssertionError(
                f"Expected pull request #{number}, got #{opened.number}."
            )

        return True

    return assertion


def _the_pull_request_is_readable_at(url: str) -> Assertion[Any]:
    def assertion(opened: Any) -> bool:
        if opened.url != url:
            raise AssertionError(
                f"Expected the pull request to be readable at [{url}], "
                f"got [{opened.url}]."
            )

        return True

    return assertion


def _request_body(repository: _Repository) -> dict[str, Any]:
    body: dict[str, Any] = what_was_sent_in(the_last_request_to(repository.post))

    return body


def _github_failed(status_code: int) -> httpx2.Response:
    return httpx2.Response(status_code=status_code)


def _the_pull_requests_open(open_now: list[dict[str, Any]]) -> httpx2.Response:
    return httpx2.Response(status_code=200, json=open_now)


def _open_once_asked_for(repository: _Repository,
                         open_now: list[dict[str, Any]]) -> Answers:
    """Nothing open from the branch until a pull request was asked for, and
    `open_now` after - one GitHub opened while answering otherwise."""
    def answer(_: httpx2.Request) -> httpx2.Response:
        return _the_pull_requests_open(open_now if repository.post.called else [])

    return answer


def _pull_requests_asked_for(repository: _Repository, times: int) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if repository.post.call_count != times:
            raise AssertionError(
                f"Expected the pull request asked for {times} times, "
                f"it was asked for {repository.post.call_count}."
            )

        return True

    return assertion


def _the_open_pull_requests_were_looked_for(repository: _Repository,
                                            *,
                                            head: str,
                                            base: str) -> Assertion[Any]:
    """Asked for by the branch, owner first, as GitHub filters on it: a look
    for every open pull request would pass another proposal off as this one."""
    def assertion(_: Any) -> bool:
        asked = [dict(made.url.params) for made in the_requests_to(repository.get)]
        wanted = {"head": head, "base": base, "state": "open"}

        if wanted not in asked:
            raise AssertionError(
                f"Expected the open pull requests looked for as {wanted}, got {asked}."
            )

        return True

    return assertion


class _Repository:
    def __init__(self) -> None:
        self.post = Mock()
        self.get = Mock()
        self.sleep: Any = create_autospec(time.sleep)

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        """What answers it: `get` a read, `post` a write."""
        return reads_and_writes(get=self.get, post=self.post)(request)


def a_repository_that_opens_pull_requests(
        number: int = 1,
        url: str = "https://github.invalid/dont-care/dont-care/pull/1"
) -> _Repository:
    repository = _Repository()
    repository.post.return_value = httpx2.Response(
        status_code=201,
        json={"number": number, "html_url": url}
    )
    # Nothing open from the branch, as for every fix not yet proposed.
    repository.get.return_value = _the_pull_requests_open([])

    return repository
