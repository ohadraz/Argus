"""A write to GitHub, made again where GitHub failed it for a moment.

GitHub answered 500 to one pull request in a live run, during an incident of
its own, and a fix Code-Fix had written was reported as one that could not be
proposed. A server's transient fault is no refusal, so a write that never reached
GitHub, or that GitHub answered with a 5xx, is made again - as many times and
as far apart as configured. What the repository refused, a 4xx, is made once:
asked again, a refusal is refused again. A write put off over a rate limit is
made once too, though the limit is transient: GitHub asks that nothing be sent
until it is over, and these tries are made within a second or so. Nor is it sent
while a limit is waited out: `rate_limits` then answers it and its look alike, as
GitHub answered when the limit was reached.

A failure can come back for a write the server carried out. Made again, a pull
request or a branch is then refused as one that exists - so before each try the
write is looked for, and one that landed is the answer. Before the first try
too, because the first try of a tool can be its second asking: a call whose
answer was lost on its way back to the walk is asked again over a new session,
and by then the write is there. A look that fails is no answer either way, and
the write is made: what it risks is a refusal, never a second pull request or a
second branch. A look that finds the place taken by something the write did not
make is an answer, and the refusal it raises is the write's.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Final

import httpx2

from code_host.github.answers import what_went_wrong

logger = logging.getLogger(__name__)

HttpGet = Callable[..., httpx2.Response]
HttpPost = Callable[..., httpx2.Response]
Sleep = Callable[[float], None]

# The first status a server answers its own fault with, rather than the
# request's.
_A_SERVER_FAULT: Final = 500

_MILLISECONDS_IN_A_SECOND: Final = 1000

# What a refusal says, in the two places GitHub puts it. `message` is the
# headline and is often only "Validation Failed"; `errors` is where the sentence
# a person can act on lives - which field was wrong and why.
MESSAGE_FIELD: Final = "message"
ERRORS_FIELD: Final = "errors"


class TakenByOtherWork(Exception):
    """A look found the place the write would land already taken, by something
    the write did not make.

    The one thing a look may raise that is an answer rather than a failed look:
    made, the write would be refused as one that exists, and what it would be
    refused over is not this write's to report as made. Raised on rather than
    passed over, so the write is never tried.
    """


def with_retries[T](attempt: Callable[[], T],
                    *,
                    asked_for: str,
                    retries: int,
                    wait_ms: int,
                    landed: Callable[[], T | None] | None,
                    sleep: Sleep = time.sleep) -> T:
    """What `attempt` answers, made again up to `retries` times - tries after
    the first - where GitHub failed it for a moment, `wait_ms` before each.
    `asked_for` is what the request is for, naming its repository: it is how a
    line about a request that failed says which one it was.

    `landed` is asked before each try whether the write is already there - the
    first included, with no wait before it, since nothing has failed yet - and
    what it answers, where it answers anything, is returned instead. And once
    more before a failure is raised: a write refused as one that exists may be
    refused over itself, found by a look that failed the first time, and a
    last try GitHub answered with a 5xx may have landed all the same. `None`
    says that asking twice is harmless and there is nothing to look for: a read,
    or an object nothing points at.

    Raises the failure as it came for anything else, and for the last try,
    where that look finds nothing - and `TakenByOtherWork` where a look raised
    it.
    """
    if (found := _what_landed(landed, asked_for)) is not None:
        return found

    for tries_left in range(retries, -1, -1):
        try:
            return attempt()
        except Exception as error:
            if not tries_left or not _a_passing_fault(error):
                if (found := _what_landed(landed, asked_for)) is not None:
                    return found

                raise

            logger.warning("request to GitHub failed, trying again",
                           extra={"asked_for": asked_for,
                                  "failure": said_of(error),
                                  "tries_left": tries_left})

        sleep(wait_ms / _MILLISECONDS_IN_A_SECOND)

        if (found := _what_landed(landed, asked_for)) is not None:
            return found

    raise AssertionError("Unreachable: the last try returns or raises.")


def said_of(error: Exception) -> str:
    """A failed write as GitHub answered it - its status and the words for it -
    or the failure's own words where there was no answer.

    The HTTP library's sentence names the address again and sends a reader to
    a page about status codes, on a line that already says where it wrote.
    A failure with no words of its own - a timeout raised bare - is said by
    its kind, so the line still says what went wrong.
    """
    if isinstance(error, httpx2.HTTPStatusError):
        answered = error.response

        return f"GitHub answered {answered.status_code} {answered.reason_phrase}".rstrip()

    return what_went_wrong(error)


def what_the_repository_said(error: Exception) -> str:
    """The refusal in the repository's own words, or nothing to add.

    A status line is not a diagnosis. GitHub answers 422 to a body past its
    length limit, a head branch that does not exist and a diff with nothing in
    it alike, and says which in the response it sends - so a message carrying
    only the code leaves an operator with a number and a walk nobody can
    explain. It cost exactly that once: a fix was refused for a reason that took
    reading the model's own recorded answer to find.

    Both places it puts one. `message` is often just "Validation Failed", and
    the sentence worth reading is inside `errors`.

    Nothing to add where there is nothing to read - a transport error that never
    reached a response, a body that is not JSON, a refusal with no words in it.
    This runs while an exception is already being raised, so it may not raise
    one of its own: a diagnostic that fails takes the original failure with it.
    """
    response = getattr(error, "response", None)

    if response is None:
        return ""

    try:
        said = response.json()
    except Exception:
        return ""

    if not isinstance(said, dict):
        return ""

    words = [str(said[MESSAGE_FIELD])] if said.get(MESSAGE_FIELD) else []
    words += [
        str(problem[MESSAGE_FIELD])
        for problem in said.get(ERRORS_FIELD) or []
        if isinstance(problem, dict) and problem.get(MESSAGE_FIELD)
    ]

    return f" - the repository said: {'; '.join(words)}" if words else ""


def _a_passing_fault(error: BaseException | None) -> bool:
    """Whether a failure is GitHub's for a moment rather than the request's: a
    write that never reached it, or one it answered with a 5xx - itself, or
    what it was raised from, since a step says its own failure in words of its
    own over GitHub's."""
    if error is None:
        return False

    if isinstance(error, httpx2.HTTPStatusError):
        return error.response.status_code >= _A_SERVER_FAULT

    return isinstance(error, httpx2.TransportError) or _a_passing_fault(error.__cause__)


def _what_landed[T](landed: Callable[[], T | None] | None, asked_for: str) -> T | None:
    if landed is None:
        return None

    try:
        return landed()
    except TakenByOtherWork:
        raise
    except Exception:
        logger.warning("could not look for a write GitHub may have carried out",
                       exc_info=True, extra={"asked_for": asked_for})

        return None
