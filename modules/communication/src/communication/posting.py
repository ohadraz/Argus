"""Where the relay says what it says, worked out from the places a deployment names.

Each place is the chat platform's own name for it, handed over as text: which setting
names it is that platform's, and what is said where is this package's.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.models import refuse_a_channel_no_place_can_hold


@dataclass(frozen=True)
class WhereArgusPosts:
    """Where the relay says what it says, each place by the platform's own name for
    it.

    `war_room` is empty where nobody configured one. `archive` is where write-ups
    go, and `filed_in` is what the war room is told a write-up was filed in: the
    archive's name, and empty where the archive is the war room. `briefed` is who
    is sent each synopsis, as configured.
    """

    war_room: str
    archive: str
    filed_in: str
    briefed: str


def where_argus_posts(*, war_room: str, archive: str, briefed: str) -> WhereArgusPosts:
    """Where to post, from the three places a deployment names, any of them empty.

    Write-ups go to the war room unless a team said otherwise. Falling back rather
    than going silent: a postmortem nobody was told about is the one thing worse
    than one in the wrong channel, and leaving the setting empty is not a decision
    to say nothing.

    Raises `ValueError` for a place no thread or message in it could be found again
    by (`refuse_a_channel_no_place_can_hold`), so the process that posts says so as it
    starts and not once an incident is told.
    """
    for place in (war_room, archive, briefed):
        refuse_a_channel_no_place_can_hold(place)

    filed_at = archive or war_room

    return WhereArgusPosts(
        war_room=war_room,
        archive=filed_at,
        # Named only where it is somewhere else. Where the two are the same channel
        # the write-up is simply the next message, and a line saying where to find
        # it would point at itself.
        filed_in=filed_at if filed_at != war_room else "",
        briefed=briefed
    )
