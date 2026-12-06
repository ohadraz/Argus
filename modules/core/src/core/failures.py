"""How a failure is said where its type is part of the account."""

from __future__ import annotations


def said_with_its_type(failure: BaseException) -> str:
    """`failure` said by its type and its own words - `KeyError: 'createdAt'` -
    or by its type alone where it has no words, as a bare `TimeoutError` has.

    For where a failure may be one nobody foresaw, whose words were never
    written to be read: a `KeyError` says only the key it missed, and a
    sentence ending at its own colon says nothing. Where a caller knows a
    failure was raised to be read, it says the words alone.
    """
    kind = type(failure).__name__
    words = str(failure).strip()

    return f"{kind}: {words}" if words else kind
