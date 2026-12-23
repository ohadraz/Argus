"""What people told the incident in its thread, as the investigation is handed it.

One lead, built the same way in the loop's tests and the opening message's, so
that a lead named in one file is the lead the other shows.
"""

from __future__ import annotations

from datetime import UTC, datetime

from conversation_contract import Meaning, ThreadMessage, Weighing
from core import new_id
from core.models import a_chat_message

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
_THE_CHAT_PLATFORM = "Slack"


def a_lead(words: str = "some lead",
           weighing: Weighing | None = None,
           ts: str = "1760000100.000200") -> ThreadMessage:
    """Something a person told the incident, understood as information - in
    `words`, where a test reads them, and the message named by `ts`, where a
    test needs two of them."""
    return ThreadMessage(incident_id=new_id(),
                         message=a_chat_message(_THE_CHAT_PLATFORM, "C-some-channel", ts),
                         person_id="U-some-person",
                         text=words,
                         written_at=datetime(2026, 8, 20, 11, 5, tzinfo=UTC),
                         meaning=Meaning.INFORMATION,
                         weighing=weighing)
