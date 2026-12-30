"""A refused request raised and said by its status, the same way whichever vendor
refused it.

Each adapter's own suite holds that it says its vendor's name; what the sentence is,
and that there is none where nothing was answered, is held here once.
"""

from __future__ import annotations

import httpx2
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    attempting,
    the_answer_was,
    the_error_mentioned,
    the_logged_error_left_out,
)
from http_applying import raise_for_status, the_status_said

SOME_VENDOR = "Grafana"


@pytest.mark.unit
@pytest.mark.parametrize(("status", "said"), [
    pytest.param(502, f"{SOME_VENDOR} answered 502 Bad Gateway", id="a-status-with-words"),
    pytest.param(599, f"{SOME_VENDOR} answered 599", id="a-status-with-none")
])
def test_a_refusal_is_said_by_its_status_and_the_words_for_it(status: int, said: str) -> None:
    # No address: the line it is said on names it already.
    Scenario() \
        .given(a_refusal := _a_request_refused_with(status)) \
        .when(lambda: the_status_said(a_refusal, SOME_VENDOR)) \
        .then(the_answer_was(said))


@pytest.mark.unit
def test_a_request_nothing_answered_has_no_status_to_say() -> None:
    # Left to the adapter, which says the failure in its own words.
    Scenario() \
        .given(nobody_answered := httpx2.ConnectError("no route to host")) \
        .when(lambda: the_status_said(nobody_answered, SOME_VENDOR)) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_an_answer_that_is_a_success_is_handed_on() -> None:
    an_answer = httpx2.Response(200, request=httpx2.Request("GET", "http://dont-care"))

    Scenario() \
        .given(an_answer) \
        .when(lambda: raise_for_status(an_answer)) \
        .then(the_answer_was(an_answer))


@pytest.mark.unit
@pytest.mark.parametrize("status", [
    pytest.param(302, id="sent-elsewhere"), pytest.param(401, id="refused"),
    pytest.param(503, id="failed")
])
def test_an_error_status_is_raised_with_its_answer_and_in_words_that_name_no_address(
    status: int
) -> None:
    some_password = "kuki-password"
    an_answer = httpx2.Response(
        status, request=httpx2.Request("GET", f"http://bobi:{some_password}@some-host/")
    )

    Scenario() \
        .given(an_answer) \
        .when(attempting(lambda: raise_for_status(an_answer))) \
        .then(all_of(
            _the_answer_it_was_raised_with_is(an_answer),
            the_error_mentioned(f"answered {status}"),
            the_logged_error_left_out(some_password)
        ))


def _the_answer_it_was_raised_with_is(
    expected: httpx2.Response
) -> Assertion[BaseException | None]:
    def assertion(error: BaseException | None) -> bool:
        if not isinstance(error, httpx2.HTTPStatusError):
            raise AssertionError(f"Expected the library's error for a status, got [{error!r}].")

        if error.response is not expected or error.request is not expected.request:
            raise AssertionError(f"Expected the error to carry {expected!r} and what it answers, "
                                 f"and it carries {error.response!r} to {error.request!r}.")

        return True

    return assertion


def _a_request_refused_with(status: int) -> httpx2.HTTPStatusError:
    """The failure the client raises for an answer of this status."""
    dont_care_request = httpx2.Request("GET", "http://dont-care")

    return httpx2.HTTPStatusError("dont-care", request=dont_care_request,
                                  response=httpx2.Response(status, request=dont_care_request))
