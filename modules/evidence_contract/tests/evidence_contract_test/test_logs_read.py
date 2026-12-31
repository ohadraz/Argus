"""One read of a service's log, as the read tier hands it to its callers.

An entry carries its time apart from its text, and every place that writes one
down writes it the same way: with the time first. A read crosses the wire as
JSON, so what comes back has to be what went.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from core import the_second, to_iso
from evidence_contract import DatedEntry, LogsRead, Window

SOME_MOMENT = datetime(2026, 11, 25, 9, 0, 1, tzinfo=UTC)
A_FRACTION = timedelta(milliseconds=250)
SOME_WORDS = "ERROR io-shop: request failed"


@pytest.mark.unit
def test_an_entry_is_said_with_its_time_first() -> None:
    some_text = f"{SOME_WORDS}\nTraceback (most recent call last):"

    Scenario() \
        .given(an_entry := DatedEntry(at=SOME_MOMENT, text=some_text)) \
        .when(lambda: str(an_entry)) \
        .then(the_answer_was(f"{to_iso(SOME_MOMENT)} {some_text}"))


@pytest.mark.unit
def test_a_read_comes_back_from_json_as_it_went() -> None:
    # To the second from the start: a fraction kept until the read was written
    # down would leave a read unequal to itself read back.
    a_moment_with_a_fraction = SOME_MOMENT + A_FRACTION
    a_read = LogsRead(
        window=Window(start=SOME_MOMENT - timedelta(minutes=1),
                      end=SOME_MOMENT + timedelta(minutes=1)),
        entries=[DatedEntry(at=a_moment_with_a_fraction, text=SOME_WORDS)],
        remarks=["1 log line has no timestamp."]
    )

    Scenario() \
        .given(a_read) \
        .when(lambda: LogsRead.model_validate_json(a_read.model_dump_json())) \
        .then(all_of(
            the_answer_was(a_read),
            _its_one_entry_is_dated(the_second(a_moment_with_a_fraction))
        ))


@pytest.mark.unit
def test_an_entry_holding_what_no_column_keeps_can_be_sent_on_and_read_back() -> None:
    # A null opens a log truncated while it was written, and half an emoji ends a line
    # cut by a count of characters. Unreplaced, the answer cannot be encoded, or the event
    # that keeps the read is refused, and the incident goes on without its logs.
    dont_care_moment = datetime(2026, 9, 4, 22, 15, tzinfo=UTC)

    Scenario() \
        .given(
            entry := DatedEntry(at=dont_care_moment, text="\x00INFO thank you \ud83d")
        ) \
        .when(
            lambda: json.loads(entry.model_dump_json().encode())["text"]
        ) \
        .then(
            the_answer_was("\N{REPLACEMENT CHARACTER}INFO thank you \N{REPLACEMENT CHARACTER}")
        )


def _its_one_entry_is_dated(expected: datetime) -> Assertion[LogsRead]:
    def assertion(read: LogsRead) -> bool:
        dated = [entry.at for entry in read.entries]

        if dated != [expected]:
            raise AssertionError(f"Expected one entry dated [{expected}], got {dated}")

        return True

    return assertion
