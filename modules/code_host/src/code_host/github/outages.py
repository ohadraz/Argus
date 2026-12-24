"""Whether a read GitHub did not answer failed of GitHub being out of reach.

A read that failed leaves its caller with the same thing either way: it does not
know what the code says. What differs is whether that is transient. A loop that asks
again every few minutes sleeps an outage off for as long as it lasts, and has to
hear of a credential GitHub refuses, or of an answer nothing here can read,
since neither gets better by waiting.

Another question than the one `retries` asks, and so another rule. That one is
whether a write made again *at once* may fare better, and a rate limit is where
the two part: it is transient, and GitHub asks that nothing be sent until it is over -
"Continuing to make requests while you are rate limited may result in the
banning of your integration" (docs.github.com, "Best practices for using the
REST API").
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any, Final

import httpx2

from code_host.failures import RepositoryUnavailable, RepositoryUnreadable

# How GitHub says a limit on its answers was reached. The status is a refusal's
# own, "a `403` or `429` response", and what tells the two apart is beside it:
# no requests left, a time to wait, or - where a secondary limit carries neither
# header - the answer's own message alone (docs.github.com, "Rate limits for the
# REST API").
REMAINING_HEADER: Final = "x-ratelimit-remaining"
RETRY_AFTER_HEADER: Final = "retry-after"
MESSAGE_FIELD: Final = "message"
NONE_REMAINING: Final = "0"
A_RATE_LIMIT_IN_WORDS: Final = "rate limit"

# A request the HTTP library would not send: an address with no scheme, a header
# that cannot be written. It counts these among the failures to be answered, and
# they are a setting's - the same request is refused the same way for ever.
_NEVER_SENT: Final = (httpx2.UnsupportedProtocol, httpx2.LocalProtocolError)


def unread(said: str, error: Exception) -> RepositoryUnreadable:
    """What a read that failed of `error` raises, in the words `said`:
    `RepositoryUnavailable` where GitHub was out of reach for now, and
    `RepositoryUnreadable` for everything else.

    The words are the caller's whichever it is. A model is told them, and which
    of the two it was is for whoever asks again."""
    if _out_of_reach(error):
        return RepositoryUnavailable(said)

    return RepositoryUnreadable(said)


def _out_of_reach(error: Exception) -> bool:
    """Whether GitHub gave no answer, failed for itself, or put the request off."""
    if isinstance(error, httpx2.HTTPStatusError):
        return error.response.is_server_error or _a_rate_limit(error.response)

    return isinstance(error, httpx2.TransportError) and not isinstance(error, _NEVER_SENT)


def _a_rate_limit(answered: httpx2.Response) -> bool:
    if answered.status_code == HTTPStatus.TOO_MANY_REQUESTS:
        return True

    return answered.status_code == HTTPStatus.FORBIDDEN and (
        answered.headers.get(REMAINING_HEADER) == NONE_REMAINING
        or RETRY_AFTER_HEADER in answered.headers
        or A_RATE_LIMIT_IN_WORDS in _the_message_of(answered).casefold()
    )


def _the_message_of(answered: httpx2.Response) -> str:
    """GitHub's own words for its refusal, or none where it is not in the shape
    GitHub refuses in - which a proxy's page, for one, is not."""
    try:
        body: Any = answered.json()
    except ValueError:
        return ""

    return str(body.get(MESSAGE_FIELD, "")) if isinstance(body, dict) else ""
