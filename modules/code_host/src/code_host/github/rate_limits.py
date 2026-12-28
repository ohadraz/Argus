"""A rate limit of GitHub's, waited out before anything more is asked.

"Continuing to make requests while you are rate limited may result in the banning
of your integration" (docs.github.com, "Best practices for using the REST API"). So
whoever asks again before the limit is over - a loop at its next pass, a write
looking whether it landed - is answered here, with the answer GitHub already gave,
and nothing is sent.

How long is GitHub's to say: "you should not retry your request until after that
many seconds has elapsed" of `retry-after`, "until after the time specified by the
`x-ratelimit-reset` header" where no requests are left, and "wait for at least one
minute", longer each time, where it names neither.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from email.utils import parsedate_to_datetime
from http import HTTPStatus
from typing import Any, Final

import httpx2
from core import UNREADABLE

logger = logging.getLogger(__name__)

Asks = Callable[..., httpx2.Response]
Now = Callable[[], float]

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

# When the requests of a primary limit are given back, in UTC epoch seconds, and
# when GitHub wrote the answer that says so.
RESET_HEADER: Final = "x-ratelimit-reset"
DATE_HEADER: Final = "date"

# The parameters a request's address carries, as the HTTP library takes them.
_PARAMS_OPTION: Final = "params"

# Where the HTTP library keeps the words beside a status.
_REASON_EXTENSION: Final = "reason_phrase"

# What describes a body as it was sent. The one kept is unpacked already, and
# under these it would be unpacked again.
_OF_THE_BODY_AS_SENT: Final = ("content-encoding", "content-length", "transfer-encoding")

# How long a limit that names no time is waited out, in seconds: GitHub's minute
# at first, and no longer than an hour however often it is met again.
_AT_FIRST: Final = 60
_AT_MOST: Final = 3600


class RateLimit:
    """Whether GitHub may be asked now, for every request made under one
    credential: what one of them is told of a limit holds all of them, those made
    side by side on threads of their own included.

    Requests in flight together are not answered in the order they were sent in, so
    each end heard is numbered and a request is known by the last one heard when it
    was sent. An answer to one sent before a limit was heard says nothing of whether
    that limit is over, and a second refusal of it is the same limit, not another.

    GitHub asks for requests one after another rather than at once, and allows a
    hundred at once. Nothing here puts them in turn: a walk asks one thing at a
    time, so as many are ever in flight together as there are workers.

    `now` is this machine's steady clock, in seconds, and not the clock Argus reads
    the time from: GitHub counts real seconds, whatever time a stack is kept at.
    """

    def __init__(self, now: Now = time.monotonic) -> None:
        self._now = now
        self._answered: httpx2.Response | None = None
        self._over_at = 0.0
        self._naming_no_time = 0
        self._limits_heard = 0
        # Held while what is known of a limit is read or changed, and never while
        # GitHub is asked: one slow answer would hold every other request.
        self._knowing = threading.Lock()

    def kept_by(self, method: str, ask: Asks) -> Asks:
        """`ask`, which makes requests by `method`, sending nothing until a limit is
        over.

        Until then it answers what GitHub answered when the limit was reached, for
        the address asked for now, so whoever asked fails as it would have failed
        of GitHub's own refusal."""
        def asked(url: str, **options: Any) -> httpx2.Response:
            with self._knowing:
                kept = (self._answered if self._answered is not None
                        and self._now() < self._over_at else None)
                sent_after = self._limits_heard

            if kept is not None:
                return _said_again(kept,
                                   httpx2.Request(method, url, params=options.get(_PARAMS_OPTION)))

            answered = ask(url, **options)

            with self._knowing:
                self._hear(answered, sent_after)

            return answered

        return asked

    def _hear(self, answered: httpx2.Response, sent_after: int) -> None:
        """What `answered` says of a limit, to a request sent once `sent_after`
        limits had been heard."""
        none_heard_since = sent_after == self._limits_heard

        if not is_a_rate_limit(answered):
            if none_heard_since:
                self._answered = None
                self._naming_no_time = 0

            return

        wait = _the_seconds_named_in(answered)

        if not none_heard_since:
            self._hear_again(answered, wait)

            return

        if wait is None:
            wait = min(_AT_FIRST * 2 ** self._naming_no_time, _AT_MOST)
            self._naming_no_time += 1

        self._keep(answered, wait)

    def _hear_again(self, answered: httpx2.Response, wait: int | None) -> None:
        """The limit already heard, refusing one more request sent before it was:
        waited out for longer where this answer names a later end, and otherwise
        as it was."""
        if wait is not None and self._now() + wait > self._over_at:
            self._keep(answered, wait)

    def _keep(self, answered: httpx2.Response, wait: int) -> None:
        """Holds every request for `wait` seconds from now, and numbers the end: a
        later end is one more, since a request sent before it was heard says as
        little of it as of the first."""
        self._limits_heard += 1
        self._answered = answered
        self._over_at = self._now() + wait

        logger.warning("GitHub's rate limit was reached, nothing is asked of it until it is over",
                       extra={"wait_seconds": wait})


def is_a_rate_limit(answered: httpx2.Response) -> bool:
    """Whether GitHub refused a request over a limit on its answers, rather than
    over the request."""
    if answered.status_code == HTTPStatus.TOO_MANY_REQUESTS:
        return True

    return answered.status_code == HTTPStatus.FORBIDDEN and (
        answered.headers.get(REMAINING_HEADER) == NONE_REMAINING
        or RETRY_AFTER_HEADER in answered.headers
        or A_RATE_LIMIT_IN_WORDS in _the_message_of(answered).casefold()
    )


def _the_seconds_named_in(answered: httpx2.Response) -> int | None:
    """How long GitHub asks to be left alone, or `None` where it names no time that
    is still ahead. Where it names two, the later."""
    named = (_the_seconds_to_wait(answered), _the_seconds_to_the_reset(answered))

    return max((seconds for seconds in named if seconds is not None and seconds > 0), default=None)


def _the_seconds_to_wait(answered: httpx2.Response) -> int | None:
    try:
        return int(answered.headers.get(RETRY_AFTER_HEADER, ""))
    except ValueError:
        return None


def _the_seconds_to_the_reset(answered: httpx2.Response) -> int | None:
    """From when GitHub wrote the answer to when it gives requests back - both by
    its own clock, so that what this machine's says of the time plays no part.

    Nothing where requests are left: every answer carries a reset, and it is then
    not what is waited for."""
    if answered.headers.get(REMAINING_HEADER) != NONE_REMAINING:
        return None

    try:
        reset = int(answered.headers.get(RESET_HEADER, ""))
        written = parsedate_to_datetime(answered.headers.get(DATE_HEADER, ""))
    except ValueError:
        return None

    return reset - int(written.timestamp())


def _said_again(answered: httpx2.Response, request: httpx2.Request) -> httpx2.Response:
    """GitHub's answer to an earlier request, as the answer to `request`: its
    status and its words, and the headers a limit may be known by alone."""
    return httpx2.Response(
        answered.status_code,
        headers=[(name, value) for name, value in answered.headers.multi_items()
                 if name.lower() not in _OF_THE_BODY_AS_SENT],
        content=answered.content,
        request=request,
        extensions={name: said for name, said in answered.extensions.items()
                    if name == _REASON_EXTENSION}
    )


def _the_message_of(answered: httpx2.Response) -> str:
    """GitHub's own words for its refusal, or none where it is not in the shape
    GitHub refuses in - which a proxy's page, for one, is not."""
    try:
        body: Any = answered.json()
    except UNREADABLE:
        return ""

    return str(body.get(MESSAGE_FIELD, "")) if isinstance(body, dict) else ""
