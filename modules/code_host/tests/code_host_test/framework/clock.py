"""A steady clock that a test moves, for what waits a while before it asks again."""

from __future__ import annotations


class ASteadyClock:
    """Seconds counted from a start that means nothing, as `time.monotonic` counts
    them, and moved by hand."""

    def __init__(self) -> None:
        self._now = 4711.5

    def __call__(self) -> float:
        return self._now

    def pass_by(self, seconds: float) -> None:
        self._now += seconds
