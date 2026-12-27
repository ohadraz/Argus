"""A rate limit of GitHub's is waited out before anything more is sent to it.

GitHub says what an integration that goes on asking may come to - "Continuing to
make requests while you are rate limited may result in the banning of your
integration" (docs.github.com, "Best practices for using the REST API") - and how
long to wait in one of two headers, or in neither.

Whoever asks meanwhile is answered as GitHub answered when the limit was reached.
That answer has to be read for what it is by everything that reads GitHub's: taken
for a refusal, a limit that only had to be waited out is counted as a fault, and the
process that keeps the index ends of it.

That the reads and the writes both go through this is `test_hosting`'s to say.
"""

from __future__ import annotations

import gzip
import json
import logging
from concurrent.futures import Future, ThreadPoolExecutor
from email.utils import formatdate
from functools import partial
from queue import Queue
from typing import Any
from unittest.mock import create_autospec

import httpx2
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    the_error_mentioned,
)
from code_host import CodeHostUnavailable
from code_host.github.outages import unread
from code_host.github.rate_limits import RateLimit

from code_host_test.framework.assertions import github_was_asked
from code_host_test.framework.clock import ASteadyClock

# Where a limit being reached is said.
THE_LIMITS_LOG = "code_host.github.rate_limits"

SOME_ADDRESS = "https://api.github.invalid/repos/kuki/io-shop/git/ref/heads/main"
ANOTHER_ADDRESS = "https://api.github.invalid/repos/kuki/io-shop/contents/README.md"
SOME_PARAMETER, SOME_VALUE = "ref", "9abaec7"

# GitHub's own words, as it sends them, and the ones that are about no limit.
A_LIMIT_IN_WORDS = ("You have exceeded a secondary rate limit. "
                    "Please wait a few minutes before you try again.")
NOT_ALLOWED = "Resource not accessible by personal access token"
DONT_CARE_WORDS = "dont care"
SOME_REASON = "rate limit exceeded"

NONE_LEFT = {"x-ratelimit-remaining": "0"}
SOME_LEFT = {"x-ratelimit-remaining": "4999"}

SOME_SECONDS = 90
MORE_SECONDS = 1200

# When GitHub wrote its answer, by its own clock: nowhere near what this machine's
# steady clock counts.
SOME_MOMENT_AT_GITHUB = 1_798_000_000

# What GitHub asks for where it names no time, "at least one minute", and the
# longest this waits however often it is met again.
A_MINUTE = 60
AN_HOUR = 3600

# How long a request in flight, or its answer, is waited for: a guard against a
# hang, never waited out by a case that passes.
LONG_PAST_ANY_ANSWER_SECONDS = 30.0


def _written_at(moment: int) -> dict[str, str]:
    return {"date": formatdate(moment, usegmt=True)}


def _none_left_until(moment: int) -> dict[str, str]:
    return {**NONE_LEFT, "x-ratelimit-reset": str(moment)}


def _wait_for(seconds: int) -> dict[str, str]:
    return {"retry-after": str(seconds)}


def _github_answered(status_code: int,
                     message: str = DONT_CARE_WORDS,
                     headers: dict[str, str] | None = None) -> httpx2.Response:
    """GitHub's answer as the HTTP library hands it over: sent compressed, as
    GitHub sends its answers, and unpacked already.

    Here rather than among the helpers below, since the cases' parameters are built
    from it."""
    return httpx2.Response(
        status_code=status_code,
        headers={"content-type": "application/json; charset=utf-8",
                 "content-encoding": "gzip",
                 **(headers or {})},
        content=gzip.compress(json.dumps({"message": message}).encode()),
        request=httpx2.Request("GET", SOME_ADDRESS),
        extensions={"reason_phrase": SOME_REASON.encode()}
    )


# How GitHub says that a limit was reached: by a status of its own, or by a
# refusal's and one of three things beside it.
THE_WAYS_TO_SAY_A_LIMIT = [
    pytest.param(_github_answered(429), id="a-429"),
    pytest.param(_github_answered(403, headers=NONE_LEFT), id="a-403-with-no-requests-left"),
    pytest.param(_github_answered(403, headers=_wait_for(SOME_SECONDS)),
                 id="a-403-saying-when-to-come-back"),
    pytest.param(_github_answered(403, A_LIMIT_IN_WORDS), id="a-403-saying-so-in-words")
]


@pytest.mark.unit
def test_nothing_is_asked_until_the_seconds_github_named_have_passed() -> None:
    a_clock = ASteadyClock()
    a_github = _a_github_answering(_github_answered(429, headers=_wait_for(SOME_SECONDS)),
                                   _github_answered(200))
    get = RateLimit(a_clock).kept_by("GET", a_github)

    Scenario() \
        .given(calling(lambda: get(SOME_ADDRESS)),
               calling(lambda: a_clock.pass_by(SOME_SECONDS - 1))) \
        .when(lambda: get(SOME_ADDRESS)) \
        .then(all_of(
            _the_status_was(429),
            github_was_asked(a_github, times=1)
        ))


@pytest.mark.unit
def test_github_is_asked_again_once_the_time_has_passed() -> None:
    a_clock = ASteadyClock()
    a_github = _a_github_answering(_github_answered(429, headers=_wait_for(SOME_SECONDS)),
                                   _github_answered(200))
    get = RateLimit(a_clock).kept_by("GET", a_github)

    Scenario() \
        .given(calling(lambda: get(SOME_ADDRESS)),
               calling(lambda: a_clock.pass_by(SOME_SECONDS))) \
        .when(lambda: get(SOME_ADDRESS)) \
        .then(all_of(
            _the_status_was(200),
            github_was_asked(a_github, times=2)
        ))


@pytest.mark.unit
def test_nothing_is_asked_until_the_reset_github_named() -> None:
    # Counted from when GitHub wrote the answer, by GitHub's own clock: this
    # machine's may be minutes fast, and would ask before the limit is over.
    a_clock = ASteadyClock()
    a_limit = _github_answered(403, headers={
        **_written_at(SOME_MOMENT_AT_GITHUB),
        **_none_left_until(SOME_MOMENT_AT_GITHUB + MORE_SECONDS)
    })
    a_github = _a_github_answering(a_limit, _github_answered(200))
    get = RateLimit(a_clock).kept_by("GET", a_github)

    Scenario() \
        .given(calling(lambda: get(SOME_ADDRESS)),
               calling(lambda: a_clock.pass_by(MORE_SECONDS - 1))) \
        .when(lambda: get(SOME_ADDRESS)) \
        .then(github_was_asked(a_github, times=1)) \
        .and_after_that() \
        .given(calling(lambda: a_clock.pass_by(1))) \
        .when(lambda: get(SOME_ADDRESS)) \
        .then(github_was_asked(a_github, times=2))


@pytest.mark.unit
@pytest.mark.parametrize(("to_wait", "to_the_reset"), [
    pytest.param(SOME_SECONDS, MORE_SECONDS, id="the-reset-is-later"),
    pytest.param(MORE_SECONDS, SOME_SECONDS, id="the-seconds-to-wait-are-later")
])
def test_the_later_of_two_named_times_is_kept(to_wait: int, to_the_reset: int) -> None:
    a_clock = ASteadyClock()
    a_limit = _github_answered(403, headers={
        **_wait_for(to_wait),
        **_written_at(SOME_MOMENT_AT_GITHUB),
        **_none_left_until(SOME_MOMENT_AT_GITHUB + to_the_reset)
    })
    a_github = _a_github_answering(a_limit, _github_answered(200))
    get = RateLimit(a_clock).kept_by("GET", a_github)

    Scenario() \
        .given(calling(lambda: get(SOME_ADDRESS)),
               calling(lambda: a_clock.pass_by(max(to_wait, to_the_reset) - 1))) \
        .when(lambda: get(SOME_ADDRESS)) \
        .then(github_was_asked(a_github, times=1)) \
        .and_after_that() \
        .given(calling(lambda: a_clock.pass_by(1))) \
        .when(lambda: get(SOME_ADDRESS)) \
        .then(github_was_asked(a_github, times=2))


@pytest.mark.unit
def test_the_reset_of_a_limit_that_was_not_reached_is_not_waited_for() -> None:
    # Every answer of GitHub's carries the reset of the hourly limit, a secondary
    # limit's too. Waited for with requests still left, a minute becomes most of an
    # hour.
    a_clock = ASteadyClock()
    a_limit = _github_answered(403, headers={
        **_wait_for(SOME_SECONDS),
        **_written_at(SOME_MOMENT_AT_GITHUB),
        **_none_left_until(SOME_MOMENT_AT_GITHUB + MORE_SECONDS),
        **SOME_LEFT
    })
    a_github = _a_github_answering(a_limit, _github_answered(200))
    get = RateLimit(a_clock).kept_by("GET", a_github)

    Scenario() \
        .given(calling(lambda: get(SOME_ADDRESS)),
               calling(lambda: a_clock.pass_by(SOME_SECONDS))) \
        .when(lambda: get(SOME_ADDRESS)) \
        .then(github_was_asked(a_github, times=2))


@pytest.mark.unit
@pytest.mark.parametrize("a_limit", [
    pytest.param(_github_answered(403, A_LIMIT_IN_WORDS), id="no-header-at-all"),
    pytest.param(_github_answered(429, headers={"retry-after": "in a while"}),
                 id="seconds-nothing-can-read"),
    pytest.param(_github_answered(403, headers=_none_left_until(
        SOME_MOMENT_AT_GITHUB + MORE_SECONDS)), id="a-reset-with-no-date-to-count-it-from"),
    pytest.param(_github_answered(403, headers={
        **_written_at(SOME_MOMENT_AT_GITHUB), **NONE_LEFT, "x-ratelimit-reset": "soon"
    }), id="a-reset-nothing-can-read"),
    # A time that is not ahead is no time to wait until. Taken at its word, it
    # would hold nothing, and the next request would be refused as this one was.
    pytest.param(_github_answered(403, headers=_wait_for(0)), id="no-seconds-to-wait"),
    pytest.param(_github_answered(403, headers={
        **_written_at(SOME_MOMENT_AT_GITHUB), **_none_left_until(SOME_MOMENT_AT_GITHUB)
    }), id="a-reset-as-the-answer-was-written"),
    pytest.param(_github_answered(403, headers={
        **_written_at(SOME_MOMENT_AT_GITHUB), **_none_left_until(SOME_MOMENT_AT_GITHUB - 1)
    }), id="a-reset-already-past")
])
def test_a_limit_that_names_no_time_is_waited_out_for_a_minute(a_limit: httpx2.Response) -> None:
    a_clock = ASteadyClock()
    a_github = _a_github_answering(a_limit, _github_answered(200))
    get = RateLimit(a_clock).kept_by("GET", a_github)

    Scenario() \
        .given(calling(lambda: get(SOME_ADDRESS)),
               calling(lambda: a_clock.pass_by(A_MINUTE - 1))) \
        .when(lambda: get(SOME_ADDRESS)) \
        .then(github_was_asked(a_github, times=1)) \
        .and_after_that() \
        .given(calling(lambda: a_clock.pass_by(1))) \
        .when(lambda: get(SOME_ADDRESS)) \
        .then(github_was_asked(a_github, times=2))


@pytest.mark.unit
def test_each_limit_in_a_row_that_names_no_time_doubles_the_wait_up_to_an_hour() -> None:
    # "exponentially increasing amount of time between retries" (docs.github.com,
    # "Best practices for using the REST API").
    doubled = [A_MINUTE * 2 ** times for times in range(6)]
    waits = [*doubled, AN_HOUR, AN_HOUR]
    a_clock = ASteadyClock()
    a_github = _a_github_answering(*[_github_answered(403, A_LIMIT_IN_WORDS)
                                     for _ in range(len(waits) + 1)])
    get = RateLimit(a_clock).kept_by("GET", a_github)
    scenario = Scenario().given(calling(lambda: get(SOME_ADDRESS)))

    for asked_so_far, wait in enumerate(waits, start=1):
        scenario \
            .given(calling(partial(a_clock.pass_by, wait - 1))) \
            .when(lambda: get(SOME_ADDRESS)) \
            .then(github_was_asked(a_github, times=asked_so_far)) \
            .and_after_that() \
            .given(calling(lambda: a_clock.pass_by(1))) \
            .when(lambda: get(SOME_ADDRESS)) \
            .then(github_was_asked(a_github, times=asked_so_far + 1)) \
            .and_after_that()


@pytest.mark.unit
def test_an_answer_that_is_no_limit_starts_the_wait_at_a_minute_again() -> None:
    a_limit = _github_answered(403, A_LIMIT_IN_WORDS)
    a_clock = ASteadyClock()
    a_github = _a_github_answering(a_limit, a_limit, _github_answered(200), a_limit,
                                   _github_answered(200))
    get = RateLimit(a_clock).kept_by("GET", a_github)

    Scenario() \
        .given(calling(lambda: get(SOME_ADDRESS)),
               calling(lambda: a_clock.pass_by(A_MINUTE)),
               calling(lambda: get(SOME_ADDRESS)),
               calling(lambda: a_clock.pass_by(2 * A_MINUTE)),
               calling(lambda: get(SOME_ADDRESS)),
               calling(lambda: get(SOME_ADDRESS)),
               calling(lambda: a_clock.pass_by(A_MINUTE))) \
        .when(lambda: get(SOME_ADDRESS)) \
        .then(all_of(
            _the_status_was(200),
            github_was_asked(a_github, times=5)
        ))


@pytest.mark.unit
def test_a_limit_that_names_a_time_between_two_that_name_none_leaves_the_doubling_as_it_was(
) -> None:
    # Only an answer that is no limit ends the row. A limit that named its own time
    # is one more met in it, and does not start the wait at a minute again.
    naming_no_time = _github_answered(403, A_LIMIT_IN_WORDS)
    naming_a_time = _github_answered(429, headers=_wait_for(SOME_SECONDS))
    a_clock = ASteadyClock()
    a_github = _a_github_answering(naming_no_time, naming_a_time, naming_no_time,
                                   _github_answered(200))
    get = RateLimit(a_clock).kept_by("GET", a_github)

    Scenario() \
        .given(calling(lambda: get(SOME_ADDRESS)),
               calling(lambda: a_clock.pass_by(A_MINUTE)),
               calling(lambda: get(SOME_ADDRESS)),
               calling(lambda: a_clock.pass_by(SOME_SECONDS)),
               calling(lambda: get(SOME_ADDRESS)),
               calling(lambda: a_clock.pass_by(2 * A_MINUTE - 1))) \
        .when(lambda: get(SOME_ADDRESS)) \
        .then(github_was_asked(a_github, times=3)) \
        .and_after_that() \
        .given(calling(lambda: a_clock.pass_by(1))) \
        .when(lambda: get(SOME_ADDRESS)) \
        .then(github_was_asked(a_github, times=4))


@pytest.mark.unit
@pytest.mark.parametrize("a_limit", THE_WAYS_TO_SAY_A_LIMIT)
def test_a_held_request_is_read_as_github_out_of_reach_however_the_limit_was_said(
        a_limit: httpx2.Response) -> None:
    # Two of the ways are told by a header alone. An answer handed on without it
    # reads as a credential GitHub refuses, which no loop sleeps off.
    get = RateLimit(ASteadyClock()).kept_by("GET", _a_github_answering(a_limit))

    Scenario() \
        .given(calling(lambda: get(SOME_ADDRESS))) \
        .when(attempting(lambda: get(ANOTHER_ADDRESS).raise_for_status())) \
        .then(_it_was_read_as(CodeHostUnavailable))


@pytest.mark.unit
def test_a_held_request_is_answered_as_github_would_and_names_the_address_asked_for_now() -> None:
    # A model reads the sentence, address and all: the one before would send it
    # after a file nobody asked for.
    a_limit = _github_answered(403, A_LIMIT_IN_WORDS)
    post = RateLimit(ASteadyClock()).kept_by("POST", _a_github_answering(a_limit))

    Scenario() \
        .given(calling(lambda: post(SOME_ADDRESS))) \
        .when(attempting(lambda: post(ANOTHER_ADDRESS, params={SOME_PARAMETER: SOME_VALUE})
                         .raise_for_status())) \
        .then(all_of(
            an_error_was_raised(httpx2.HTTPStatusError),
            the_error_mentioned(f"'403 {SOME_REASON}'"),
            the_error_mentioned(f"'{ANOTHER_ADDRESS}?{SOME_PARAMETER}={SOME_VALUE}'"),
            _it_answered_a("POST"),
            _github_said(A_LIMIT_IN_WORDS)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("an_answer", [
    pytest.param(_github_answered(200, headers=NONE_LEFT), id="the-last-request-there-was"),
    pytest.param(_github_answered(403, NOT_ALLOWED, SOME_LEFT), id="a-credential-not-allowed"),
    pytest.param(_github_answered(404), id="nothing-there"),
    pytest.param(_github_answered(500), id="a-fault-of-its-own")
])
def test_an_answer_that_is_no_limit_is_handed_on_as_it_came_and_holds_nothing(
        an_answer: httpx2.Response) -> None:
    a_github = _a_github_answering(an_answer, an_answer)
    get = RateLimit(ASteadyClock()).kept_by("GET", a_github)

    Scenario() \
        .given(calling(lambda: get(SOME_ADDRESS))) \
        .when(lambda: get(SOME_ADDRESS)) \
        .then(all_of(
            _it_was_the_very_answer(an_answer),
            github_was_asked(a_github, times=2)
        ))


@pytest.mark.unit
def test_a_request_github_never_answered_holds_nothing() -> None:
    a_github = _a_github_answering(httpx2.ConnectError(DONT_CARE_WORDS), _github_answered(200))
    get = RateLimit(ASteadyClock()).kept_by("GET", a_github)

    Scenario() \
        .when(attempting(lambda: get(SOME_ADDRESS))) \
        .then(an_error_was_raised(httpx2.ConnectError)) \
        .and_after_that() \
        .when(lambda: get(SOME_ADDRESS)) \
        .then(_the_status_was(200))


@pytest.mark.unit
def test_a_limit_is_said_once_with_how_long_it_is_waited_out(
        caplog: pytest.LogCaptureFixture) -> None:
    # Not once for each request it holds: the index asks every minute, and a limit
    # may last an hour.
    a_limit = _github_answered(429, headers=_wait_for(SOME_SECONDS))
    get = RateLimit(ASteadyClock()).kept_by("GET", _a_github_answering(a_limit))

    Scenario() \
        .given(calling(lambda: get(SOME_ADDRESS)),
               calling(lambda: get(SOME_ADDRESS))) \
        .when(lambda: get(SOME_ADDRESS)) \
        .then(_the_waits_warned_of_were(caplog, [SOME_SECONDS]))


@pytest.mark.unit
def test_an_answer_to_a_request_sent_before_the_limit_was_reached_does_not_end_it() -> None:
    # The later of two requests in flight is told of the limit, and the earlier one
    # is then answered as it would have been. Read as "the limit is over", that
    # answer sends GitHub everything it asked not to be sent.
    a_clock = ASteadyClock()
    a_github = _GitHubAnsweringWhenTold(RateLimit(a_clock))
    sent_first, sent_second = a_github.sent(), a_github.sent()

    Scenario() \
        .given(calling(lambda: sent_second.answered(_a_limit_of(SOME_SECONDS))),
               calling(lambda: sent_first.answered(_github_answered(200))),
               calling(lambda: a_clock.pass_by(SOME_SECONDS - 1))) \
        .when(a_github.asked_once_more) \
        .then(_the_status_was(429))


@pytest.mark.unit
def test_one_limit_that_refused_two_requests_in_flight_is_counted_once() -> None:
    # Each limit in a row that names no time doubles the wait. Two refusals of one
    # limit are no row: counted as two, the first limit is waited out for longer
    # than the minute GitHub asks for.
    a_limit_naming_no_time = _github_answered(403, A_LIMIT_IN_WORDS)
    a_clock = ASteadyClock()
    a_github = _GitHubAnsweringWhenTold(RateLimit(a_clock))
    sent_first, sent_second = a_github.sent(), a_github.sent()

    Scenario() \
        .given(calling(lambda: sent_first.answered(a_limit_naming_no_time)),
               calling(lambda: sent_second.answered(a_limit_naming_no_time)),
               calling(lambda: a_clock.pass_by(A_MINUTE))) \
        .when(a_github.asked_once_more) \
        .then(_the_status_was(200))


@pytest.mark.unit
@pytest.mark.parametrize(("heard_first", "heard_second"), [
    pytest.param(SOME_SECONDS, MORE_SECONDS, id="the-later-end-heard-second"),
    pytest.param(MORE_SECONDS, SOME_SECONDS, id="the-later-end-heard-first")
])
def test_of_two_ends_named_to_requests_in_flight_the_later_is_waited_for(
    heard_first: int, heard_second: int
) -> None:
    a_clock = ASteadyClock()
    a_github = _GitHubAnsweringWhenTold(RateLimit(a_clock))
    sent_first, sent_second = a_github.sent(), a_github.sent()

    Scenario() \
        .given(calling(lambda: sent_first.answered(_a_limit_of(heard_first))),
               calling(lambda: sent_second.answered(_a_limit_of(heard_second))),
               calling(lambda: a_clock.pass_by(MORE_SECONDS - 1))) \
        .when(a_github.asked_once_more) \
        .then(_the_status_was(429))


@pytest.mark.unit
def test_a_later_end_is_not_ended_by_an_answer_to_a_request_sent_before_it_was_heard() -> None:
    # The first limit is over, so a request goes out - and only then is one that
    # was in flight all along refused for longer. The answer to the request that
    # went out is older than that refusal, and says nothing of it.
    a_clock = ASteadyClock()
    a_github = _GitHubAnsweringWhenTold(RateLimit(a_clock))
    in_flight_all_along, told_of_the_first = a_github.sent(), a_github.sent()
    told_of_the_first.answered(_a_limit_of(SOME_SECONDS))
    a_clock.pass_by(SOME_SECONDS)
    sent_in_between = a_github.sent()

    Scenario() \
        .given(calling(lambda: in_flight_all_along.answered(_a_limit_of(MORE_SECONDS))),
               calling(lambda: sent_in_between.answered(_github_answered(200)))) \
        .when(a_github.asked_once_more) \
        .then(_the_status_was(429))


@pytest.mark.unit
def test_a_limit_waited_out_for_longer_than_first_said_is_said_again(
    caplog: pytest.LogCaptureFixture
) -> None:
    a_github = _GitHubAnsweringWhenTold(RateLimit(ASteadyClock()))
    sent_first, sent_second = a_github.sent(), a_github.sent()

    Scenario() \
        .given(calling(lambda: sent_first.answered(_a_limit_of(SOME_SECONDS)))) \
        .when(lambda: sent_second.answered(_a_limit_of(MORE_SECONDS))) \
        .then(_the_waits_warned_of_were(caplog, [SOME_SECONDS, MORE_SECONDS]))


class _InFlight:
    """One request GitHub has been sent and has not answered yet."""

    def __init__(self, asked: Future[httpx2.Response], waiting: Queue[httpx2.Response]) -> None:
        self._asked = asked
        self._waiting = waiting

    def answered(self, answer: httpx2.Response) -> httpx2.Response:
        """GitHub's answer to it, once whoever asked has read it."""
        self._waiting.put(answer)

        return self._asked.result(LONG_PAST_ANY_ANSWER_SECONDS)


class _GitHubAnsweringWhenTold:
    """GitHub asked through one limit, each request sent on a thread of its own
    and left waiting until the case answers it - and, asked once more after
    those, answering that all is well."""

    def __init__(self, limit: RateLimit) -> None:
        self._get = limit.kept_by("GET", self._asked)
        self._threads = ThreadPoolExecutor()
        self._waiting: Queue[Queue[httpx2.Response]] = Queue()
        self._answers_at_once = False

    def sent(self) -> _InFlight:
        """One more request, handed over once GitHub has it."""
        asked = self._threads.submit(self._get, SOME_ADDRESS)

        return _InFlight(asked, self._waiting.get(timeout=LONG_PAST_ANY_ANSWER_SECONDS))

    def asked_once_more(self) -> httpx2.Response:
        self._answers_at_once = True

        return self._get(SOME_ADDRESS)

    def _asked(self, dont_care_url: str, **dont_care_options: object) -> httpx2.Response:
        if self._answers_at_once:
            return _github_answered(200)

        answer: Queue[httpx2.Response] = Queue()
        self._waiting.put(answer)

        return answer.get(timeout=LONG_PAST_ANY_ANSWER_SECONDS)


def _a_limit_of(seconds: int) -> httpx2.Response:
    return _github_answered(429, headers=_wait_for(seconds))


def _a_github_answering(*answers: httpx2.Response | Exception) -> Any:
    """GitHub giving each answer in its turn, and failing the test asked for more."""
    return create_autospec(httpx2.get, side_effect=list(answers))


def _the_status_was(expected: int) -> Assertion[httpx2.Response]:
    def assertion(answered: httpx2.Response) -> bool:
        if answered.status_code != expected:
            raise AssertionError(
                f"Expected an answer of status [{expected}], got [{answered.status_code}]."
            )

        return True

    return assertion


def _it_was_the_very_answer(expected: httpx2.Response) -> Assertion[httpx2.Response]:
    def assertion(answered: httpx2.Response) -> bool:
        if answered is not expected:
            raise AssertionError(f"Expected GitHub's own [{expected}] handed on, got [{answered}].")

        return True

    return assertion


def _it_was_read_as(expected: type[Exception]) -> Assertion[Exception | None]:
    """How the reads take a failure (`outages.unread`), the kind itself and not a
    kind of it."""
    def assertion(failure: Exception | None) -> bool:
        if failure is None:
            raise AssertionError("Expected the held request to fail, and it did not.")

        read_as = type(unread(DONT_CARE_WORDS, failure))

        if read_as is not expected:
            raise AssertionError(
                f"Expected [{failure}] read as [{expected.__name__}], it was read as "
                f"[{read_as.__name__}]."
            )

        return True

    return assertion


def _it_answered_a(method: str) -> Assertion[Any]:
    def assertion(failure: Any) -> bool:
        if failure.request.method != method:
            raise AssertionError(
                f"Expected the answer to a [{method}], it is one to a [{failure.request.method}]."
            )

        return True

    return assertion


def _github_said(expected: str) -> Assertion[Any]:
    def assertion(failure: Any) -> bool:
        said = failure.response.json().get("message")

        if said != expected:
            raise AssertionError(f"Expected GitHub's words to be [{expected}], got [{said}].")

        return True

    return assertion


def _the_waits_warned_of_were(caplog: pytest.LogCaptureFixture,
                              expected: list[int]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        warned_of = [getattr(record, "wait_seconds", "<nothing>") for record in caplog.records
                     if record.name == THE_LIMITS_LOG and record.levelno == logging.WARNING]

        if warned_of != expected:
            raise AssertionError(f"Expected warnings of waits of {expected}, got {warned_of}")

        return True

    return assertion
