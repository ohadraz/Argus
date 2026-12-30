"""The values several `incident_events` suites build their events from.

A log read's window and the entry it returned, shared by `test_event.py`,
`test_investigation.py` and `test_stream.py`, which each build a log read and
care about none of it beyond its being the same read throughout.
"""

from __future__ import annotations

from datetime import UTC, datetime

from evidence_contract import DatedEntry

SOME_WINDOW_START = "2026-08-30T10:02:00Z"
SOME_WINDOW_END = "2026-08-30T10:12:00Z"
SOME_LOG_ENTRY = DatedEntry(at=datetime(2026, 8, 30, 10, 3, tzinfo=UTC), text="some log entry")
