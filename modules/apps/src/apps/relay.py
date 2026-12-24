"""The relay's root: what keeps the chat up to date (spec §7.5).

`python -m apps.relay`. What is said, where and how loudly is
`communication`'s; this decides what it is said through - the pool, the chat
platform and the places in it Argus posts to - and starts the loop.
"""

from __future__ import annotations

import logging
from typing import Final

from chat_platform import ChatPlatformWrites
from communication import (
    Destination,
    Relay,
    a_briefing,
    a_chat_destination,
    a_destination_per_register,
    watch_forever,
)
from core import TelemetrySettings, the_clock
from incident_record import CHAT_RELAY, events_since, place_for
from narration import ArgusAddressSettings
from postgres import Connections, DatabaseSettings, open_pool
from telemetry import start_telemetry

from apps.adapters.chat import (
    ChatSettings,
    WhereArgusPosts,
    the_chat_platform_posted_to,
    where_argus_posts,
)
from apps.adapters.trace_backend import TraceBackendSettings, to_the_trace_backend

logger = logging.getLogger(__name__)

# What this process is called in its telemetry, and the directory its runs are
# written under.
_SERVICE: Final = "argus-relay"


def main() -> None:
    """The process itself: a pool, a relay over it, then watch until killed.

    Where everything this process needs is built, and the only place that knows
    a pool exists. A `main` rather than bare module-level code, so that
    importing this module starts nothing and opens nothing.

    A relay with nowhere to post is not started at all - no channel, or no
    workspace to post it in. Posting where nobody configured would be refused
    on every pass for as long as the process ran, which is a log full of
    failures saying only that the stack was never configured.

    Telemetry is started before that is decided, so the warning saying so is in
    this run's logs as well as on the console.
    """

    the_clock()
    argus_at = ArgusAddressSettings().argus_base_url
    chat_settings = ChatSettings()
    posts = where_argus_posts(chat_settings)

    with start_telemetry(TelemetrySettings(), _SERVICE,
                         also=to_the_trace_backend(TraceBackendSettings())):
        if not posts.war_room:
            logger.warning("no war-room channel configured")
            return

        # The chat platform, built here and nowhere else in this process: one
        # client for the whole relay, built where the process starts, and
        # everything below it holds only the port.
        chat = the_chat_platform_posted_to(chat_settings)

        if chat is None:
            logger.warning("no chat platform configured")
            return

        with open_pool(DatabaseSettings(), holding=None) as pool:
            connections: Connections = pool.connection

            logger.info("relay started", extra={"channel": posts.war_room})

            relay = Relay(
                backlog=events_since(connections),
                place=place_for(connections, CHAT_RELAY),
                chat=chat,
                saying_through=lambda in_hand: _where_each_line_goes(connections, in_hand, posts,
                                                                     argus_at)
            )

            watch_forever(relay, pause=posts.pause)


def _where_each_line_goes(connections: Connections,
                          chat: ChatPlatformWrites,
                          posts: WhereArgusPosts,
                          argus_at: str) -> Destination:
    """The one destination the relay says every line to, over the `chat` it is
    handed: the war room, the archive and the people briefed."""
    return a_destination_per_register(
        conversation=a_chat_destination(connections, channel=posts.war_room, chat=chat),
        archive=a_chat_destination(connections, channel=posts.archive, chat=chat),
        briefing=a_briefing(connections, sent_to=posts.briefed, chat=chat, argus_at=argus_at),
        argus_at=argus_at,
        filed_in=posts.filed_in
    )


if __name__ == "__main__":
    main()
