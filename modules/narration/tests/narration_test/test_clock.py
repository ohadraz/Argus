"""Wire-format instants, said the way a person reads them.

The tools speak `2026-08-30T10:14:00Z` to each other; a reader sitting beside a
wall clock wants `10:14`. Only the rendering changes - the moment is whichever
one was recorded - so every expectation here is derived from the instant that
went in rather than written out beside it, and a rendering that quietly moved
an instant would fail rather than agree with a second copy somebody typed.

Which instant it is never matters. What matters is what is done to it: trimmed
to a minute, kept to the second, given its date back when a window crosses one,
or handed back untouched because it was never a time at all.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from core import to_iso
from narration import said_as_a_day
from narration.clock import a_minute, a_moment, a_moment_with_its_day, a_window, is_a_moment


@pytest.mark.unit
def test_an_instant_is_said_the_way_a_clock_says_it() -> None:
    # The raw value stays reachable in the markup that carries it - it is what
    # the metrics rows are keyed by - so nothing is lost by not printing it.
    some_instant = "2026-08-30T10:14:00Z"
    the_clock_time_it_reads_as = some_instant[11:16]

    Scenario() \
        .given(some_instant) \
        .when(lambda: a_minute(some_instant)) \
        .then(the_answer_was(the_clock_time_it_reads_as))


@pytest.mark.unit
def test_a_minute_beside_another_on_the_same_day_needs_no_date() -> None:
    # The ordinary window: both ends inside one day, and a date on either would
    # be noise in a sentence a reader is scanning during an incident.
    some_instant = "2026-08-30T10:14:00Z"
    another_instant_that_day = "2026-08-30T19:16:00Z"
    the_clock_time_it_reads_as = some_instant[11:16]

    Scenario() \
        .given(some_instant) \
        .when(lambda: a_minute(some_instant, beside=another_instant_that_day)) \
        .then(the_answer_was(the_clock_time_it_reads_as))


@pytest.mark.unit
def test_a_minute_beside_one_on_another_day_carries_its_date() -> None:
    # The change channel is asked about the twenty-four hours before the onset,
    # and a clock time alone renders that as "18:13 to 18:13" - a window a
    # reader can only read as a bug.
    some_instant = "2026-08-30T19:16:00Z"
    an_instant_the_day_before = "2026-08-29T19:16:00Z"
    the_date_it_falls_on = "Aug 30"
    the_clock_time_it_reads_as = some_instant[11:16]

    Scenario() \
        .given(some_instant) \
        .when(lambda: a_minute(some_instant, beside=an_instant_the_day_before)) \
        .then(the_answer_was(f"{the_date_it_falls_on} {the_clock_time_it_reads_as}"))


@pytest.mark.unit
def test_something_that_is_not_a_time_is_shown_exactly_as_it_arrived() -> None:
    # The string came out of a recorded event. Blanked, a page would be hiding
    # the one clue to why it looks wrong; guessed at, it would be inventing an
    # instant nothing recorded.
    some_value_that_is_not_a_time = "whenever the ramp finished"

    Scenario() \
        .given(some_value_that_is_not_a_time) \
        .when(lambda: a_minute(some_value_that_is_not_a_time)) \
        .then(the_answer_was(some_value_that_is_not_a_time))


@pytest.mark.unit
def test_a_log_lines_own_stamp_is_kept_to_the_second() -> None:
    # A minute is the granularity a reader reads at; a log line's stamp is the
    # granularity it was written at, and two lines in one minute are still two
    # lines.
    some_instant = "2026-08-30T10:14:37Z"
    the_second_it_reads_as = some_instant[11:19]

    Scenario() \
        .given(some_instant) \
        .when(lambda: a_moment(some_instant)) \
        .then(the_answer_was(the_second_it_reads_as))


@pytest.mark.unit
def test_a_moment_on_the_minute_is_said_to_the_minute() -> None:
    # As every instant is said: "deployed at 19:07:00" claims a precision
    # nothing measured, and beside the page's "19:07" it is one instant spelled
    # two ways.
    some_instant = "2026-08-30T10:14:00Z"
    the_minute_it_reads_as = some_instant[11:16]

    Scenario() \
        .given(some_instant) \
        .when(lambda: a_moment(some_instant)) \
        .then(the_answer_was(the_minute_it_reads_as))


@pytest.mark.unit
def test_a_moment_beside_another_on_the_same_day_needs_no_date() -> None:
    some_instant = "2026-08-30T19:16:07Z"
    another_instant_that_day = "2026-08-30T10:13:00Z"
    the_second_it_reads_as = some_instant[11:19]

    Scenario() \
        .given(some_instant) \
        .when(lambda: a_moment(some_instant, beside=another_instant_that_day)) \
        .then(the_answer_was(the_second_it_reads_as))


@pytest.mark.unit
def test_a_moment_beside_one_on_another_day_carries_its_date() -> None:
    # A pod placed a week after the onset, said as a time of day alone, reads
    # as one placed the same day.
    some_instant = "2026-09-05T10:13:07Z"
    an_instant_days_before = "2026-08-30T10:13:00Z"
    the_date_it_falls_on = "Sep 05"
    the_second_it_reads_as = some_instant[11:19]

    Scenario() \
        .given(some_instant) \
        .when(lambda: a_moment(some_instant, beside=an_instant_days_before)) \
        .then(the_answer_was(f"{the_date_it_falls_on} {the_second_it_reads_as}"))


@pytest.mark.unit
def test_a_moment_said_with_its_day_carries_its_date_whatever_day_it_is() -> None:
    # A pod started on the onset's day, said bare in a line recorded the day
    # after, read as a time of the line's day.
    some_instant = "2026-08-30T19:16:07Z"

    Scenario() \
        .given(some_instant) \
        .when(lambda: a_moment_with_its_day(some_instant)) \
        .then(the_answer_was("Aug 30 19:16:07"))


@pytest.mark.unit
def test_a_moment_said_with_its_day_that_is_no_time_is_shown_exactly_as_it_arrived() -> None:
    some_value = "not a time"

    Scenario() \
        .given(some_value) \
        .when(lambda: a_moment_with_its_day(some_value)) \
        .then(the_answer_was(some_value))


@pytest.mark.unit
def test_a_timestamp_is_recognised_as_one() -> None:
    # What tells a log line's stamp from the first word of its message.
    some_instant = "2026-08-30T10:14:00Z"

    Scenario() \
        .given(some_instant) \
        .when(lambda: is_a_moment(some_instant)) \
        .then(_it_is(expected=True))


@pytest.mark.unit
def test_the_first_word_of_a_message_is_not_a_timestamp() -> None:
    # The service is free to write a line with no stamp at all, and Argus still
    # read it.
    some_word_a_line_opens_with = "io-shop:"

    Scenario() \
        .given(some_word_a_line_opens_with) \
        .when(lambda: is_a_moment(some_word_a_line_opens_with)) \
        .then(_it_is(expected=False))


@pytest.mark.unit
def test_a_window_with_both_ends_says_how_long_it_was_and_where_it_ended() -> None:
    # "Aug 29 19:16 to Aug 30 19:16" is arithmetic the reader has to do to find
    # out it is a day. The span said outright is the same window already
    # understood, and the end is kept because the end is what it is anchored on.
    some_window_minutes = 10
    some_end = datetime(2026, 8, 30, 10, 14, tzinfo=UTC)
    some_start = some_end - timedelta(minutes=some_window_minutes)

    Scenario() \
        .given(some_start) \
        .when(lambda: a_window(to_iso(some_start), to_iso(some_end))) \
        .then(the_answer_was(f"the {some_window_minutes} minutes before {some_end:%H:%M}"))


@pytest.mark.unit
@pytest.mark.parametrize(("span", "said"), [
    (timedelta(hours=24), "1 day"),
    (timedelta(days=1, minutes=6), "1 day 6 minutes")
], ids=["a-day", "a-day-and-minutes"])
def test_a_window_s_span_is_said_as_every_other_span_is(span: timedelta, said: str) -> None:
    # Days, hours and minutes, naming only the units it has, as the brief says
    # every span it is given. A day and six minutes read as "1446 minutes" is a
    # number a reader has to convert before it means anything, and said one way
    # here and another in the figure beside it, it is two spans to a reader.
    some_end = datetime(2026, 8, 30, 19, 16, tzinfo=UTC)
    some_start = some_end - span

    Scenario() \
        .given(some_start) \
        .when(lambda: a_window(to_iso(some_start), to_iso(some_end))) \
        .then(the_answer_was(f"the {said} before {said_as_a_day(some_end)} {some_end:%H:%M}"))


@pytest.mark.unit
def test_a_window_ending_on_a_second_says_its_end_to_that_second() -> None:
    # The change channel's window ends at the alert, which fires on a second.
    # Its span is said exactly, to the second, so its end is too: "the 1 day 5
    # minutes 54 seconds before 20:31" puts the window's start 54 seconds
    # earlier than it was.
    some_end = datetime(2026, 8, 30, 19, 16, 54, tzinfo=UTC)
    some_start = some_end - timedelta(minutes=10, seconds=54)

    Scenario() \
        .given(some_start) \
        .when(lambda: a_window(to_iso(some_start), to_iso(some_end))) \
        .then(the_answer_was(f"the 10 minutes 54 seconds before {some_end:%H:%M:%S}"))


@pytest.mark.unit
def test_a_window_on_another_day_from_its_line_carries_its_date() -> None:
    # A line written today about an hour a week ago: both ends fall on one day,
    # and said as a clock time alone the reader takes the hour for today's.
    some_end = datetime(2026, 10, 5, 12, 29, tzinfo=UTC)
    some_start = some_end - timedelta(hours=1)
    the_line_s_moment = some_end + timedelta(days=7)

    Scenario() \
        .given(some_start) \
        .when(lambda: a_window(to_iso(some_start), to_iso(some_end),
                               beside=to_iso(the_line_s_moment))) \
        .then(the_answer_was(f"the 1 hour before {said_as_a_day(some_end)} {some_end:%H:%M}"))


@pytest.mark.unit
def test_a_window_anchored_on_one_end_says_only_that_end() -> None:
    # A metrics read is anchored rather than bounded (spec §16), so it has one
    # end - and saying "to now" for the other would put a bound in the account
    # that the call never had.
    some_instant = "2026-08-30T10:14:00Z"
    the_clock_time_it_reads_as = some_instant[11:16]

    Scenario() \
        .given(some_instant) \
        .when(lambda: a_window(some_instant, None)) \
        .then(the_answer_was(f"anchored on {the_clock_time_it_reads_as}"))


@pytest.mark.unit
def test_a_window_anchored_on_a_second_says_that_second() -> None:
    # Anchored on the alert, which fires on a second: "anchored on 19:12" sat
    # beside lines saying the alert's 19:12:55, one instant said two ways.
    some_instant = "2026-08-30T10:14:37Z"
    the_second_it_reads_as = some_instant[11:19]

    Scenario() \
        .given(some_instant) \
        .when(lambda: a_window(some_instant, None)) \
        .then(the_answer_was(f"anchored on {the_second_it_reads_as}"))


@pytest.mark.unit
def test_a_window_with_only_an_end_says_what_it_reached_up_to() -> None:
    # The other half of the same asymmetry, and a different sentence because it
    # is a different request: this one was bounded and not anchored.
    some_instant = "2026-08-30T10:14:00Z"
    the_clock_time_it_reads_as = some_instant[11:16]

    Scenario() \
        .given(some_instant) \
        .when(lambda: a_window(None, some_instant)) \
        .then(the_answer_was(f"up to {the_clock_time_it_reads_as}"))


@pytest.mark.unit
def test_a_window_reaching_up_to_a_second_says_that_second() -> None:
    some_instant = "2026-08-30T10:14:37Z"
    the_second_it_reads_as = some_instant[11:19]

    Scenario() \
        .given(some_instant) \
        .when(lambda: a_window(None, some_instant)) \
        .then(the_answer_was(f"up to {the_second_it_reads_as}"))


@pytest.mark.unit
def test_a_window_anchored_on_another_day_from_its_line_carries_its_date() -> None:
    # A metrics read is anchored on the onset, and an onset a week before the
    # line asking about it is not that line's 11:58.
    some_anchor = datetime(2026, 10, 5, 11, 58, tzinfo=UTC)
    the_line_s_moment = some_anchor + timedelta(days=7)

    Scenario() \
        .given(some_anchor) \
        .when(lambda: a_window(to_iso(some_anchor), None, beside=to_iso(the_line_s_moment))) \
        .then(the_answer_was(f"anchored on {said_as_a_day(some_anchor)} {some_anchor:%H:%M}"))


@pytest.mark.unit
def test_a_window_reaching_up_to_another_day_from_its_line_carries_its_date() -> None:
    some_end = datetime(2026, 10, 5, 12, 29, tzinfo=UTC)
    the_line_s_moment = some_end + timedelta(days=7)

    Scenario() \
        .given(some_end) \
        .when(lambda: a_window(None, to_iso(some_end), beside=to_iso(the_line_s_moment))) \
        .then(the_answer_was(f"up to {said_as_a_day(some_end)} {some_end:%H:%M}"))


@pytest.mark.unit
def test_a_window_with_no_ends_at_all_says_so() -> None:
    # A retrieval that named neither end still happened, and the account says
    # what it asked for rather than leaving the clause empty.
    Scenario() \
        .given(no_window_at_all := (None, None)) \
        .when(lambda: a_window(*no_window_at_all)) \
        .then(the_answer_was("over no particular window"))


def _it_is(*, expected: bool) -> Assertion[bool]:
    def assertion(answered: object) -> bool:
        if answered is not expected:
            raise AssertionError(f"Expected [{expected}], got [{answered}].")

        return True

    return assertion
