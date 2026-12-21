"""What the store handed back, and in what order - and what waits to be
delivered."""

from __future__ import annotations

from argus_testkit import Assertion
from incident_memory.filing import Filed, UnreadableRecord
from incident_memory.records import RememberedIncident

# Which incidents wait, each with the version waiting - or `CANNOT_BE_READ`
# where its record could not be.
type Waiting = list[tuple[str, int | None]]
CANNOT_BE_READ = None


def these_incidents_come_back(expected: list[str]) -> Assertion[list[RememberedIncident]]:
    """Exactly these incidents, in this order.

    Order is part of the claim rather than incidental: what the store is for is
    putting the likeliest candidate first, so a recall that found the right set
    and ranked it backwards has failed at the only thing it does.
    """
    def assertion(remembered: list[RememberedIncident]) -> bool:
        came_back = [incident.incident_id for incident in remembered]

        if came_back != expected:
            raise AssertionError(f"Expected {expected}, got {came_back}.")

        return True

    return assertion


def these_are_waiting(expected: Waiting) -> Assertion[list[Filed | UnreadableRecord]]:
    def assertion(found: list[Filed | UnreadableRecord]) -> bool:
        waiting = _waiting(found)

        if waiting != expected:
            raise AssertionError(
                f"Expected {expected} waiting to be delivered, got {waiting}."
            )

        return True

    return assertion


def _waiting(filed: list[Filed | UnreadableRecord]) -> Waiting:
    return [(one.incident_id, CANNOT_BE_READ) if isinstance(one, UnreadableRecord)
            else (one.record.incident_id, one.version)
            for one in filed]
