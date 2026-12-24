"""What one pass of the relay had to report, what a destination was told, and
what the incident's timeline says never arrived.

It compares an integer, and is not `the_answer_was`: what a reader of
`.then(it_said(3))` needs is which integer it was. A relay that said the right
number of lines and left the cursor in the wrong place is a different failure
from the reverse, and a bare equality names neither.
"""

from __future__ import annotations

import psycopg
from argus_testkit import Assertion
from incident_events import CommunicationFailed
from incident_record.repository import events

from communication_test.framework.builders import ADestination


def it_said(expected: int) -> Assertion[int]:
    """How many lines one pass reported having sent."""
    def assertion(said: int) -> bool:
        if said != expected:
            raise AssertionError(
                f"Expected {expected} lines to be said, it reported {said}."
            )

        return True

    return assertion


def the_lines_said_were(destination: ADestination, expected: list[str]) -> Assertion[object]:
    """Every line the destination was told, by kind, in the order it was told."""
    def assertion(_: object) -> bool:
        kinds = [line.kind for _, line, _ in destination.told]
        if kinds != expected:
            raise AssertionError(f"Expected the lines {expected}, got {kinds}.")

        return True

    return assertion


def the_gaps_written_down_are(conn: psycopg.Connection,
                              incident_id: str,
                              expected: list[tuple[str, str]]) -> Assertion[object]:
    """Every message the incident's timeline says never arrived, as the channel
    it was for and why - all of them, since one written down twice is a gap
    nobody had."""
    def assertion(_: object) -> bool:
        gaps = [(event.channel, event.refusal)
                for event in events.get_by_incident(conn, incident_id)
                if isinstance(event, CommunicationFailed)]

        if gaps != expected:
            raise AssertionError(f"Expected the gaps {expected} written down, got {gaps}")

        return True

    return assertion
