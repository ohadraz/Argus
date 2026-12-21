"""A clock for a wait, which moves only when somebody sleeps on it."""

from __future__ import annotations

from datetime import datetime, timedelta


class AClock:
    """A clock that moves only when somebody sleeps on it."""

    def __init__(self, starting_at: datetime) -> None:
        self.reading = starting_at
        self.sleeps = 0

    def now(self) -> datetime:
        return self.reading

    def sleep(self, seconds: float) -> None:
        self.sleeps += 1
        self.reading += timedelta(seconds=seconds)
