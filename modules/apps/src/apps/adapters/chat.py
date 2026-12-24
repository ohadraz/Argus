"""The chat platform: what the web process hears, whom the Intent Reader asks
about people, and what the relay posts to.

A function per side, each typed as that side of the port, so a process holds the
side it uses and no root can lean on what this vendor alone offers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from chat_platform import ChatPlatformReads, ChatPlatformWrites
from chat_platform.slack import SlackSettings as ChatSettings
from chat_platform.slack import slack_from

__all__ = [
    "HEARD_AT",
    "ChatSettings",
    "WhereArgusPosts",
    "the_chat_platform_posted_to",
    "the_chat_platform_read",
    "where_argus_posts"
]

# The name the platform is heard under: `/webhooks/<name>/events` and
# `/webhooks/<name>/interactions`. It is in the addresses somebody configured with
# the vendor, so renaming it leaves every delivery unheard until that side is
# edited too - which is why it is said here and not read off the platform's own
# `name`, which is what people are shown.
HEARD_AT: Final = "slack"


def the_chat_platform_read(settings: ChatSettings) -> ChatPlatformReads | None:
    """The chat platform, for a process that hears it or asks it who somebody is.
    `None` where the deployment has none."""
    return slack_from(settings)


def the_chat_platform_posted_to(settings: ChatSettings) -> ChatPlatformWrites | None:
    """The chat platform, for the process that says things in it. `None` where the
    deployment has none."""
    return slack_from(settings)


@dataclass(frozen=True)
class WhereArgusPosts:
    """Where the relay says what it says, each place by the platform's own name for
    it, and how long the relay waits between two passes, in seconds.

    `war_room` is empty where nobody configured one. `archive` is where write-ups
    go, and `filed_in` is what the war room is told a write-up was filed in: the
    archive's name, and empty where the archive is the war room. `briefed` is who
    is sent each synopsis, as configured.
    """

    war_room: str
    archive: str
    filed_in: str
    briefed: str
    pause: float


def where_argus_posts(settings: ChatSettings) -> WhereArgusPosts:
    """Where `settings` say to post.

    Write-ups go to the war room unless a team said otherwise. Falling back rather
    than going silent: a postmortem nobody was told about is the one thing worse
    than one in the wrong channel, and leaving the setting empty is not a decision
    to say nothing.
    """
    war_room = settings.slack_war_room_channel
    archive = settings.slack_postmortem_channel or war_room

    return WhereArgusPosts(
        war_room=war_room,
        archive=archive,
        # Named only where it is somewhere else. Where the two are the same channel
        # the write-up is simply the next message, and a line saying where to find
        # it would point at itself.
        filed_in=archive if archive != war_room else "",
        briefed=settings.executive_synopsis_slack_to,
        pause=settings.slack_relay_poll_seconds
    )
