"""One retrieval that was served, as the dispatcher holds it and a later round
is told of it.

Two readers, and a claim for each. The dispatcher refuses a reading it has
already served, so two readings are one only where every part of them is - and
a read of a window narrowed to a text is not the whole window, nor the whole
window that narrowed read. A later round is told what was read in prose, so a
narrowed read has to say what it was narrowed to: told only the window, the
model would take the window as read whole and never ask for the lines it left
out.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario
from core import parse_iso
from investigation_contract import Reading, RetrievalChannel


@pytest.mark.unit
def test_a_narrowed_reading_of_a_window_is_said_as_the_window_and_then_the_text() -> None:
    some_window_start = "2026-08-20T10:30:00Z"
    some_window_end = "2026-08-20T11:08:00Z"
    some_text = "OutOfStockError"

    Scenario() \
        .given(
            a_reading := Reading(RetrievalChannel.LOGS, parse_iso(some_window_start),
                                 parse_iso(some_window_end), some_text)
        ) \
        .when(
            lambda: str(a_reading)
        ) \
        .then(
            _it_is_said_as(
                f'{RetrievalChannel.LOGS} from {some_window_start} to {some_window_end} '
                f'containing "{some_text}"'
            )
        )


@pytest.mark.unit
def test_a_narrowed_reading_of_no_window_is_said_as_the_channel_and_then_the_text() -> None:
    some_text = "OutOfStockError"

    Scenario() \
        .given(
            a_reading := Reading(RetrievalChannel.LOGS, containing=some_text)
        ) \
        .when(
            lambda: str(a_reading)
        ) \
        .then(
            _it_is_said_as(f'{RetrievalChannel.LOGS} containing "{some_text}"')
        )


@pytest.mark.unit
def test_a_narrowed_and_a_whole_reading_of_one_window_are_two_readings() -> None:
    # Were they one, a window read narrowed would be refused when asked for
    # whole, and the lines the narrowing left out could never be read.
    dont_care_window_start = parse_iso("2026-08-20T10:30:00Z")
    dont_care_window_end = parse_iso("2026-08-20T11:08:00Z")
    dont_care_text = "OutOfStockError"

    Scenario() \
        .given(
            a_whole_reading := Reading(RetrievalChannel.LOGS, dont_care_window_start,
                                       dont_care_window_end)
        ) \
        .when(
            lambda: Reading(RetrievalChannel.LOGS, dont_care_window_start, dont_care_window_end,
                            dont_care_text)
        ) \
        .then(
            _it_is_not(a_whole_reading)
        )


def _it_is_said_as(expected: str) -> Assertion[str]:
    def assertion(said: str) -> bool:
        if said != expected:
            raise AssertionError(f"Expected the reading said as [{expected}], got [{said}].")

        return True

    return assertion


def _it_is_not(other: Reading) -> Assertion[Reading]:
    def assertion(reading: Reading) -> bool:
        if reading == other:
            raise AssertionError(
                f"Expected [{reading}] to be another reading than [{other}], and the two "
                f"were equal."
            )

        return True

    return assertion
