"""The incident a synopsis is written of, as the synopsis asks for it.

Stated as what a synopsis needs - the stored postmortem, with the alert and the
account its page is worded from - and answered by whoever keeps the record,
wired in by the process that writes the synopsis. Nothing here knows that a
record is rows.
"""

from __future__ import annotations

from typing import Protocol

from postmortem_contract import WrittenUpIncident


class WrittenUpIncidents(Protocol):
    """The incidents on record, as a synopsis reads one."""

    def written_up(self, incident_id: str, /) -> WrittenUpIncident | None:
        """The incident with its stored postmortem and its account, all read at
        one moment - or `None` where there is no such incident, or no postmortem
        of it.

        One question rather than three, so that no part of the answer is a later
        incident than another."""
        ...
