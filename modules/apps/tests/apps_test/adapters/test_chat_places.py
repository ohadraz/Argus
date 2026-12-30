"""Which setting names each place the relay posts to.

What is worked out of the three is `communication`'s, and tested there.
"""

from __future__ import annotations

import pytest
from apps.adapters.chat import ChatSettings
from apps.adapters.chat_places import the_places_posted_to
from argus_testkit import Scenario, as_handed, the_answer_was
from communication import where_argus_posts


@pytest.mark.unit
def test_each_place_posted_to_is_the_one_its_own_setting_names() -> None:
    # Three settings of one type: crossed, the write-ups or the briefing would go to a
    # channel nobody meant, and nothing would fail.
    some_war_room = "C0SOMEWARROOM"
    some_archive = "C0SOMEARCHIVE"
    whoever_is_briefed = "someone@example.com"

    Scenario() \
        .given(settings := as_handed(ChatSettings)(
            slack_war_room_channel=some_war_room,
            slack_postmortem_channel=some_archive,
            executive_synopsis_slack_to=whoever_is_briefed
        )) \
        .when(lambda: the_places_posted_to(settings)) \
        .then(the_answer_was(where_argus_posts(war_room=some_war_room, archive=some_archive,
                                               briefed=whoever_is_briefed)))
