"""The moment an HTTP answer says it was given, read off its `Date`.

One reading for every adapter that dates a change by the server's clock rather
than Argus's, because two readings are two answers to whether a date naming no
zone is UTC. RFC 9110 (5.6.7) has a recipient accept three formats, and every
HTTP date is GMT - the asctime one is simply the format that does not say so.

An answer with no `Date` and one whose `Date` reads as no moment are told
apart: what each means is the caller's to decide, and only the second says
the server answered wrongly.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx2
import pytest
from argus_testkit import Scenario, an_error_was_raised, attempting, the_answer_was
from http_applying import the_date_on

# RFC 9110's own example moment, and its spellings of it in each of the three
# formats a recipient accepts.
THE_MOMENT_RFC_9110_SPELLS = datetime(1994, 11, 6, 8, 49, 37, tzinfo=UTC)
THE_IMF_FIXDATE = "Sun, 06 Nov 1994 08:49:37 GMT"
THE_OBSOLETE_RFC_850_DATE = "Sunday, 06-Nov-94 08:49:37 GMT"
THE_ASCTIME_DATE = "Sun Nov  6 08:49:37 1994"
# A date in the IMF-fixdate shape whose year no `datetime` holds: it parses, and
# its numbers overflow on the way to a moment.
A_DATE_PAST_ANY_MOMENT = THE_IMF_FIXDATE.replace("1994", "99999999999999999999")


def _an_answer_dated(date: str | None) -> httpx2.Response:
    """An answer carrying `date` as its `Date` header, or none where it is `None`."""
    return httpx2.Response(200, headers={} if date is None else {"Date": date})


@pytest.mark.unit
@pytest.mark.parametrize(
    "date",
    [THE_IMF_FIXDATE, THE_OBSOLETE_RFC_850_DATE, THE_ASCTIME_DATE],
    ids=["IMF-fixdate", "obsolete RFC 850", "asctime"]
)
def test_an_answer_is_dated_by_its_date_in_every_format_a_recipient_accepts(
    date: str
) -> None:
    # The asctime spelling names no zone; read in this process's zone, it would
    # move with the machine, and compared with an aware moment it would raise.
    Scenario() \
        .given(an_answer := _an_answer_dated(date)) \
        .when(lambda: the_date_on(an_answer)) \
        .then(the_answer_was(THE_MOMENT_RFC_9110_SPELLS))


@pytest.mark.unit
@pytest.mark.parametrize("date", [None, ""], ids=["no date", "an empty date"])
def test_an_answer_with_no_date_is_dated_by_nothing(date: str | None) -> None:
    Scenario() \
        .given(an_answer := _an_answer_dated(date)) \
        .when(lambda: the_date_on(an_answer)) \
        .then(the_answer_was(None))


@pytest.mark.unit
@pytest.mark.parametrize(
    "some_date_that_is_not_one",
    ["the day before yesterday", A_DATE_PAST_ANY_MOMENT],
    ids=["unreadable", "a year no moment holds"]
)
def test_a_date_that_reads_as_no_moment_is_refused(some_date_that_is_not_one: str) -> None:
    # Refused as every unreadable date is, whatever it overflowed on the way:
    # a caller expecting one error for a date that is none must get that one.
    Scenario() \
        .given(an_answer := _an_answer_dated(some_date_that_is_not_one)) \
        .when(attempting(lambda: the_date_on(an_answer))) \
        .then(an_error_was_raised(ValueError))
