"""What people say to Argus about an incident.

The web application takes a person's words, the record keeps them, the intent
reader classifies them, the walk waits on them, the agents are handed the leads
among them, and every reader of the incident tells them back - and a shape kept
inside one of those is one the others install it to read. So it lives here,
knowing only the kernel: a message written in an incident's thread and what it
meant, the ending it was offered, a lead's standing and how it was weighed, how
much of a long message an agent is handed, and the report a person ended the
incident with. A caller names this package and nothing under it.
"""

from conversation_contract.cutting import (
    KEPT_OF_EACH_END,
    LONGEST_KEPT_WHOLE,
    CutMessage,
    cut_to_fit,
)
from conversation_contract.meaning import (
    Meaning,
)
from conversation_contract.report import (
    Report,
    ReportChannel,
)
from conversation_contract.thread_message import (
    FailedSoFar,
    Leads,
    Offer,
    OfferedEnding,
    Standing,
    ThreadMessage,
    Weighing,
    labelled,
    not_yet_shown,
)

__all__ = [
    "KEPT_OF_EACH_END",
    "LONGEST_KEPT_WHOLE",
    "CutMessage",
    "FailedSoFar",
    "Leads",
    "Meaning",
    "Offer",
    "OfferedEnding",
    "Report",
    "ReportChannel",
    "Standing",
    "ThreadMessage",
    "Weighing",
    "cut_to_fit",
    "labelled",
    "not_yet_shown"
]
