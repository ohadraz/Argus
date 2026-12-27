"""One thing a service logged, as whatever holds its log hands it over."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class LogEntry:
    """When a service logged something, and every line it took to say it.

    `at` is `None` where nothing says when it was written. `text` is as the
    service wrote it, its own stamp included, so what is shown of it is the
    service's words and nobody's rendering of them.
    """

    at: datetime | None
    text: str
