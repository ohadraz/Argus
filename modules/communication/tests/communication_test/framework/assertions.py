"""What one look of the relay answered, what a destination was told, and what
the incident's timeline says never arrived.

A look answers whether it said anything, which is all its process needs to know
to look again at once. Which lines were said is the destination's to tell.
"""

from __future__ import annotations

import psycopg
from argus_testkit import Assertion
from incident_events import CommunicationFailed
from incident_record.repository import events

from communication_test.framework.builders import ADestination


def it_said_something() -> Assertion[object]:
    """That the look answered that it said something, so the next is made at once."""
    return _it_answered(said=True)


def it_said_nothing() -> Assertion[object]:
    """That the look answered that it said nothing, so the next one waits."""
    return _it_answered(said=False)


def _it_answered(*, said: bool) -> Assertion[object]:
    def assertion(answered: object) -> bool:
        if answered is not said:
            raise AssertionError(
                f"Expected the look to answer [{said}] to whether it said anything, "
                f"it answered [{answered}]."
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
