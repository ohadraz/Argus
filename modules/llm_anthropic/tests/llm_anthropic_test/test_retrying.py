"""Whether a failed attempt at the model is asked again, and after how long.

A call bounded by the agent's time makes its own retries, because the SDK's
cannot be bounded as a whole: each of its attempts gets the timeout afresh. So
the adapter decides what the SDK would have decided, from the same evidence,
and these cases are the SDK's rules (`anthropic/_base_client.py`, its
`_should_retry`, `_should_retry_exception` and `_calculate_retry_timeout`) said
one at a time:

- the API's `x-should-retry` is obeyed either way, whatever the status;
- without it, a request timeout (408), a lock timeout (409), a rate limit (429)
  and every server error (5xx) are retried, and nothing else answered is;
- a connection that failed or timed out is retried;
- the wait is what the API asked - `retry-after-ms`, else `retry-after` as
  seconds, else as a date - when that is more than nothing and at most a
  minute; otherwise half a second, doubling per retry made, capped at eight,
  and shortened by up to a quarter at random.

One difference, deliberate: a spending cap is never retried. The API says it as
a 429 like any rate limit, and the SDK retries it, but it answers the same until
somebody raises the cap, so the wait is time the agent does not have.

And what the SDK never retries because it fails outside its attempt - an error
event inside a stream that answered 200, or a stream cut while it is read - is
not retried here either.
"""

from __future__ import annotations

import email.utils
from http import HTTPStatus
from typing import Final

import anthropic
import httpx2
import pytest
from argus_testkit import Assertion, Scenario
from llm_anthropic import (
    DETAILS_KEY,
    ERROR_CODE_KEY,
    ERROR_KEY,
    MESSAGES_PATH,
    OVERLOADED_ERROR_TYPE,
    RATE_LIMIT_ERROR_TYPE,
    RETRY_AFTER_HEADER,
    RETRY_AFTER_MS_HEADER,
    SHOULD_RETRY_HEADER,
    SPEND_CAP_ERROR_CODE,
    the_wait_before_retrying,
)

from llm_anthropic_test.framework.anthropic_world import an_error_as_anthropic_writes

SOME_REQUEST = httpx2.Request("POST", f"https://api.invalid{MESSAGES_PATH}")
# A reading of the wall clock, seconds since the epoch, which a `retry-after`
# date is measured against.
SOME_MOMENT = 1_800_000_000.0

# The SDK's own schedule (`anthropic/_constants.py`: INITIAL_RETRY_DELAY,
# MAX_RETRY_DELAY), restated because it is the SDK's and not exported as ours.
FIRST_WAIT = 0.5
LONGEST_WAIT = 8.0
# A draw of the jitter that shortens nothing, so a case about the schedule reads
# the schedule itself.
NO_JITTER = 0.0
# The status Anthropic answers with when it is overloaded, which HTTP has no
# name for.
OVERLOADED_STATUS: Final = 529


@pytest.mark.unit
@pytest.mark.parametrize("status", [HTTPStatus.REQUEST_TIMEOUT, HTTPStatus.CONFLICT,
                                    HTTPStatus.TOO_MANY_REQUESTS,
                                    HTTPStatus.INTERNAL_SERVER_ERROR,
                                    HTTPStatus.SERVICE_UNAVAILABLE, OVERLOADED_STATUS],
                         ids=["request-timeout", "lock-timeout", "rate-limit", "server-error",
                              "unavailable", "overloaded"])
def test_a_status_the_sdk_retries_is_retried(status: int) -> None:
    Scenario() \
        .given(
            failure := _a_failure_answered(status)
        ) \
        .when(
            lambda: the_wait_before_retrying(failure, retries_made=0, jitter=NO_JITTER,
                                             at=SOME_MOMENT)
        ) \
        .then(
            _the_wait_was(FIRST_WAIT)
        )


@pytest.mark.unit
@pytest.mark.parametrize("status", [HTTPStatus.BAD_REQUEST, HTTPStatus.UNAUTHORIZED,
                                    HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND,
                                    HTTPStatus.CONTENT_TOO_LARGE],
                         ids=["bad-request", "unauthorised", "forbidden", "not-found",
                              "too-large"])
def test_a_status_the_sdk_does_not_retry_is_not_retried(status: int) -> None:
    Scenario() \
        .given(
            failure := _a_failure_answered(status)
        ) \
        .when(
            lambda: the_wait_before_retrying(failure, retries_made=0, jitter=NO_JITTER,
                                             at=SOME_MOMENT)
        ) \
        .then(
            _not_retried()
        )


@pytest.mark.unit
def test_an_answer_saying_to_retry_is_retried_whatever_its_status() -> None:
    Scenario() \
        .given(
            failure := _a_failure_answered(HTTPStatus.BAD_REQUEST,
                                           headers={SHOULD_RETRY_HEADER: "true"})
        ) \
        .when(
            lambda: the_wait_before_retrying(failure, retries_made=0, jitter=NO_JITTER,
                                             at=SOME_MOMENT)
        ) \
        .then(
            _the_wait_was(FIRST_WAIT)
        )


@pytest.mark.unit
def test_an_answer_saying_not_to_retry_is_not_retried_whatever_its_status() -> None:
    Scenario() \
        .given(
            failure := _a_failure_answered(HTTPStatus.SERVICE_UNAVAILABLE,
                                           headers={SHOULD_RETRY_HEADER: "false"})
        ) \
        .when(
            lambda: the_wait_before_retrying(failure, retries_made=0, jitter=NO_JITTER,
                                             at=SOME_MOMENT)
        ) \
        .then(
            _not_retried()
        )


@pytest.mark.unit
@pytest.mark.parametrize("failure", [
    anthropic.APIConnectionError(request=SOME_REQUEST),
    anthropic.APITimeoutError(request=SOME_REQUEST)
], ids=["no-connection", "timed-out"])
def test_a_connection_that_failed_is_retried(failure: Exception) -> None:
    Scenario() \
        .given(
            failure
        ) \
        .when(
            lambda: the_wait_before_retrying(failure, retries_made=0, jitter=NO_JITTER,
                                             at=SOME_MOMENT)
        ) \
        .then(
            _the_wait_was(FIRST_WAIT)
        )


@pytest.mark.unit
def test_a_spending_cap_is_not_retried() -> None:
    a_rate_limit = an_error_as_anthropic_writes(RATE_LIMIT_ERROR_TYPE, "dont care")
    a_spend_cap = {**a_rate_limit,
                   ERROR_KEY: {**a_rate_limit[ERROR_KEY],
                               DETAILS_KEY: {ERROR_CODE_KEY: SPEND_CAP_ERROR_CODE}}}

    Scenario() \
        .given(
            failure := _a_failure_answered(HTTPStatus.TOO_MANY_REQUESTS, body=a_spend_cap)
        ) \
        .when(
            lambda: the_wait_before_retrying(failure, retries_made=0, jitter=NO_JITTER,
                                             at=SOME_MOMENT)
        ) \
        .then(
            _not_retried()
        )


@pytest.mark.unit
def test_an_error_event_in_a_stream_that_answered_is_not_retried() -> None:
    # The SDK raises it while the stream is read, outside the attempt it
    # retries, with the status the response already had.
    Scenario() \
        .given(
            failure := _a_failure_answered(
                HTTPStatus.OK,
                body=an_error_as_anthropic_writes(OVERLOADED_ERROR_TYPE, "dont care"))
        ) \
        .when(
            lambda: the_wait_before_retrying(failure, retries_made=0, jitter=NO_JITTER,
                                             at=SOME_MOMENT)
        ) \
        .then(
            _not_retried()
        )


@pytest.mark.unit
@pytest.mark.parametrize("cut", [
    httpx2.ReadTimeout("dont care", request=SOME_REQUEST),
    httpx2.RemoteProtocolError("dont care", request=SOME_REQUEST),
    httpx2.ReadError("dont care", request=SOME_REQUEST)
], ids=["stalled", "closed-mid-body", "reset"])
def test_a_stream_cut_while_it_was_read_is_not_retried(cut: Exception) -> None:
    Scenario() \
        .given(
            cut
        ) \
        .when(
            lambda: the_wait_before_retrying(cut, retries_made=0, jitter=NO_JITTER,
                                             at=SOME_MOMENT)
        ) \
        .then(
            _not_retried()
        )


@pytest.mark.unit
@pytest.mark.parametrize(("retries_made", "wait"), [
    (0, FIRST_WAIT),
    (1, FIRST_WAIT * 2),
    (2, FIRST_WAIT * 4),
    (3, FIRST_WAIT * 8),
    (4, LONGEST_WAIT),
    (5, LONGEST_WAIT)
])
def test_the_wait_doubles_with_each_retry_made_up_to_the_longest(retries_made: int,
                                                                 wait: float) -> None:
    Scenario() \
        .given(
            failure := _a_failure_answered(HTTPStatus.SERVICE_UNAVAILABLE)
        ) \
        .when(
            lambda: the_wait_before_retrying(failure, retries_made=retries_made,
                                             jitter=NO_JITTER, at=SOME_MOMENT)
        ) \
        .then(
            _the_wait_was(wait)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("jitter", "share_kept"), [(0.5, 0.875), (0.999, 1 - 0.25 * 0.999)])
def test_the_wait_is_shortened_by_up_to_a_quarter_by_its_jitter(jitter: float,
                                                                share_kept: float) -> None:
    Scenario() \
        .given(
            failure := _a_failure_answered(HTTPStatus.SERVICE_UNAVAILABLE)
        ) \
        .when(
            lambda: the_wait_before_retrying(failure, retries_made=0, jitter=jitter,
                                             at=SOME_MOMENT)
        ) \
        .then(
            _the_wait_was(FIRST_WAIT * share_kept)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("headers", "wait"), [
    ({RETRY_AFTER_MS_HEADER: "1500"}, 1.5),
    ({RETRY_AFTER_HEADER: "7"}, 7.0),
    ({RETRY_AFTER_HEADER: "2.5"}, 2.5),
    ({RETRY_AFTER_HEADER: email.utils.formatdate(SOME_MOMENT + 30, usegmt=True)}, 30.0),
    ({RETRY_AFTER_MS_HEADER: "1500", RETRY_AFTER_HEADER: "7"}, 1.5),
    ({RETRY_AFTER_HEADER: "60"}, 60.0)
], ids=["milliseconds", "seconds", "fractional-seconds", "a-date", "milliseconds-first",
        "a-minute"])
def test_the_wait_the_api_asked_for_is_the_wait(headers: dict[str, str], wait: float) -> None:
    Scenario() \
        .given(
            failure := _a_failure_answered(HTTPStatus.TOO_MANY_REQUESTS, headers=headers)
        ) \
        .when(
            lambda: the_wait_before_retrying(failure, retries_made=0, jitter=NO_JITTER,
                                             at=SOME_MOMENT)
        ) \
        .then(
            _the_wait_was(wait)
        )


@pytest.mark.unit
@pytest.mark.parametrize("headers", [
    {RETRY_AFTER_HEADER: "0"},
    {RETRY_AFTER_HEADER: "61"},
    {RETRY_AFTER_HEADER: email.utils.formatdate(SOME_MOMENT - 30, usegmt=True)},
    {RETRY_AFTER_HEADER: "not a figure or a date"},
    # A `retry-after-ms` that reads as a figure decides alone, even out of
    # range: `retry-after` is not read then.
    {RETRY_AFTER_MS_HEADER: "0", RETRY_AFTER_HEADER: "7"}
], ids=["nothing", "over-a-minute", "a-date-passed", "unreadable",
        "milliseconds-out-of-range"])
def test_a_wait_the_api_asked_for_that_is_not_reasonable_is_the_schedules(
        headers: dict[str, str]) -> None:
    Scenario() \
        .given(
            failure := _a_failure_answered(HTTPStatus.TOO_MANY_REQUESTS, headers=headers)
        ) \
        .when(
            lambda: the_wait_before_retrying(failure, retries_made=0, jitter=NO_JITTER,
                                             at=SOME_MOMENT)
        ) \
        .then(
            _the_wait_was(FIRST_WAIT)
        )


def _a_failure_answered(status: int,
                        headers: dict[str, str] | None = None,
                        body: object = None) -> anthropic.APIStatusError:
    """What the SDK raises for an answer with this status - the base class, since
    which subclass it picks changes nothing the decision reads."""
    return anthropic.APIStatusError(
        "dont care",
        response=httpx2.Response(status, headers=headers or {}, request=SOME_REQUEST),
        body=body)


def _the_wait_was(expected: float) -> Assertion[float | None]:
    def assertion(wait: float | None) -> bool:
        if wait is None or wait != pytest.approx(expected):
            raise AssertionError(
                f"Expected the attempt to be retried after [{expected}] seconds, got "
                f"[{wait}].")

        return True

    return assertion


def _not_retried() -> Assertion[float | None]:
    def assertion(wait: float | None) -> bool:
        if wait is not None:
            raise AssertionError(
                f"Expected the attempt not to be retried, got a wait of [{wait}] seconds.")

        return True

    return assertion
