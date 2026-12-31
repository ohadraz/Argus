"""The chat platform the incident is talked about in, in both directions.

Three ports named for the role, with adapters named for their vendor: what a person
wrote in an incident's thread and which button they pressed, delivered to the webhook
process alone; what the platform calls itself and them, asked by that process and the
intent reader; and what Argus says, posted by the Communicator. Only the adapters
know an envelope, a header, a field or a method name, and they are chosen and
built in one place for the processes of those three, `apps.adapters.chat`.
"""

from chat_platform.port import (
    ChatDeliveryUnreadable,
    ChatDeliveryUnverified,
    ChatPlatformDeliveries,
    ChatPlatformReads,
    ChatPlatformUnavailable,
    ChatPlatformWrites,
    Delivery,
    Handshake,
    Irrelevant,
    Line,
    Link,
    Offer,
    Posted,
    Pressed,
    Written,
)

__all__ = [
    "ChatDeliveryUnreadable",
    "ChatDeliveryUnverified",
    "ChatPlatformDeliveries",
    "ChatPlatformReads",
    "ChatPlatformUnavailable",
    "ChatPlatformWrites",
    "Delivery",
    "Handshake",
    "Irrelevant",
    "Line",
    "Link",
    "Offer",
    "Posted",
    "Pressed",
    "Written"
]
