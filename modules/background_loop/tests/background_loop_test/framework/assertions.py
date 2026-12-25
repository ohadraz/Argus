"""What a loop, and a wait at start, put on the log."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import pytest
from argus_testkit import Assertion


@dataclass(frozen=True)
class Line:
    """One line on the log: what it says and the failure it carries; the loop it
    is about, or what a process starting waits for; and, where the failure was a
    try, how many in a row have failed and how many may."""

    level: int
    message: str
    failure: type[BaseException] | None
    loop: str | None = None
    waiting_for: str | None = None
    consecutive_failures: int | None = None
    max_failures: int | None = None


def it_said(caplog: pytest.LogCaptureFixture, logger: str,
            expected: Sequence[Line]) -> Assertion[Any]:
    """That `logger` said `expected`, in order, and nothing else."""
    def assertion(_: object) -> bool:
        said = [
            Line(level=record.levelno,
                 message=record.getMessage(),
                 failure=record.exc_info[0] if record.exc_info else None,
                 loop=getattr(record, "loop", None),
                 waiting_for=getattr(record, "waiting_for", None),
                 consecutive_failures=getattr(record, "consecutive_failures", None),
                 max_failures=getattr(record, "max_failures", None))
            for record in caplog.records if record.name == logger
        ]

        if said != list(expected):
            raise AssertionError(f"Expected [{logger}] to say {list(expected)}, "
                                 f"and it said {said}.")

        return True

    return assertion
