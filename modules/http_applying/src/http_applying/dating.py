"""The moment an HTTP answer says it was given, read off its `Date`.

One reading for every adapter that dates a change by the server's clock rather
than this process's, so that whether a date naming no zone is UTC has one
answer: every HTTP date is GMT, and RFC 9110 (5.6.7) has a recipient accept the
asctime format, which simply does not say so.
"""

from __future__ import annotations

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Final

import httpx2

# The header that says when an answer was given.
DATE_HEADER: Final = "Date"


def the_date_on(answered: httpx2.Response) -> datetime | None:
    """The moment `answered` says it was given, always aware - a `Date` naming
    no zone read as UTC - or `None` where it carries no `Date`.

    Raises `ValueError` where it carries one that reads as no moment, numbers
    too large for one included. The two are told apart because what each means
    is the caller's to decide - a write that landed has no moment to give, a
    read dated by nothing is refused - and only the second says the server
    answered wrongly.
    """
    dated = answered.headers.get(DATE_HEADER)

    if not dated:
        return None

    try:
        moment = parsedate_to_datetime(dated)
    except OverflowError as error:
        # A year or a day no `datetime` holds is a date that reads as no
        # moment, and is said as the one error every caller expects of that.
        raise ValueError(f"a Date no moment can be: {dated!r}") from error

    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
