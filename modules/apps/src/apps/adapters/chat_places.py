"""Which places in the chat platform the relay posts to, as its settings name them.

Beside `chat` rather than in it: that module is read by processes that post nothing and
do not install what works the places out.
"""

from __future__ import annotations

from communication import WhereArgusPosts, where_argus_posts

from apps.adapters.chat import ChatSettings


def the_places_posted_to(settings: ChatSettings) -> WhereArgusPosts:
    """Where the relay posts, of the places `settings` name (`where_argus_posts`)."""
    return where_argus_posts(
        war_room=settings.slack_war_room_channel,
        archive=settings.slack_postmortem_channel,
        briefed=settings.executive_synopsis_slack_to
    )
