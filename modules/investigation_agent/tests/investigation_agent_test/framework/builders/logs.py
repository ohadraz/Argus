"""The log channel, standing in for the read tier: whatever window it is asked for is
the window it served, unless a test is about one it did not serve whole.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import timedelta
from unittest.mock import Mock, create_autospec

from core import parse_iso
from evidence_contract import DatedEntry, LogsRead
from investigation_agent.retrieval import LogFetcher


def a_log_reader_returning(entries: Sequence[DatedEntry] = (),
                           remarks: Sequence[str] = (),
                           *,
                           serving_at_most: timedelta | None = None) -> Mock:
    """A log channel answering every window with `entries`, and with what the read
    tier says of the read where a test has it say anything. Every window whole, or
    the last `serving_at_most` of it where a test gives the channel a ceiling."""
    reader: Mock = create_autospec(
        LogFetcher, instance=True,
        side_effect=a_read_of(entries, remarks, serving_at_most=serving_at_most)
    )

    return reader


def a_read_of(entries: Sequence[DatedEntry],
              remarks: Sequence[str] = (),
              *,
              serving_at_most: timedelta | None = None) -> Callable[..., LogsRead]:
    """What such a channel answers with, for a double that is already built."""
    def answer(*, window_start: str, window_end: str, **dont_care: object) -> LogsRead:
        since, until = parse_iso(window_start), parse_iso(window_end)
        if serving_at_most is not None:
            since = max(since, until - serving_at_most)

        return LogsRead(since=since, until=until,
                        entries=list(entries), remarks=list(remarks))

    return answer
