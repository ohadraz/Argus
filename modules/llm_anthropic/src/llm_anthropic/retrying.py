"""Whether a failed attempt at the model is asked again, and after how long.

A call bounded by the agent's time makes its own retries, because the SDK's
cannot be bounded as a whole: each of its attempts gets the timeout afresh. So
the adapter decides what the SDK would have decided, from the same evidence -
the rules of the installed SDK's `_should_retry`, `_should_retry_exception` and
`_calculate_retry_timeout`, said once here:

- the API's `x-should-retry` is obeyed either way, whatever the status;
- without it, a request timeout (408), a lock timeout (409), a rate limit (429)
  and every server error (5xx) are retried, and nothing else answered is;
- a connection that failed or timed out is retried, found through the chain of
  causes as the SDK finds it;
- the wait is what the API asked - `retry-after-ms`, else `retry-after` as
  seconds, else as a date - when that is more than nothing and at most a
  minute; otherwise half a second, doubling per retry made, capped at eight,
  and shortened by up to a quarter at random. A `retry-after-ms` that reads as
  a figure decides alone, even out of range: `retry-after` is not read then.

One difference, deliberate: a spending cap is never retried. The API says it as
a 429 like any rate limit, and the SDK retries it, but it answers the same until
somebody raises the cap, so the wait is time the agent does not have.

What the SDK never retries because it fails outside its attempt - an error
event inside a stream that answered 200, or a stream cut while it is read - is
not retried here either, and falls out of the same rules: the first is a 200,
and the second is the transport's own error, not the SDK's.
"""

from __future__ import annotations

import email.utils
from typing import Final

import anthropic
import httpx2

# The headers the API says whether and when to retry in (Anthropic's errors and
# rate-limits pages, and the SDK that reads them).
SHOULD_RETRY_HEADER: Final = "x-should-retry"
RETRY_AFTER_HEADER: Final = "retry-after"
RETRY_AFTER_MS_HEADER: Final = "retry-after-ms"
_SAYS_RETRY: Final = "true"
_SAYS_DO_NOT_RETRY: Final = "false"

# Where an error's body says what went wrong (Anthropic's errors page): the
# error under `error`, its words under `message`, and - for a rate limit - a
# code under `details` that says whether it is the spending cap.
ERROR_KEY: Final = "error"
DETAILS_KEY: Final = "details"
ERROR_CODE_KEY: Final = "error_code"

# How a rate limit that is really the account's spending cap is told apart from
# one that will lift in a moment (Anthropic's rate-limits page, "Reaching your
# spend cap"): the code in the error's details. A cap answers the same until
# somebody raises it, so it is never the model being unavailable for now.
SPEND_CAP_ERROR_CODE: Final = "enforced_spend_limit_reached"

# The statuses the SDK retries below the server errors.
_REQUEST_TIMEOUT: Final = 408
_LOCK_TIMEOUT: Final = 409
_RATE_LIMITED: Final = 429
_SERVER_ERRORS_FROM: Final = 500

# The SDK's own schedule (`anthropic/_constants.py`): the first wait, the
# longest, and the longest wait the API may ask for and be obeyed.
_FIRST_WAIT: Final = 0.5
_LONGEST_WAIT: Final = 8.0
_LONGEST_WAIT_ASKED: Final = 60.0
# How much of a wait the jitter may take away.
_JITTER_SHARE: Final = 0.25

_MILLISECONDS: Final = 1000


def is_the_spend_cap(failed: anthropic.APIStatusError) -> bool:
    """Whether the error's details carry the spending cap's code."""
    body = failed.body
    error = body.get(ERROR_KEY) if isinstance(body, dict) else None
    details = error.get(DETAILS_KEY) if isinstance(error, dict) else None

    return isinstance(details, dict) and details.get(ERROR_CODE_KEY) == SPEND_CAP_ERROR_CODE


def the_wait_before_retrying(failure: BaseException,
                             retries_made: int,
                             jitter: float,
                             at: float) -> float | None:
    """How many seconds to wait before asking again after `failure`, or `None`
    where it is not asked again.

    `retries_made` is how many retries came before this one, `jitter` a draw in
    [0, 1), and `at` the wall clock's reading, in seconds since the epoch, that
    a `retry-after` date is measured against.
    """
    failed = _what_failed(failure)

    if failed is None:
        return None

    if isinstance(failed, anthropic.APIConnectionError):
        return _the_schedules_wait(retries_made, jitter)

    if not _retried(failed):
        return None

    asked = _the_wait_asked(failed.response.headers, at)

    if asked is not None and 0 < asked <= _LONGEST_WAIT_ASKED:
        return asked

    return _the_schedules_wait(retries_made, jitter)


def _what_failed(failure: BaseException
                 ) -> anthropic.APIStatusError | anthropic.APIConnectionError | None:
    """The answer that failed, or the connection that was lost, found through
    the chain of causes as the SDK finds it - the first met - or `None` where
    the failure is neither."""
    seen: set[int] = set()
    current: BaseException | None = failure

    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, anthropic.APIStatusError | anthropic.APIConnectionError):
            return current
        current = current.__cause__

    return None


def _retried(answered: anthropic.APIStatusError) -> bool:
    if is_the_spend_cap(answered):
        return False

    says = answered.response.headers.get(SHOULD_RETRY_HEADER)

    if says == _SAYS_RETRY:
        return True

    if says == _SAYS_DO_NOT_RETRY:
        return False

    status = answered.response.status_code

    return (status in (_REQUEST_TIMEOUT, _LOCK_TIMEOUT, _RATE_LIMITED)
            or status >= _SERVER_ERRORS_FROM)


def _the_wait_asked(headers: httpx2.Headers, at: float) -> float | None:
    """What the API asked to be waited, read as the SDK reads it: milliseconds
    first, then seconds, then a date."""
    in_milliseconds = _a_figure(headers.get(RETRY_AFTER_MS_HEADER))

    if in_milliseconds is not None:
        return in_milliseconds / _MILLISECONDS

    said = headers.get(RETRY_AFTER_HEADER)
    in_seconds = _a_figure(said)

    if in_seconds is not None:
        return in_seconds

    as_a_date = email.utils.parsedate_tz(said) if said is not None else None

    return None if as_a_date is None else float(email.utils.mktime_tz(as_a_date) - at)


def _a_figure(said: str | None) -> float | None:
    """A header read as a number, as the SDK reads one - fractions allowed -
    or `None` where it is absent or no number."""
    if said is None:
        return None

    try:
        return float(said)
    except ValueError:
        return None


def _the_schedules_wait(retries_made: int, jitter: float) -> float:
    return min(_FIRST_WAIT * 2.0 ** retries_made, _LONGEST_WAIT) * (1 - _JITTER_SHARE * jitter)
