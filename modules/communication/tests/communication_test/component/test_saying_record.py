"""The incident record as saying a line asks it, over a real one.

What each of its reads and writes finds is the incident record's, and tested
there. What is this role's own is where a message is: an incident is told in
several channels, and each line is about one of them.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, calling, the_answer_was
from communication.saying_record import saying_record_over
from core import utc_now
from core.models import CHAT_THREAD, Alert, a_chat_thread
from incident_record.repository import incidents
from postgres import connect_from_env

THE_CHAT_PLATFORM = "some-chat-platform"
A_WAR_ROOM = "C-war-room"
AN_ARCHIVE = "C-postmortems"
SOME_MESSAGE = "1788999990.000001"
ANOTHER_MESSAGE = "1788999991.000001"

DONT_CARE_ALERT = Alert(service="io-shop", alert_name="HighErrorRate")


@pytest.mark.component
def test_a_message_in_another_channel_is_not_among_this_channel_s(a_clean_database: None) -> None:
    # Taken for this channel's, the war room's next line would reply to a thread
    # of the archive's, which the platform refuses.
    with connect_from_env() as conn:
        some_incident = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

    record = saying_record_over(connect_from_env)

    Scenario() \
        .given(
            calling(lambda: record.know_it_as(
                some_incident, a_chat_thread(THE_CHAT_PLATFORM, A_WAR_ROOM, SOME_MESSAGE))),
            calling(lambda: record.know_it_as(
                some_incident, a_chat_thread(THE_CHAT_PLATFORM, AN_ARCHIVE, ANOTHER_MESSAGE)))
        ) \
        .when(lambda: (record.messages(some_incident, CHAT_THREAD, A_WAR_ROOM),
                       record.messages(some_incident, CHAT_THREAD, AN_ARCHIVE))) \
        .then(the_answer_was(([SOME_MESSAGE], [ANOTHER_MESSAGE])))
