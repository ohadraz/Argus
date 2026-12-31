"""The relay's root: what keeps the chat up to date (spec §7.5).

`python -m apps.relay`. What is said, where and how loudly is
`communication`'s; this decides what it is said through - the pool, the record
over it, the chat platform and the places in it Argus posts to - and starts the
loop.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Final, NoReturn

from background_loop import pass_forever
from chat_platform import ChatPlatformWrites
from communication import (
    Destination,
    Relay,
    RelaySettings,
    SayingRecord,
    WhereArgusPosts,
    a_briefing,
    a_chat_destination,
    a_destination_per_register,
    saying_record_over,
)
from core import Sleep, TelemetrySettings, the_clock
from incident_record import (
    CHAT_RELAY,
    events_into_connection,
    events_since,
    place_for,
    tell_of_the_unstarted,
)
from narration import ArgusAddressSettings
from postgres import (
    Alone,
    Connections,
    DatabaseSettings,
    StoreUnavailable,
    alone,
    open_pool,
)
from telemetry import start_telemetry

from apps.adapters.chat import ChatSettings, the_chat_platform_posted_to
from apps.adapters.chat_places import the_places_posted_to
from apps.adapters.trace_backend import TraceBackendSettings, to_the_trace_backend
from apps.starting.database import once_the_database_answers

logger = logging.getLogger(__name__)

# What this process is called in its telemetry, and the directory its runs are
# written under.
_SERVICE: Final = "argus-relay"


def main() -> None:
    """The process itself: a pool, a relay over it, then say what is new until
    killed.

    Where everything this process needs is built, and the only place that knows
    a pool exists. A `main` rather than bare module-level code, so that
    importing this module starts nothing and opens nothing.

    A relay with nowhere to post is not started at all - no channel, or no
    workspace to post it in. Posting where nobody configured would be refused
    on every pass for as long as the process ran, which is a log full of
    failures saying only that the stack was never configured.

    Telemetry is started before that is decided, so the warning saying so is in
    this run's logs as well as on the console.

    A database out of reach is waited for, as it is once the relay is running.
    """

    the_clock()
    argus_at = ArgusAddressSettings().argus_base_url
    chat_settings = ChatSettings()
    posts = the_places_posted_to(chat_settings)
    settings = RelaySettings()
    pause = settings.relay_poll_seconds
    patience = timedelta(seconds=settings.relay_says_nobody_started_after_seconds)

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

        database = DatabaseSettings()

        with once_the_database_answers(lambda: open_pool(database, holding=None),
                                       pause=pause) as pool:
            connections: Connections = pool.connection
            record = saying_record_over(connections)

            logger.info("relay started", extra={"channel": posts.war_room})

            relay = Relay(
                backlog=events_since(connections),
                place=place_for(connections, CHAT_RELAY),
                chat=chat,
                saying_through=lambda in_hand: _where_each_line_goes(record, in_hand, posts,
                                                                     argus_at)
            )

            keep_relaying(
                lambda: the_relays_pass(
                    connections, relay.say_what_is_new,
                    tell_of_the_unstarted=lambda: tell_of_the_unstarted(
                        connections, longer_than=patience, publisher_for=events_into_connection
                    )
                ),
                pause=pause
            )


def the_relays_pass(connections: Connections,
                    say_what_is_new: Callable[[], bool],
                    *,
                    tell_of_the_unstarted: Callable[[], None]) -> bool:
    """One pass, made by one relay at a time, or none where another relay is making its
    own: the log is told of each incident nobody has started on, and what is new in it is
    said. Says whether to look again at once.

    Two at once read the log from one place, and would tell and post each line twice.
    """
    with connections() as held, alone(held, Alone.RELAYING) as ours:
        if not ours:
            return False

        tell_of_the_unstarted()

        return say_what_is_new()


def keep_relaying(pass_once: Callable[[], bool],
                  *,
                  pause: float,
                  sleep: Sleep = time.sleep) -> NoReturn:
    """Says what is new for as long as the process lives. The database out of
    reach is waited out, and nothing else is: the chat platform's failures are
    answers, which `Relay` keeps a line's place over."""
    pass_forever(pass_once, called="relaying", pause=pause, transient=(StoreUnavailable,),
                 sleep=sleep)


def _where_each_line_goes(record: SayingRecord,
                          chat: ChatPlatformWrites,
                          posts: WhereArgusPosts,
                          argus_at: str) -> Destination:
    """The one destination the relay says every line to, over the `chat` it is
    handed: the war room, the archive and the people briefed."""
    return a_destination_per_register(
        conversation=a_chat_destination(record, channel=posts.war_room, chat=chat),
        archive=a_chat_destination(record, channel=posts.archive, chat=chat),
        briefing=a_briefing(record, sent_to=posts.briefed, chat=chat, argus_at=argus_at),
        argus_at=argus_at,
        filed_in=posts.filed_in
    )


if __name__ == "__main__":
    main()
