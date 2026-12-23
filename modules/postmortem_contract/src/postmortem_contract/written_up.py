"""One incident once its postmortem is stored, as its synopsis reads it.

The record builds it and the synopsis reads it, so its shape is here, where both
install it, as the snapshot a postmortem is written from is (`snapshot`).
"""

from __future__ import annotations

from dataclasses import dataclass

from core.models import Alert
from incident_events import IncidentEvent

from postmortem_contract.document import Postmortem


@dataclass(frozen=True)
class WrittenUpIncident:
    """What an executive synopsis is written from, read at one moment.

    `postmortem` is the document as stored. The account is in the order it was
    said: a person's resolution is read off it, since one reported after the
    postmortem is never written into the document.
    """
    alert: Alert
    postmortem: Postmortem
    account: list[IncidentEvent]
