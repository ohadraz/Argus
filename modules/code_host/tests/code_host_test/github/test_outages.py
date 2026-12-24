"""Which failed reads are GitHub out of reach for now, and which are not.

What the loop that keeps the index rests on: it sleeps an outage off for as long
as it lasts, and counts anything else until it ends the process. An outage taken
for a refusal ends an indexer that only had to wait, and a refusal taken for an
outage is waited on for ever.

A rate limit is where the two look alike, since GitHub answers it with a
refusal's own status: "you will receive a `403` or `429` response"
(docs.github.com, "Rate limits for the REST API"). What tells it apart is beside
the status, in one of three places, and each is asked about here.

That every read of the port says it is the ports' suite's (`test_port.py`).
"""

from __future__ import annotations

from typing import Any

import httpx2
import pytest
from argus_testkit import Assertion, Scenario
from code_host import RepositoryUnavailable, RepositoryUnreadable
from code_host.github.outages import unread

SOME_WORDS = "could not read [some/path.py] at [some-ref]: some failure"

DONT_CARE_FAILURE = "dont care"
DONT_CARE_SECONDS = "60"

# GitHub's own words, as it sends them: for each of its two limits, and for a
# credential that may not do what was asked.
A_PRIMARY_LIMIT_REACHED = "API rate limit exceeded for user ID 1."
A_SECONDARY_LIMIT_REACHED = ("You have exceeded a secondary rate limit. "
                             "Please wait a few minutes before you try again.")
NOT_ALLOWED = "Resource not accessible by personal access token"

NONE_LEFT = {"x-ratelimit-remaining": "0"}
SOME_LEFT = {"x-ratelimit-remaining": "4999"}


def _github_answered(status_code: int,
                     message: str = "dont care",
                     headers: dict[str, str] | None = None) -> httpx2.HTTPStatusError:
    """GitHub's refusal, as `raise_for_status` raises it - here rather than among
    the helpers below, since the cases' parameters are built from it."""
    return _answered(httpx2.Response(status_code=status_code, json={"message": message},
                                     headers=headers, request=_A_REQUEST))


def _a_page_answered(status_code: int) -> httpx2.HTTPStatusError:
    """A refusal in no shape of GitHub's - something in between, answering for it."""
    return _answered(httpx2.Response(status_code=status_code, text="<html>Forbidden</html>",
                                     request=_A_REQUEST))


def _answered(response: httpx2.Response) -> httpx2.HTTPStatusError:
    return httpx2.HTTPStatusError(DONT_CARE_FAILURE, request=_A_REQUEST, response=response)


_A_REQUEST = httpx2.Request("GET", "https://api.github.invalid/repos/dont-care/dont-care")


@pytest.mark.unit
@pytest.mark.parametrize("failure", [
    pytest.param(httpx2.ConnectError(DONT_CARE_FAILURE), id="never-reached"),
    pytest.param(httpx2.ReadTimeout(DONT_CARE_FAILURE), id="no-answer-in-time"),
    pytest.param(httpx2.RemoteProtocolError(DONT_CARE_FAILURE), id="cut-off-mid-answer"),
    pytest.param(_github_answered(500), id="a-500"),
    pytest.param(_github_answered(503), id="a-503"),
    pytest.param(_github_answered(429), id="a-429"),
    pytest.param(_github_answered(403, headers=NONE_LEFT), id="a-403-with-no-requests-left"),
    pytest.param(_github_answered(403, headers={"retry-after": DONT_CARE_SECONDS}),
                 id="a-403-saying-when-to-come-back"),
    pytest.param(_github_answered(403, message=A_SECONDARY_LIMIT_REACHED),
                 id="a-403-naming-a-secondary-limit"),
    pytest.param(_github_answered(403, message=A_PRIMARY_LIMIT_REACHED),
                 id="a-403-naming-the-primary-limit")
])
def test_a_read_github_was_out_of_reach_for_is_said_as_an_outage(failure: Exception) -> None:
    Scenario() \
        .when(lambda: unread(SOME_WORDS, failure)) \
        .then(_it_is_exactly(RepositoryUnavailable))


@pytest.mark.unit
@pytest.mark.parametrize("failure", [
    pytest.param(_github_answered(401), id="a-credential-nobody-knows"),
    pytest.param(_github_answered(403, message=NOT_ALLOWED), id="a-credential-not-allowed"),
    pytest.param(_github_answered(403, message=NOT_ALLOWED, headers=SOME_LEFT),
                 id="a-credential-not-allowed-with-requests-left"),
    pytest.param(_a_page_answered(403), id="a-403-in-no-shape-of-github-s"),
    pytest.param(_github_answered(404), id="nothing-there"),
    pytest.param(KeyError("sha"), id="an-answer-missing-what-was-asked"),
    pytest.param(ValueError(DONT_CARE_FAILURE), id="an-answer-nothing-can-read")
])
def test_a_read_that_fails_the_same_way_every_time_is_not_an_outage(failure: Exception) -> None:
    Scenario() \
        .when(lambda: unread(SOME_WORDS, failure)) \
        .then(_it_is_exactly(RepositoryUnreadable))


@pytest.mark.unit
@pytest.mark.parametrize("failure", [
    pytest.param(httpx2.UnsupportedProtocol(DONT_CARE_FAILURE), id="an-address-with-no-scheme"),
    pytest.param(httpx2.LocalProtocolError(DONT_CARE_FAILURE), id="a-token-no-header-can-hold")
])
def test_a_request_that_was_never_sent_is_not_an_outage(failure: Exception) -> None:
    # The HTTP library files these with the failures to be answered, and they
    # are a setting's: slept off, a mistyped address is a warning on every pass
    # and an index that is never built.
    Scenario() \
        .when(lambda: unread(SOME_WORDS, failure)) \
        .then(_it_is_exactly(RepositoryUnreadable))


@pytest.mark.unit
@pytest.mark.parametrize("failure", [
    pytest.param(_github_answered(503), id="an-outage"),
    pytest.param(_github_answered(404), id="a-refusal")
])
def test_a_failed_read_is_said_in_the_reader_s_own_words_whichever_it_was(
        failure: Exception) -> None:
    # The words are handed to a model, so telling the two apart may not change
    # a byte of them.
    Scenario() \
        .when(lambda: str(unread(SOME_WORDS, failure))) \
        .then(_it_says(SOME_WORDS))


def _it_is_exactly(expected: type[Exception]) -> Assertion[Any]:
    """The kind itself and not a kind of it: an outage is a kind of unreadable,
    so asking for the family would pass whichever of the two came back."""
    def assertion(failure: Any) -> bool:
        if type(failure) is not expected:
            raise AssertionError(
                f"Expected exactly [{expected.__name__}], got [{type(failure).__name__}]."
            )

        return True

    return assertion


def _it_says(expected: str) -> Assertion[str]:
    def assertion(said: str) -> bool:
        if said != expected:
            raise AssertionError(f"Expected the failure to say [{expected}], it says [{said}].")

        return True

    return assertion
