"""The chat platform the incident is talked about in, in both directions.

A port named for the role and split by direction, with one adapter named for
its vendor: what a person wrote in an incident's thread, which button they
pressed and what the platform calls them, read by the web application and the
intent reader; and what Argus says, posted by the Communicator. Only the adapter
knows an envelope, a header, a field or a method name, and it is chosen and
built in one place for the processes of those three, `apps.adapters.chat`.
"""

from chat_platform.port import (
    ChatDeliveryUnreadable,
    ChatDeliveryUnverified,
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
