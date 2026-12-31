"""What another tool calls an incident.

Here rather than beside the parser that first records one, for the reason
`Report` is here: the intake adapter builds one, the incident record keeps it,
and the on-call platform's adapter matches against it. A shape kept inside one
of those parties is one the others read by comparing spellings.
"""

from __future__ import annotations

from datetime import datetime
from typing import Final

from pydantic import BaseModel

# The kind of name a monitor stamps on every notification it also sends a
# paging tool, which is what the paging tool hands back about its incident.
#
# A kind the two sides of a match have to spell alike - the monitor's adapter
# writes it and the paging tool's adapter looks it up - and neither knows the
# other, so it is said once, here. Any monitor's, whatever its source: the
# paging tool cannot tell which monitor stamped the key it holds.
NOTIFICATION_KEY: Final = "notification-key"

# The kind of name an on-call platform's own incident is: the id the platform
# gave it, recorded once a person's resolution there was matched to an Argus
# incident, so that the next question about it goes straight to it. The source
# is the platform's name, as its adapter gives it, so two platforms' ids never
# meet.
ON_CALL_INCIDENT: Final = "on-call-incident"

# The kind of name one firing of one alert is: the monitor's identity for the
# alert and the moment this firing of it started, which every notification
# about it carries again - a reminder while it is still firing included. What
# a notification is matched to the incident it belongs to by, where the
# group's key cannot tell one firing of the group from the next.
#
# This kind, `NOTIFICATION_KEY` and `ON_CALL_INCIDENT` are the names several
# incidents may hold at once, and the schema says which: the tools handing
# them out cannot tell Argus's incidents apart.
ALERT_FIRING: Final = "alert-firing"

# The kinds of name a chat platform gives a place in the conversation about an
# incident: the thread it is told in, a message a person wrote there, and an
# offer Argus posted there - one kind per ending offered, because an incident
# can stop accepting one ending and still accept the other, and an offer is
# retired by what it offers. The source is the platform's name, as an on-call
# platform's is.
CHAT_THREAD: Final = "chat-thread"
CHAT_MESSAGE: Final = "chat-message"
CHAT_RESOLUTION_OFFER: Final = "chat-resolution-offer"
CHAT_WITHDRAWAL_OFFER: Final = "chat-withdrawal-offer"
# And the executive synopsis Argus sent one of the ids configured to receive it,
# by that id - a member's or a channel's - so that a pass repeated after a
# throttle sends it only to the ids it has not reached.
CHAT_BRIEFING: Final = "chat-briefing"

# Between the channel and the message in a place's value. A character no channel may
# hold, because the schema finds the channel as everything before it, to keep one
# thread per incident per channel: a platform that puts one in its ids is one whose
# adapter names its channels otherwise.
_PLACE_SEPARATOR: Final = "/"


class Reference(BaseModel):
    """One name an external tool knows an incident by.

    Three parts, because a value alone says nothing about whose it is: two tools
    can each hand out a key that happens to be the same string, and one tool can
    name an incident several ways - a key it stamps on what it sends, an id it
    assigns itself. `source` is the tool, `kind` is which of its names this is,
    and `value` is the name as that tool spells it, never normalised, because it
    is matched against what the tool says later.

    The tool's own name in `source` is the point rather than a leak: it is what
    keeps two tools' ids apart. It is minted by that tool's adapter and never
    spelled here, so a new tool is one more adapter and one more `source`, not
    one more word in the kernel - nor one more column.
    """

    source: str
    kind: str
    value: str


class RecordedReference(BaseModel):
    """A name an incident holds, and when it was given it - on the stack's
    clock, which is the only clock the incident's other times are on."""

    reference: Reference
    recorded_at: datetime


def a_chat_thread(platform: str, channel: str, message: str) -> Reference:
    """The thread an incident is told in: the channel, and the message that
    opened it."""
    return _a_place(platform, CHAT_THREAD, channel, message)


def a_chat_message(platform: str, channel: str, message: str) -> Reference:
    """One message a person wrote in a channel."""
    return _a_place(platform, CHAT_MESSAGE, channel, message)


def a_chat_resolution_offer(platform: str, channel: str, message: str) -> Reference:
    """One offer to resolve Argus posted in a channel."""
    return _a_place(platform, CHAT_RESOLUTION_OFFER, channel, message)


def a_chat_withdrawal_offer(platform: str, channel: str, message: str) -> Reference:
    """One offer to withdraw Argus posted in a channel."""
    return _a_place(platform, CHAT_WITHDRAWAL_OFFER, channel, message)


def a_chat_briefing(platform: str, channel: str, message: str) -> Reference:
    """One executive synopsis Argus sent, by the id it was sent to."""
    return _a_place(platform, CHAT_BRIEFING, channel, message)


def the_place_of(value: str) -> tuple[str, str]:
    """The channel and the message a place in a chat names, exactly as they
    were given - from the value of a thread, a message or an offer reference.

    The value rather than the reference, because a place is stored and read
    back as its value, and a caller holding one should not have to build a
    reference around it only to have it taken apart again.

    Split at the first separator: no channel holds one, and a message
    id is returned whole whatever it holds.
    """
    channel, _, message = value.partition(_PLACE_SEPARATOR)

    return channel, message


def refuse_a_channel_no_place_can_hold(channel: str) -> None:
    """Raises `ValueError` for a channel holding what a place puts between a channel
    and a message: read back, it would come apart in the wrong place, so no reply in
    it would ever find its incident and nothing would say why.

    Asked where a channel is configured, and again where a place is built, which is
    where an adapter's author meets it."""
    if _PLACE_SEPARATOR in channel:
        raise ValueError(f"[{channel}] cannot be a channel's id: it holds [{_PLACE_SEPARATOR}], "
                         f"which stands between a channel and a message")


def _a_place(platform: str, kind: str, channel: str, message: str) -> Reference:
    refuse_a_channel_no_place_can_hold(channel)

    return Reference(source=platform,
                     kind=kind,
                     value=f"{channel}{_PLACE_SEPARATOR}{message}")
