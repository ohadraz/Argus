from __future__ import annotations

from enum import StrEnum


class MinutesSinceTheOnset(StrEnum):
    """What is known of the service's minutes since the incident began."""

    # At least one was read.
    READ = "read"
    # Asked and answered, and none was published, so its return would be evidence.
    NONE_PUBLISHED = "none-published"
    # Asked and not answered, which says nothing of the service.
    NOT_READ = "not-read"
