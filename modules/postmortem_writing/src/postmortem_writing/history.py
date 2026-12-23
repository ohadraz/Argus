"""The incident's own history, as its write-up asks for it.

The writer's other port, beside `sources`: those are what it has to be told
from outside Argus, and this is what Argus itself recorded. Stated as what a
write-up needs - the incident whole, and what it spent once the writing is done
- and answered by whoever keeps the record, wired in by the process that writes
the document. Nothing here knows that a record is rows.
"""

from __future__ import annotations

from typing import Protocol

from postmortem_contract import IncidentSnapshot


class IncidentHistory(Protocol):
    """An incident's record, as its write-up reads it."""

    def whole(self, incident_id: str, /) -> IncidentSnapshot | None:
        """The incident with every part of it read once, at one moment - or
        `None` where there is no such incident."""
        ...

    def tokens_spent(self, incident_id: str, /) -> int:
        """How many tokens the incident has spent on the model by now. Asked
        after the writing, so it answers as of the asking: read at the moment
        `whole` was, it would leave out every call the write-up made."""
        ...
