"""The chat platform: what the webhook process hears, whom the Intent Reader asks
about people, and what the relay posts to.

A function per side of the port, each typed as that side, so no root can lean on what
this vendor alone offers. The secret that deliveries are signed with is asked for by
`the_chat_deliveries` alone, which the webhook process calls and no other does.
"""

from __future__ import annotations

from typing import Final

from chat_platform import ChatPlatformDeliveries, ChatPlatformReads, ChatPlatformWrites
from chat_platform.slack import SlackDeliveries, slack_from
from chat_platform.slack import SlackDeliverySettings as ChatDeliverySettings
from chat_platform.slack import SlackSettings as ChatSettings

__all__ = [
    "HEARD_AT",
    "ChatDeliverySettings",
    "ChatSettings",
    "the_chat_deliveries",
    "the_chat_platform_posted_to",
    "the_chat_platform_read"
]

# The name the platform is heard under: `/webhooks/<name>/events` and
# `/webhooks/<name>/interactions`. It is in the addresses somebody configured with
# the vendor, so renaming it leaves every delivery unheard until that side is
# edited too - which is why it is said here and not read off the platform's own
# `name`, which is what people are shown.
HEARD_AT: Final = "slack"


def the_chat_platform_read(settings: ChatSettings) -> ChatPlatformReads | None:
    """The chat platform, for a process that asks it anything. `None` where the
    deployment has none."""
    return slack_from(settings)


def the_chat_deliveries(settings: ChatDeliverySettings) -> ChatPlatformDeliveries:
    """What the chat platform delivers, for the process its deliveries reach,
    believing those signed with the secret `settings` hold."""
    return SlackDeliveries(settings.slack_signing_secret)


def the_chat_platform_posted_to(settings: ChatSettings) -> ChatPlatformWrites | None:
    """The chat platform, for the process that says things in it. `None` where the
    deployment has none."""
    return slack_from(settings)
