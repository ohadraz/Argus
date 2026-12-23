"""One incident as a write-up reads it, every part of it read once.

The record builds it and the writer reads it, so its shape is here, where both
install it, rather than inside either. A writer that composes one answer of the
whole incident reads its row, its account, its candidates, its actions, its leads
and its thread together: read part by part as each is wanted, two reads of the
account could disagree.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from conversation_contract import ThreadMessage
from core.models import Alert, IncidentStatus, RecordedReference
from incident_events import IncidentEvent
from investigation_contract import Hypothesis
from mitigation_contract import TakenAction


@dataclass(frozen=True)
class IncidentSnapshot:
    """Everything one incident left behind, each part read once.

    `created_at` is when Argus heard of the incident, and `ended_at` is `None`
    while it is still being worked. `chat_thread` is the first thread a chat
    platform accepted a post of Argus's about the incident in, and when - `None`
    where none was.

    The account is in the order it was said, and the candidates in the order
    they were formed.
    """
    alert: Alert
    status: IncidentStatus
    created_at: datetime
    ended_at: datetime | None
    account: list[IncidentEvent]
    candidates: list[Hypothesis]
    actions: list[TakenAction]
    leads: list[ThreadMessage]
    chat_thread: RecordedReference | None
