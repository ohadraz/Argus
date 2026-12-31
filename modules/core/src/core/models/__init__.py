"""The incident's own vocabulary: the values every context names.

What an incident was opened for (`Alert`), where it stands (`IncidentStatus`),
when it was going on (`Lifespan`), and what each tool it touches knows it as
(`Reference`). Every package that says anything of an incident names one of
these and no one context owns them, which is what puts them in the kernel. A
type two contexts share and one of them owns is that one's contract, in a
package of its own - the evidence's, the investigation's, the conversation's,
the fix's, the mitigation's, the postmortem's - never here.

Nothing here reaches a database, a model or a network. These are values - what
Argus says about an incident, said once, so that every module saying it is
saying the same thing.
"""

from core.models.alert import AlarmClaim, Alert, Urgency, of_no_said_urgency
from core.models.incident_status import IncidentStatus
from core.models.lifespan import Lifespan
from core.models.reference import (
    ALERT_FIRING,
    CHAT_BRIEFING,
    CHAT_MESSAGE,
    CHAT_RESOLUTION_OFFER,
    CHAT_THREAD,
    CHAT_WITHDRAWAL_OFFER,
    NOTIFICATION_KEY,
    ON_CALL_INCIDENT,
    RecordedReference,
    Reference,
    a_chat_briefing,
    a_chat_message,
    a_chat_resolution_offer,
    a_chat_thread,
    a_chat_withdrawal_offer,
    refuse_a_channel_no_place_can_hold,
    the_place_of,
)

__all__ = [
    "ALERT_FIRING",
    "CHAT_BRIEFING",
    "CHAT_MESSAGE",
    "CHAT_RESOLUTION_OFFER",
    "CHAT_THREAD",
    "CHAT_WITHDRAWAL_OFFER",
    "NOTIFICATION_KEY",
    "ON_CALL_INCIDENT",
    "AlarmClaim",
    "Alert",
    "IncidentStatus",
    "Lifespan",
    "RecordedReference",
    "Reference",
    "Urgency",
    "a_chat_briefing",
    "a_chat_message",
    "a_chat_resolution_offer",
    "a_chat_thread",
    "a_chat_withdrawal_offer",
    "of_no_said_urgency",
    "refuse_a_channel_no_place_can_hold",
    "the_place_of"
]
