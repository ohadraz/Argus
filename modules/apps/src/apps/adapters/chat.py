"""The chat platform: what the webhook process hears, whom the Intent Reader asks
about people, and what the relay posts to.

A function per process, each typed as the side of the port it uses, so no root can
lean on what this vendor alone offers. The secret that deliveries are signed with is
handed over by the webhook process's alone, since no other is ever delivered anything.
"""

from __future__ import annotations

from typing import Final

from chat_platform import ChatPlatformReads, ChatPlatformWrites
from chat_platform.slack import SlackDeliverySettings as ChatDeliverySettings
from chat_platform.slack import SlackSettings as ChatSettings
from chat_platform.slack import slack_from

__all__ = [
    "HEARD_AT",
    "ChatDeliverySettings",
    "ChatSettings",
    "the_chat_platform_heard",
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
    """The chat platform, for a process that asks it who somebody is and never hears
    from it. `None` where the deployment has none.

    Such a process holds no secret, and an empty one refuses every delivery - none
    of which ever reaches it to be refused.
    """
    return slack_from(settings, signing_secret="")


def the_chat_platform_heard(settings: ChatDeliverySettings) -> ChatPlatformReads | None:
    """The chat platform, for the process its deliveries reach, believing those
    signed with the secret `settings` hold. `None` where the deployment has none."""
    return slack_from(settings, signing_secret=settings.slack_signing_secret)


def the_chat_platform_posted_to(settings: ChatSettings) -> ChatPlatformWrites | None:
    """The chat platform, for the process that says things in it and never hears from
    it, so it holds no secret either. `None` where the deployment has none."""
    return slack_from(settings, signing_secret="")
