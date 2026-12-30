"""One log entry as the service wrote it, read off into the columns a table shows.

The entry itself travels alongside whatever is made of it, because the entry is
the evidence: `when` and `message` are an arrangement for reading and never a
substitute for what came back. So every case here checks that the original
survived as well as that the arrangement is right.

The log store belongs to the service rather than to Argus. An entry it never
labelled is still one Argus read, and an entry that merely mentions an error
is not one at error level - which is why the level is looked for only where
the service writes one, and taken as prose everywhere else.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import Assertion, Scenario, all_of
from core import to_iso
from evidence_contract import DatedEntry
from narration.logs import LogLine, a_log_line, the_minutes_logged

SOME_MINUTE_AT = datetime(2026, 8, 30, 10, 12, tzinfo=UTC)
ANOTHER_MINUTE_AT = SOME_MINUTE_AT + timedelta(minutes=1)
# Each as an anchor on the page names it.
SOME_MINUTE = "2026-08-30T10:12"
ANOTHER_MINUTE = "2026-08-30T10:13"
SOME_MESSAGE = "io-shop: account page rendered"


@pytest.mark.unit
def test_every_level_the_service_writes_is_read_as_the_pages_own_name_for_it() -> None:
    # At a glance, in a page a reader is scanning while an incident runs. A wall
    # of undifferentiated lines is a wall. Asserted whole rather than one level
    # per test, because what matters is that the vocabularies line up.
    Scenario() \
        .given(
            an_entry_at_each_level := [
                _an_entry_at_level("INFO"),
                _an_entry_at_level("WARN"),
                _an_entry_at_level("WARNING"),
                _an_entry_at_level("ERROR")
            ]
        ) \
        .when(lambda: [a_log_line(entry).level for entry in an_entry_at_each_level]) \
        .then(_the_levels_are(["info", "warn", "warn", "error"]))


@pytest.mark.unit
def test_a_level_word_further_into_a_line_is_prose() -> None:
    # The service writes the level first. A line that mentions an error is not
    # a line at error level, and a page that reddened it would be reporting a
    # severity nobody claimed.
    some_entry_merely_mentioning_a_level = DatedEntry(
        at=SOME_MINUTE_AT, text="io-shop: an ERROR was mentioned here"
    )

    Scenario() \
        .given(some_entry_merely_mentioning_a_level) \
        .when(lambda: a_log_line(some_entry_merely_mentioning_a_level)) \
        .then(_it_is_at_no_level())


@pytest.mark.unit
def test_a_line_that_announces_no_level_is_still_shown_at_no_level() -> None:
    # The log store is the service's, not Argus's, and a line it never labelled
    # is still a line Argus read. Shown with its whole text as the message,
    # because there is no level token to take out of it.
    some_entry_announcing_no_level = DatedEntry(at=SOME_MINUTE_AT, text=SOME_MESSAGE)

    Scenario() \
        .given(some_entry_announcing_no_level) \
        .when(lambda: a_log_line(some_entry_announcing_no_level)) \
        .then(all_of(_it_is_at_no_level(), _its_message_reads(SOME_MESSAGE)))


@pytest.mark.unit
def test_the_level_token_is_taken_out_of_the_message_it_labelled() -> None:
    # It is shown as the row's own column. Left in the message as well, every
    # line would say its severity twice - once as a mark and once as a word.
    some_entry_at_a_level = _an_entry_at_level("ERROR")

    Scenario() \
        .given(some_entry_at_a_level) \
        .when(lambda: a_log_line(some_entry_at_a_level)) \
        .then(_its_message_reads(SOME_MESSAGE))


@pytest.mark.unit
def test_an_entry_is_carried_exactly_as_the_service_wrote_it() -> None:
    # The arrangement is for reading; the entry is the evidence. What the page
    # shows can always be checked against what came back, which is only true
    # while the original is still there to check against.
    some_entry_at_a_level = _an_entry_at_level("ERROR")

    Scenario() \
        .given(some_entry_at_a_level) \
        .when(lambda: a_log_line(some_entry_at_a_level)) \
        .then(_its_text_is(str(some_entry_at_a_level)))


@pytest.mark.unit
def test_a_line_says_its_entry_s_moment_to_the_second() -> None:
    # Two lines in one minute are still two lines, so when a line was logged is
    # said to the second.
    some_instant = SOME_MINUTE_AT + timedelta(seconds=37)

    Scenario() \
        .given(some_entry := DatedEntry(at=some_instant, text=SOME_MESSAGE)) \
        .when(lambda: a_log_line(some_entry)) \
        .then(all_of(_its_stamp_is(to_iso(some_instant)), _it_happened_at("10:12:37")))


@pytest.mark.unit
@pytest.mark.parametrize(("some_text", "its_level"), [
    pytest.param("2026-08-30 12:0{minute}:00,123 ERROR checkout: fallback unavailable",
                 "error", id="pythons-default-format"),
    pytest.param('{{"asctime": "2026-08-30 12:0{minute}:00,123", "level": "ERROR", '
                 '"message": "unavailable"}}',
                 "plain", id="json")
])
def test_a_line_is_dated_by_its_entry_whatever_its_text_opens_with(
    some_text: str, its_level: str
) -> None:
    # A store that dates its entries hands the text over as the service wrote it.
    # Dated by what it opens with, the first of these was said to be logged at
    # midnight and the second at no time. The level is still the first's own, past
    # the time its text opens with, and the second announces none where one is read.
    some_minutes = range(1, 9)
    some_noon = datetime(2026, 8, 30, 12, 0, tzinfo=UTC)

    Scenario() \
        .given(
            some_entries := [DatedEntry(at=some_noon + timedelta(minutes=minute),
                                        text=some_text.format(minute=minute))
                             for minute in some_minutes]
        ) \
        .when(lambda: [a_log_line(entry) for entry in some_entries]) \
        .then(all_of(
            _they_happened_at([f"12:0{minute}" for minute in some_minutes]),
            _they_are_all_at_level(its_level),
            _they_put_on_the_page([f"2026-08-30T12:0{minute}" for minute in some_minutes])
        ))


@pytest.mark.unit
def test_the_minutes_the_page_holds_lines_for_are_listed_once_each() -> None:
    # What a finding's link is matched against. A minute the page holds several
    # lines for is one row to link to, and the anchor is the minute rather than
    # the second because that is the granularity a finding cites.
    Scenario() \
        .given(
            two_minutes_of_lines := [
                a_log_line(DatedEntry(at=SOME_MINUTE_AT + timedelta(seconds=1),
                                      text=SOME_MESSAGE)),
                a_log_line(DatedEntry(at=SOME_MINUTE_AT + timedelta(seconds=37),
                                      text=f"{SOME_MESSAGE} again")),
                a_log_line(DatedEntry(at=ANOTHER_MINUTE_AT, text=f"{SOME_MESSAGE} later"))
            ]
        ) \
        .when(lambda: the_minutes_logged(two_minutes_of_lines)) \
        .then(_the_minutes_are([SOME_MINUTE, ANOTHER_MINUTE]))


def _an_entry_at_level(level: str) -> DatedEntry:
    """One entry at whatever level the service announced.

    The level goes where the service writes it - first of what it said -
    because where it sits is half of what the reading turns on.
    """
    return DatedEntry(at=SOME_MINUTE_AT, text=f"{level} {SOME_MESSAGE}")


def _the_levels_are(expected: list[str]) -> Assertion[list[str]]:
    def assertion(read: list[str]) -> bool:
        if read != expected:
            raise AssertionError(f"Expected the levels {expected}, got {read}")

        return True

    return assertion


def _it_is_at_no_level() -> Assertion[LogLine]:
    def assertion(line: LogLine) -> bool:
        if line.level != "plain":
            raise AssertionError(
                f"Expected a line at no level, got one at [{line.level}]."
            )

        return True

    return assertion


def _its_message_reads(expected: str) -> Assertion[LogLine]:
    def assertion(line: LogLine) -> bool:
        if line.message != expected:
            raise AssertionError(f"Expected [{expected}], got [{line.message}].")

        return True

    return assertion


def _its_text_is(expected: str) -> Assertion[LogLine]:
    def assertion(line: LogLine) -> bool:
        if line.text != expected:
            raise AssertionError(
                f"Expected the line to be carried as [{expected}], got [{line.text}]."
            )

        return True

    return assertion


def _its_stamp_is(expected: str) -> Assertion[LogLine]:
    def assertion(line: LogLine) -> bool:
        if line.stamp != expected:
            raise AssertionError(f"Expected the stamp [{expected}], got [{line.stamp}].")

        return True

    return assertion


def _it_happened_at(expected: str) -> Assertion[LogLine]:
    def assertion(line: LogLine) -> bool:
        if line.when != expected:
            raise AssertionError(f"Expected [{expected}], got [{line.when}].")

        return True

    return assertion


def _they_happened_at(expected: list[str]) -> Assertion[list[LogLine]]:
    def assertion(lines: list[LogLine]) -> bool:
        said = [line.when for line in lines]
        if said != expected:
            raise AssertionError(f"Expected the lines at {expected}, got them at {said}.")

        return True

    return assertion


def _they_are_all_at_level(expected: str) -> Assertion[list[LogLine]]:
    def assertion(lines: list[LogLine]) -> bool:
        levels = [line.level for line in lines]
        if levels != [expected] * len(lines):
            raise AssertionError(f"Expected every line at [{expected}], got {levels}.")

        return True

    return assertion


def _they_put_on_the_page(expected: list[str]) -> Assertion[list[LogLine]]:
    """The minutes a finding's link can land on, of the lines the page holds."""
    def assertion(lines: list[LogLine]) -> bool:
        minutes = the_minutes_logged(lines)
        if minutes != expected:
            raise AssertionError(f"Expected the page to hold {expected}, it holds {minutes}.")

        return True

    return assertion


def _the_minutes_are(expected: list[str]) -> Assertion[list[str]]:
    def assertion(minutes: list[str]) -> bool:
        if minutes != expected:
            raise AssertionError(f"Expected the minutes {expected}, got {minutes}")

        return True

    return assertion
