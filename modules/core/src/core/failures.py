"""How a failure is said, in a way that is never empty, and what reading somebody
else's answer fails with where it is in no shape its reader knows."""

from __future__ import annotations

from typing import Final

from pydantic import ValidationError

# What reading somebody else's answer raises where it is in another shape than its
# reader expects: a body that is no JSON, or one nested past what the parser follows,
# a field missing, a value of another kind than the field holds, a moment that is no
# moment, and a number no whole one holds - JSON's `1e999` reads as infinity, which
# `int` refuses with an `OverflowError`. An adapter that reads an answer says each as
# its port's own failure: raw, it goes past the answer every caller has for a source
# nobody could read. A model's refusal of a value is a `ValueError`, and so among them.
UNREADABLE: Final = (AttributeError, LookupError, TypeError, ValueError, ArithmeticError,
                     RecursionError)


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


def where_out_of_shape(error: ValidationError, whole: str) -> str:
    """Each place in a vendor's answer that was not in the shape its vendor
    documents, by the answer's own names, once each - `data.0.from` - and
    `the {whole} itself` where it was all of it.

    For an adapter that read an answer through a model and found it out of
    shape. None of pydantic's own wording: it names the adapter's models, which
    nobody outside it knows, and it moves between pydantic's releases.

    Only for models that hold no union but `X | None` and no mapping keyed by
    anything but `str`. pydantic writes its own words into a place for the
    rest: `value.int` for `int | str`, the member model's name for a union of
    models, and `[key]` for a key it could not read.
    """
    places = (
        ".".join(str(part) for part in problem["loc"]) or f"the {whole} itself"
        for problem in error.errors(include_url=False, include_input=False)
    )

    return ", ".join(dict.fromkeys(places))
