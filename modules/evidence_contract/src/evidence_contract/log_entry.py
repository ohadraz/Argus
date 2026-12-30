"""One thing a service logged, as whatever holds its log hands it over."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class LogEntry:
    """When a service logged something, and every line it took to say it.

    `at` is `None` where nothing says when. `text` is the service's words, without
    the time where the time was read out of them: an adapter that finds it in a
    line hands it over once, in `at`.
    """

    at: datetime | None
    text: str
