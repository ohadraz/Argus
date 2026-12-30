"""What several `incident_events` suites ask of an event they built or read back.

An event is built in the file named for its context and read back in
`test_stream.py`, so the same question - whom it belongs to, what it carries,
how a fix turned out, whether it was refused - is asked on both sides of the
log, and is said once here.
"""

from __future__ import annotations

from argus_testkit import Assertion
from evidence_contract import DatedEntry
from fix_contract import FixOutcome
from incident_events import IncidentEvent, LogsRetrieved
from pydantic import ValidationError


def it_belongs_to(incident_id: str) -> Assertion[IncidentEvent]:
    def assertion(event: IncidentEvent) -> bool:
        if event.incident_id != incident_id:
            raise AssertionError(
                f"Expected it about [{incident_id}], it is about [{event.incident_id}]."
            )

        return True

    return assertion


def it_carries(entries: list[DatedEntry]) -> Assertion[LogsRetrieved]:
    def assertion(retrieved: LogsRetrieved) -> bool:
        if retrieved.entries != entries:
            raise AssertionError(
                f"Expected it to carry {entries}, it carries {retrieved.entries}."
            )

        return True

    return assertion


def it_reports(outcome: FixOutcome) -> Assertion[IncidentEvent]:
    """Which of the three things happened, as the value rather than the word."""
    def assertion(event: IncidentEvent) -> bool:
        reported = getattr(event, "outcome", None)
        if reported != outcome:
            raise AssertionError(
                f"Expected the attempt to report [{outcome}], got [{reported}]."
            )

        return True

    return assertion


def it_was_refused() -> Assertion[Exception | None]:
    """A value the event cannot carry does not become an event.

    Said of the event rather than of any one field, because five cases ask it: a
    verdict nothing defines, a refusal nothing defines, a recall naming no
    incident, an action kind nothing declares, and an answer with no comparison
    behind it naming no service. A message naming one of those and a reader
    chasing the failure would start at the wrong field.

    Refused where it is built rather than where it is read: an event that reached
    the log carrying something nothing recognises is one every reader afterwards
    has to decide what to do about.
    """
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ValidationError):
            raise AssertionError(
                f"Expected the event refused where it was built, got [{raised}]."
            )

        return True

    return assertion
