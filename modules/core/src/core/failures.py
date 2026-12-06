"""How a failure is said, in a way that is never empty."""

from __future__ import annotations


def said_in_its_words(failure: BaseException) -> str:
    """`failure` said by its own words, or by its type where it has none.

    For a failure caught as the answer to a call - a read, a write, a put-back,
    a filing - and said as why that call went unanswered, whatever the handler
    caught. What reaches such a handler is the answer of whatever was asked: a
    tier's refusal, a port's failure, a transport's error, in words written for
    whoever asked. A tier names the type of its own crashes before its words
    leave it.

    Some carry no words - a bare `TimeoutError` is the one that cost a recording
    run - and `str` on those is the empty string, which reaches the page as a
    sentence stopping at its own colon. The type is always there, so it is what
    stands in.
    """
    return str(failure).strip() or type(failure).__name__


def said_with_its_type(failure: BaseException) -> str:
    """`failure` said by its type and its own words - `KeyError: 'createdAt'` -
    or by its type alone where it has no words, as a bare `TimeoutError` has.

    For where Argus's own code failed, rather than anything it asked: a tool's
    crash its server did not anticipate, a walk that stopped, a stored row its
    reader could not read. Those words were never written to be read: a
    `KeyError` says only the key it missed, and a sentence ending at its own
    colon says nothing.
    """
    kind = type(failure).__name__
    words = str(failure).strip()

    return f"{kind}: {words}" if words else kind
