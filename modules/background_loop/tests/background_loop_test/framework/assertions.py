"""What a loop, and a wait at start, put on the log."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import pytest
from argus_testkit import Assertion


@dataclass(frozen=True)
class Line:
    """One line on the log: what it says and of what, the failure it carries, and
    which try that was, where it was one."""

    level: int
    message: str
    called: str
    failure: type[BaseException] | None
    tried: int | None = None
    of: int | None = None


def it_said(caplog: pytest.LogCaptureFixture, logger: str,
            expected: Sequence[Line]) -> Assertion[Any]:
    """That `logger` said `expected`, in order, and nothing else."""
    def assertion(_: object) -> bool:
        said = [
            Line(level=record.levelno,
                 message=record.getMessage(),
                 called=getattr(record, "called", "<nothing>"),
                 failure=record.exc_info[0] if record.exc_info else None,
                 tried=getattr(record, "tried", None),
                 of=getattr(record, "of", None))
            for record in caplog.records if record.name == logger
        ]

        if said != list(expected):
            raise AssertionError(f"Expected [{logger}] to say {list(expected)}, "
                                 f"and it said {said}.")

        return True

    return assertion
