"""Reading back what a recorder was handed.

What a wrapped client puts in an entry, read by the suites of the clients that
record one. The kernel's suite keeps its own copy of these for the seam itself
(`core_test/test_replay.py`): a suite's framework is its own package's, and
neither module installs the other's tests.

Split from `argus_testkit` along the line of what knows about Argus. Collecting
whatever a one-argument collaborator was handed is generic and lives there as
`Kept`; these assertions know what a `ReplayEntry` is, and testkit must not.
Not taste: `argus_testkit` is a dev dependency of every module, so depending
back on one would close a cycle that a fresh `uv sync --all-packages` is
entitled to refuse.
"""

from __future__ import annotations

from typing import Any

from argus_testkit import Assertion, Kept
from core.replay import ReplayEntry

KeptEntries = Kept[ReplayEntry]


def a_recorder_that_keeps_what_it_is_given() -> KeptEntries:
    return KeptEntries()


def the_entry_was_recorded_for(recorded: KeptEntries, incident_id: str) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        entry = recorded.only()

        if entry.incident_id != incident_id:
            raise AssertionError(
                f"Expected the entry recorded for incident [{incident_id}], "
                f"got [{entry.incident_id}]."
            )

        return True

    return assertion