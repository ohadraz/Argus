"""How a register becomes a message: the channel, or a reply in the thread.

The policy says how loudly a line is said and this is the only module that
knows what loudly means in Slack - a message in the channel reaches everyone,
a reply reaches whoever is following that thread. Nothing above here has an
opinion about threads, and nothing below here has one about what is worth
interrupting a person with.

The double stands where Slack does, so what runs here is the client the demo
builds and the arguments the SDK encodes. What is asserted is what a person
would see: where the message landed, what it said, and which conversation it
joined.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    as_handed,
    calling,
    one_record_was_logged,
)
from chat_platform import Link
from chat_platform.slack import Slack, SlackSettings
from chat_platform.slack_deliveries import ACTION_ID, CONFIRM_ACTION, VALUE
from chat_platform.slack_posting import (
    ACTIONS_BLOCK,
    BLOCK_TYPE,
    BUTTON_ELEMENT,
    ELEMENTS,
    TEXT_FIELD,
)
from communication.offers import OfferFacts, the_offers_in
from communication.policy import Register
from communication.relaying import Destination, Outcome
from communication.saying import (
    a_briefing,
    a_chat_destination,
    a_destination_per_register,
)
from conversation_contract import Report, ReportChannel
from core import new_id, to_iso, utc_now
from core.models import (
    CHAT_RESOLUTION_OFFER,
    CHAT_THREAD,
    Alert,
    IncidentStatus,
    Reference,
    a_chat_message,
    a_chat_resolution_offer,
    a_chat_withdrawal_offer,
    the_place_of,
)
from core.telemetry import ARGUS_INCIDENT_ID
from evidence_contract import ChangeEvent, ChangeKind, RevisionSource
from fix_contract import FixOutcome, OpenedPullRequest
from incident_events import (
    ActionTaken,
    ChangesRetrieved,
    CommunicationFailed,
    ExecutiveSynopsisWritten,
    FixAttempted,
    HypothesisFormed,
    IncidentEvent,
    OfferExpired,
    OnsetDetected,
    PostmortemWritten,
    QuestionAnswered,
    ResolutionOffered,
    StatusChanged,
    WithdrawalOffered,
)
from incident_record.repository import events, incidents, references
from incident_record.repository.shapes import EXECUTIVE_SYNOPSIS, RECORD_SHAPES
from mitigation_contract import REVERT_FEATURE_FLAG
from narration import NarrationLine, a_narration_line
from postgres import connect_from_env
from slack_sdk import WebClient

from communication_test.framework.assertions import the_gaps_written_down_are
from communication_test.framework.builders import an_incident_with_a_synopsis
from communication_test.framework.slack import messages_posted_to, slack_will_throttle

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"
# The on-call platform's name, as its adapter gives it.
THE_ON_CALL_PLATFORM = "PagerDuty"

A_WAR_ROOM = "C-war-room"

# Where write-ups are kept, which a team may well configure to be the war room
# itself. Separate here because two channels is the case that can go wrong.
AN_ARCHIVE = "C-postmortems"

# Who an executive synopsis is sent to: a member, as a direct message, and a
# channel. The double takes any id as somewhere to post, as Slack takes either.
A_MEMBER = "U-some-member"
A_BOARD_CHANNEL = "C-board"

# An id Slack refuses to post to - a channel the app was never invited to.
A_CHANNEL_GONE = "C-gone"

# What Slack answers a post to such an id, as the double is told to answer it.
CHANNEL_NOT_FOUND = "channel_not_found"

# What Slack answers an update to a message it does not hold, as the double
# answers it of its own accord.
MESSAGE_NOT_FOUND = "message_not_found"

# Why a synopsis nobody could read reached nobody, as the timeline says it.
SYNOPSIS_UNREADABLE = "the synopsis could not be read"

# Where Argus answers, as somebody outside it would reach it. A test's own
# address rather than the configured one: a link is right or wrong regardless
# of where this run happens to be serving.
ARGUS_AT = "http://argus.example"

# What a line with no page of its own is handed over with, as the relay hands
# over every line.
NO_LINK = None

# The message a person wrote in the war room's thread, as Slack named it - what
# an offer is about, and what its button has to carry back.
SOME_PERSONS_MESSAGE = "1788999999.000001"
ANOTHER_PERSONS_MESSAGE = "1788999999.000002"

# A message an offer is remembered for that Slack never posted.
A_MESSAGE_NEVER_POSTED = "1788999999.999999"

# The person who wrote, and who goes on to resolve the incident themselves.
SOME_PERSON_NAME = "some person"

# What the incident's lines are about, where a message has to name it.
SOME_FLAG = "monthly-spend-feature"

# Where the service's source is kept, and the fix Code-Fix proposed there.
DONT_CARE_BRANCH = "argus/fix-abc"
SOME_REPOSITORY = "acme/shop"
SOME_REPOSITORY_ADDRESS = f"https://github.invalid/{SOME_REPOSITORY}"
SOME_PULL_REQUEST_NUMBER = 7
A_PULL_REQUEST = OpenedPullRequest(
    number=SOME_PULL_REQUEST_NUMBER,
    url=f"{SOME_REPOSITORY_ADDRESS}/pull/{SOME_PULL_REQUEST_NUMBER}",
    branch=DONT_CARE_BRANCH)

# A cause whose names a write-up quotes: a setting, and the two values it moved
# between.
SOME_SETTING = "categoriser.model"
SOME_OLD_VALUE = "v1"
SOME_NEW_VALUE = "v2"

# What a revision a write-up names did.
SOME_CONSEQUENCE = "made every page slow"

# The words the line for a written postmortem says it with.
WROTE_THE_POSTMORTEM = "Wrote the postmortem"

# The logger a line that could not be said, or changed, is logged by.
LOGGED_BY = "communication.saying"

# Nothing these tests assert reads any of these.
DONT_CARE_ALERT = Alert(service="io-shop", alert_name="HighErrorRate")
DONT_CARE_ONSET = datetime(2026, 8, 30, 10, 3, tzinfo=UTC)
DONT_CARE_MOMENT = datetime(2026, 10, 11, 12, 0, tzinfo=UTC)
DONT_CARE_MESSAGE = Reference(source="some-chat", kind="some-kind", value="some-message")
DONT_CARE_PROSE = "dont care"
DONT_CARE_DETAIL = "dont care what the node said"
DONT_CARE_CAUSE = "A month with no purchases broke the account pages."
DONT_CARE_SUMMARY = f"Account pages failed for a third of shoppers. {DONT_CARE_CAUSE}"
DONT_CARE_ENGINEER_MINUTES = 34
DONT_CARE_PERSON_ID = "some-person-id"
DONT_CARE_SAID = "rolled the flag back by hand, we're fine"
DONT_CARE_OTHER_PERSON_ID = "another-person-id"
DONT_CARE_OTHER_PERSON_NAME = "another person"
DONT_CARE_OTHER_SAID = "stop, I've got this"
DONT_CARE_TOKEN = "xoxb-dont-care"
DONT_CARE_SIGNING_SECRET = ""
DONT_CARE_ARGUS_AT = ""
DONT_CARE_FILED_IN = ""

# Where an offer of one kind is remembered, as the incident's references name it.
type OfferPlace = Callable[[str, str, str], Reference]


@pytest.mark.component
def test_an_announced_line_is_posted_to_the_channel(
        slack: str, a_clean_database: None) -> None:
    # Addressed to everyone, including whoever is not following this incident.
    # A reply would reach only the people who already know.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_incident_ending(an_incident_id)),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(all_of(
                _it_landed(),
                _slack_holds_one_message(slack),
                _that_message_went_to(slack, A_WAR_ROOM),
                _that_message_was_not_a_reply(slack)
            ))


@pytest.mark.component
def test_the_first_message_becomes_the_conversation_the_incident_is_told_in(
        slack: str, a_clean_database: None) -> None:
    # An incident's thread is whatever Slack called its first message. Not
    # remembering it would leave every later line to start a conversation of
    # its own, which is a channel of loose sentences about several incidents.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()
        a_destination = _a_destination_pointed_at(slack)

        Scenario() \
            .given(
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_onset_of(an_incident_id)),
                                              Register.ANNOUNCED, NO_LINK))
            ) \
            .when(lambda: _the_thread_in(conn, an_incident_id, A_WAR_ROOM)) \
            .then(_it_is_the_thread_slack_opened(slack))


@pytest.mark.component
def test_a_followed_line_is_a_reply_in_the_incident_s_own_thread(
        slack: str, a_clean_database: None) -> None:
    # The body of an incident, kept out of everybody's way: following it is a
    # choice made once, rather than an interruption taken per line.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()
        a_destination = _a_destination_pointed_at(slack)

        Scenario() \
            .given(
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_onset_of(an_incident_id)),
                                              Register.ANNOUNCED, NO_LINK))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_action_on(an_incident_id)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(all_of(
                _it_landed(),
                _the_last_message_replied_to_the_first(slack)
            ))


@pytest.mark.component
def test_a_followed_line_with_no_thread_yet_goes_to_the_channel(
        slack: str, a_clean_database: None) -> None:
    # The opening message failed, or this relay arrived mid-incident. A line in
    # the wrong shape is worth more than silence about an incident being
    # worked, so it goes to the channel - and becomes the thread the rest of
    # the incident joins.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_action_on(an_incident_id)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(all_of(
                _it_landed(),
                _that_message_was_not_a_reply(slack),
                _the_incident_now_has_a_thread(conn, an_incident_id)
            ))


@pytest.mark.component
def test_a_line_names_who_did_it_and_marks_the_word_the_dashboard_marks(
        slack: str, a_clean_database: None) -> None:
    # The same account the page shows, in Slack's own emphasis. `who` is on the
    # line because "what did Argus do" is really "which of its agents did
    # what", and the marked word is the flag, the status, the verdict - the one
    # thing somebody scanning a channel needs to find without reading.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_action_on(an_incident_id)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(all_of(
                _that_message_names(slack, "Mitigator"),
                _that_message_marks(slack, SOME_FLAG)
            ))


@pytest.mark.component
def test_what_code_fix_said_of_the_code_reaches_the_thread_with_its_line(
        slack: str, a_clean_database: None) -> None:
    # Somebody following the thread is owed what somebody on the page reads:
    # no code-level fix here, and what Code-Fix says would have to change.
    some_explanation = "scrape.yaml would have to name the port http-metrics"

    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_no_fix_found_on(an_incident_id,
                                                                some_explanation)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(
                _that_message_says(slack, some_explanation)
            )


@pytest.mark.component
def test_an_answer_written_in_markdown_is_said_in_slack_s_own_markup(
        slack: str, a_clean_database: None) -> None:
    # The model answers in Markdown, and `**` in Slack is two stars. Not set
    # apart as a whole either: an answer of several paragraphs inside one
    # emphasis is unreadable.
    some_heading = "Investigation (14:15)"
    some_rest = "\n- Reverted the flag"

    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(QuestionAnswered(
                                            incident_id=an_incident_id,
                                            message=DONT_CARE_MESSAGE,
                                            answer=f"**{some_heading}**{some_rest}")),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(
                _that_message_says(slack, f"the thread: *{some_heading}*{some_rest}")
            )


@pytest.mark.component
def test_a_name_the_walk_quoted_is_said_as_code(
        slack: str, a_clean_database: None) -> None:
    # The brackets mark a name off for a model reading the record, and a reader
    # of the channel needs it marked off too - in the marked word as well.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(
                                            _a_postmortem_quoting_names_on(an_incident_id)),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(
                _that_message_marks(slack, _the_setting_moving(lambda name: f"`{name}`"))
            )


@pytest.mark.component
def test_a_revision_the_incident_read_is_said_short_and_opens_its_commit(
        slack: str, a_clean_database: None) -> None:
    # Said whole in the record; forty characters in a channel read as noise.
    # Short as the postmortem says it, from the changes the incident read -
    # and, short, a name a reader cannot look up by hand, so it opens there.
    some_revision = "26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2"

    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        events.record(conn, _a_deploy_read_on(an_incident_id, some_revision))
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_a_postmortem_naming_on(an_incident_id,
                                                                       some_revision)),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(
                _that_message_marks(slack,
                                    f"<{_the_commit_address(some_revision)}|"
                                    f"{some_revision[:7]}> {SOME_CONSEQUENCE}")
            )


@pytest.mark.component
def test_a_proposed_fix_is_said_by_its_name_and_opens_the_pull_request(
        slack: str, a_clean_database: None) -> None:
    # An address is a name for a browser. Said by the name Argus gives the pull
    # request everywhere it mentions it, and leading there.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        events.record(conn, a_proposal := _a_fix_proposed_on(an_incident_id, A_PULL_REQUEST))
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id, *_told(a_proposal),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(
                _that_message_marks(slack,
                                    f"<{A_PULL_REQUEST.url}|PR #{A_PULL_REQUEST.number}>")
            )


@pytest.mark.component
def test_the_escalation_a_proposed_fix_left_says_it_by_its_name_too(
        slack: str, a_clean_database: None) -> None:
    # The line moving the incident to escalated names the pull request it is
    # waiting on, and says it as the proposal's own line does.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        events.record(conn, _a_fix_proposed_on(an_incident_id, A_PULL_REQUEST))
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(StatusChanged(
                                            incident_id=an_incident_id,
                                            to_status=IncidentStatus.ESCALATED,
                                            detail=f"a draft pull request is open at "
                                                   f"{A_PULL_REQUEST.url}")),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(
                _that_message_says(slack,
                                   f"open at <{A_PULL_REQUEST.url}|PR #{A_PULL_REQUEST.number}>")
            )


@pytest.mark.component
def test_a_candidate_formed_is_said_by_its_number_with_what_it_is(
        slack: str, a_clean_database: None) -> None:
    # Said each on its own message, "Formed 1 candidate cause, best first:" twice
    # read as two lists of one. By its number as the walk page shows it instead,
    # and never by its rank: rank restarts each round, so a second round's first
    # would be said as the first round's - where the number counts on, as the
    # postmortem's C labels do. This one is a second round's first.
    some_summary = "the scrape still selects the port by its old name"
    its_rank = 1
    candidates_formed_before = 2
    its_number = its_rank + candidates_formed_before

    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_a_candidate_formed_on(an_incident_id,
                                                                      some_summary,
                                                                      rank=its_rank,
                                                                      number=its_number)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(
                _that_message_says(slack, f"Formed candidate cause #{its_number}: {some_summary}")
            )


@pytest.mark.component
def test_a_flag_moved_says_from_what_to_what(
        slack: str, a_clean_database: None) -> None:
    # The page shows the move as two states, one struck through; a message has
    # only the sentence, which ended on "moved" with nowhere it moved to.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_action_on(an_incident_id)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(
                _that_message_says(slack, "moved from ON to OFF")
            )


@pytest.mark.component
def test_an_offer_is_a_reply_whose_button_answers_the_person_s_own_message(
        slack: str, a_clean_database: None) -> None:
    # The one line a person answers with a press. The button names the message
    # it is about, because a press is matched to its offer by that message -
    # and only whoever wrote it may confirm. In the thread, beside the message
    # it answers, rather than in the channel where nobody wrote anything.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()
        a_destination = _a_destination_pointed_at(slack)

        Scenario() \
            .given(
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_onset_of(an_incident_id)),
                                              Register.ANNOUNCED, NO_LINK))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_offer_on(an_incident_id)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(all_of(
                _it_landed(),
                _the_last_message_replied_to_the_first(slack),
                _the_last_message_carries_one_button(slack,
                                                     action_id=CONFIRM_ACTION,
                                                     value=SOME_PERSONS_MESSAGE)
            ))


@pytest.mark.component
def test_an_offer_is_remembered_so_that_it_can_be_retired(
        slack: str, a_clean_database: None) -> None:
    # A button outlives the question it asked: the incident may end by another
    # channel while it is still on screen. Whatever Slack called the offer is
    # kept against the incident, so that whoever ends it can find the button
    # again and take it away.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_offer_on(an_incident_id)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(_the_offers_remembered_are_the_ones_slack_holds(conn, an_incident_id, slack))


@pytest.mark.component
def test_a_line_that_offers_nothing_is_not_remembered_as_an_offer(
        slack: str, a_clean_database: None) -> None:
    # Only a message with a button has a button to retire. Every other line
    # remembered as an offer would be one more message rewritten when the
    # incident ends - the account of it, overwritten by its ending.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_action_on(an_incident_id)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(_no_offer_is_remembered(conn, an_incident_id))


@pytest.mark.component
def test_an_offer_slack_refused_leaves_no_offer_to_retire(
        slack: str, a_clean_database: None) -> None:
    # Refused for good, so there is no message to come back to. Remembering one
    # would send the ending looking for a button nobody was ever shown.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack),
                calling(lambda: _slack_will_refuse(slack))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_offer_on(an_incident_id)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(all_of(
                _it_will_never_land(),
                _no_offer_is_remembered(conn, an_incident_id)
            ))


@pytest.mark.component
def test_an_incident_past_resolving_takes_the_button_off_its_offer(
        slack: str, a_clean_database: None) -> None:
    # A button outlives the question it asked. Once the incident is resolved -
    # by this press, by PagerDuty, from the page - the offer says who ended it
    # and through what, and carries nothing left to press: a button that does
    # nothing when pressed reads as Argus not listening.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()
        a_destination = _a_destination_pointed_at(slack)

        Scenario() \
            .given(
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_onset_of(an_incident_id)),
                                              Register.ANNOUNCED, NO_LINK)),
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_offer_on(an_incident_id)),
                                              Register.FOLLOWED, NO_LINK))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_resolved_by(
                                            an_incident_id,
                                            SOME_PERSON_NAME,
                                            ReportChannel.ON_CALL_PLATFORM,
                                            THE_ON_CALL_PLATFORM
                                        )),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(all_of(
                _it_landed(),
                _the_offer_now_says(slack, SOME_PERSON_NAME, "PagerDuty")
            ))


@pytest.mark.component
def test_a_move_that_still_takes_a_resolution_leaves_the_offer_standing(
        slack: str, a_clean_database: None) -> None:
    # Mitigated is as far as Argus goes and not as far as the incident goes:
    # the person who said it is fixed may still be the one who resolves it.
    # Taking their button away here would leave them the page and nothing else.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()
        a_destination = _a_destination_pointed_at(slack)

        Scenario() \
            .given(
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_onset_of(an_incident_id)),
                                              Register.ANNOUNCED, NO_LINK)),
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_offer_on(an_incident_id)),
                                              Register.FOLLOWED, NO_LINK))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_a_move_of(an_incident_id,
                                                          to=IncidentStatus.MITIGATED)),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(_the_offer_still_asks(slack))


@pytest.mark.component
def test_an_offer_not_confirmed_in_time_loses_its_button(
        slack: str, a_clean_database: None) -> None:
    # Argus stopped waiting and carried on, so the question is no longer being
    # asked. A button left on it would resolve an incident on an answer nobody
    # was waiting for any more - the person who still means it writes again.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()
        a_destination = _a_destination_pointed_at(slack)

        Scenario() \
            .given(
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_onset_of(an_incident_id)),
                                              Register.ANNOUNCED, NO_LINK)),
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_offer_on(an_incident_id)),
                                              Register.FOLLOWED, NO_LINK))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_offer_expiring_on(an_incident_id)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(all_of(
                _it_landed(),
                _the_offer_now_says(slack, "not confirmed in time")
            ))


@pytest.mark.component
@pytest.mark.parametrize(("offered", "label"), [("resolution", "Mark resolved"),
                                                ("withdrawal", "Stand Argus down")])
def test_an_offer_s_button_says_what_pressing_it_does(
        offered: str, label: str, slack: str, a_clean_database: None) -> None:
    # The one button looks the same to the platform whatever it confirms, so
    # its words are the only place a person reads which ending they are about
    # to bring about - and standing Argus down puts back what it changed.
    an_offer_on = {"resolution": _the_offer_on, "withdrawal": _the_withdrawal_offer_on}[offered]

    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(an_offer_on(an_incident_id)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(_the_last_message_s_button_says(slack, label))


@pytest.mark.component
def test_an_offer_to_withdraw_is_remembered_as_one(
        slack: str, a_clean_database: None) -> None:
    # Remembered by what it offers, because the incident's endings retire the
    # two differently: mitigated takes a withdrawal's button away and leaves a
    # resolution's.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(
                                            _the_withdrawal_offer_on(an_incident_id)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(all_of(
                _the_offers_remembered_are_the_ones_slack_holds(conn, an_incident_id, slack,
                                                                a_chat_withdrawal_offer),
                _no_offer_is_remembered(conn, an_incident_id, CHAT_RESOLUTION_OFFER)
            ))


@pytest.mark.component
def test_a_mitigated_incident_takes_the_button_off_an_offer_to_withdraw_only(
        slack: str, a_clean_database: None) -> None:
    # Code-Fix finished and left the incident mitigated. Nobody can withdraw it
    # now - its unwind would put back the change holding the service up - so
    # that button would do nothing; the resolution's still can.
    the_resolution_offer_at = 1
    the_withdrawal_offer_at = the_resolution_offer_at + 1

    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()
        a_destination = _a_destination_pointed_at(slack)

        Scenario() \
            .given(
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_onset_of(an_incident_id)),
                                              Register.ANNOUNCED, NO_LINK)),
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_offer_on(an_incident_id)),
                                              Register.FOLLOWED, NO_LINK)),
                calling(lambda: a_destination(an_incident_id,
                                              *_told(
                                                  _the_withdrawal_offer_on(an_incident_id)),
                                              Register.FOLLOWED, NO_LINK))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_a_move_of(an_incident_id,
                                                          to=IncidentStatus.MITIGATED)),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(all_of(
                _the_offer_still_asks(slack, at=the_resolution_offer_at),
                _the_offer_now_says(slack, "MITIGATED", at=the_withdrawal_offer_at)
            ))


@pytest.mark.component
@pytest.mark.parametrize("ending", ["resolved", "expired"])
def test_an_ending_past_resolving_or_an_expiry_takes_the_button_off_every_offer(
        ending: str, slack: str, a_clean_database: None) -> None:
    # Neither ending is possible after a resolution, and an expiry is Argus
    # carrying on without either answer - so both buttons go, whichever kind.
    the_resolution_offer_at = 1
    the_withdrawal_offer_at = the_resolution_offer_at + 1

    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()
        a_destination = _a_destination_pointed_at(slack)
        an_ending = {
            "resolved": _resolved_by(an_incident_id, SOME_PERSON_NAME,
                                     ReportChannel.ON_CALL_PLATFORM, THE_ON_CALL_PLATFORM),
            "expired": _the_offer_expiring_on(an_incident_id)
        }[ending]

        Scenario() \
            .given(
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_onset_of(an_incident_id)),
                                              Register.ANNOUNCED, NO_LINK)),
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_offer_on(an_incident_id)),
                                              Register.FOLLOWED, NO_LINK)),
                calling(lambda: a_destination(an_incident_id,
                                              *_told(
                                                  _the_withdrawal_offer_on(an_incident_id)),
                                              Register.FOLLOWED, NO_LINK))
            ) \
            .when(lambda: a_destination(an_incident_id, *_told(an_ending),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(all_of(
                _the_offer_now_says(slack, at=the_resolution_offer_at),
                _the_offer_now_says(slack, at=the_withdrawal_offer_at)
            ))


@pytest.mark.component
def test_an_offer_slack_would_not_take_the_button_off_is_written_down(
        slack: str, a_clean_database: None) -> None:
    # Somebody deleted the offer, or the workspace lost it. The incident is
    # resolved all the same - this is a line that could not be changed, not a
    # decision that failed - and the timeline says so, as it does for a line
    # that could not be said.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()
        an_ending = _resolved_by(an_incident_id, SOME_PERSON_NAME,
                                 ReportChannel.CHAT_PLATFORM, THE_CHAT_PLATFORM)

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack),
                calling(lambda: _an_offer_slack_no_longer_holds(conn, an_incident_id))
            ) \
            .when(lambda: a_destination(an_incident_id, *_told(an_ending),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(all_of(
                _it_landed(),
                _that_failure_says(conn, an_incident_id,
                                   refusal=MESSAGE_NOT_FOUND,
                                   channel=A_WAR_ROOM,
                                   about=an_ending.kind)
            ))


@pytest.mark.component
def test_a_message_refused_for_good_is_reported_as_never_landing(
        slack: str, a_clean_database: None) -> None:
    # A channel that is not there is not there on the next pass either. The
    # relay reads this as "pass over it" - answering that it landed would count
    # a line nobody saw, and answering "not now" would stop the account here
    # for as long as the workspace stays the way it is.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack),
                calling(lambda: _slack_will_refuse(slack))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_onset_of(an_incident_id)),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(all_of(
                _it_will_never_land(),
                _slack_holds_nothing(slack),
                _the_incident_has_no_thread(conn, an_incident_id)
            ))


@pytest.mark.component
def test_a_line_refused_for_good_is_written_down_on_the_incident(
        slack: str, a_clean_database: None) -> None:
    # The gap in the account, explained where the account is. Slack is where a
    # human was going to read this and the one place it cannot now be said, so
    # the timeline is what has to carry that Argus tried and was refused - and
    # which refusal it was, because a renamed channel and a revoked token need
    # different people to fix them.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()
        an_onset = _the_onset_of(an_incident_id)

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack),
                calling(lambda: _slack_will_refuse(slack))
            ) \
            .when(lambda: a_destination(an_incident_id, *_told(an_onset),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(
                _that_failure_says(conn, an_incident_id,
                                   refusal=CHANNEL_NOT_FOUND,
                                   channel=A_WAR_ROOM,
                                   about=an_onset.kind)
            )


@pytest.mark.component
def test_a_filed_line_goes_to_the_archive_and_everything_else_to_the_war_room(
        slack: str, a_clean_database: None) -> None:
    # Two channels, one destination. Which one a line lands in is decided by
    # its register and nothing else - so a team that keeps its write-ups
    # somewhere of their own gets them there, and the conversation about the
    # incident is not interrupted by the record of it. No name for the archive,
    # which the war room would be told in a message of its own.
    dont_care_briefed_to = ""
    no_name_for_the_archive = ""

    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := a_destination_per_register(
                    conversation=_a_destination_pointed_at(slack),
                    archive=_a_destination_pointed_at(slack, channel=AN_ARCHIVE),
                    briefing=_a_briefing_pointed_at(slack, sent_to=dont_care_briefed_to,
                                                    argus_at=DONT_CARE_ARGUS_AT),
                    argus_at=DONT_CARE_ARGUS_AT,
                    filed_in=no_name_for_the_archive
                )
            ) \
            .when(lambda: [
                a_destination(an_incident_id,
                              *_told(_the_incident_ending(an_incident_id)),
                              Register.ANNOUNCED, NO_LINK),
                a_destination(an_incident_id,
                              *_told(_the_write_up_of(an_incident_id)),
                              Register.FILED, NO_LINK)
            ]) \
            .then(all_of(
                _the_messages_in(slack, A_WAR_ROOM, count=1),
                _the_messages_in(slack, AN_ARCHIVE, count=1),
                _the_only_message_in(slack, AN_ARCHIVE, mentions=WROTE_THE_POSTMORTEM)
            ))


@pytest.mark.component
def test_an_offer_said_through_the_registers_keeps_its_button(
        slack: str, a_clean_database: None) -> None:
    # The relay has one destination, and it is this one. What an event offers
    # is handed on to whichever destination the register chooses - one that
    # dropped it on the way would post every offer as a sentence nobody can
    # answer.
    dont_care_briefed_to = ""

    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()
        a_destination = a_destination_per_register(
            conversation=_a_destination_pointed_at(slack),
            archive=_a_destination_pointed_at(slack, channel=AN_ARCHIVE),
            briefing=_a_briefing_pointed_at(slack, sent_to=dont_care_briefed_to,
                                            argus_at=DONT_CARE_ARGUS_AT),
            argus_at=DONT_CARE_ARGUS_AT,
            filed_in=DONT_CARE_FILED_IN
        )

        Scenario() \
            .given(
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_onset_of(an_incident_id)),
                                              Register.ANNOUNCED, NO_LINK))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_offer_on(an_incident_id)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(_the_last_message_carries_one_button(slack,
                                                       action_id=CONFIRM_ACTION,
                                                       value=SOME_PERSONS_MESSAGE))


@pytest.mark.component
def test_a_write_up_filed_elsewhere_is_pointed_at_from_the_war_room(
        slack: str, a_clean_database: None) -> None:
    # A conversation that ends without mentioning the write-up leaves whoever
    # followed the incident to guess that one exists. Told where to look rather
    # than told what it says - the postmortem is long, it is already somewhere,
    # and both messages carry the link to the page that holds all of it.
    dont_care_briefed_to = ""

    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()
        its_page = f"{ARGUS_AT}/incidents/{an_incident_id}/postmortem"

        Scenario() \
            .given(
                a_destination := a_destination_per_register(
                    conversation=_a_destination_pointed_at(slack),
                    archive=_a_destination_pointed_at(slack, channel=AN_ARCHIVE),
                    briefing=_a_briefing_pointed_at(slack, sent_to=dont_care_briefed_to,
                                                    argus_at=DONT_CARE_ARGUS_AT),
                    argus_at=ARGUS_AT,
                    filed_in=AN_ARCHIVE
                )
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_write_up_of(an_incident_id)),
                                        Register.FILED, NO_LINK)) \
            .then(all_of(
                _the_only_message_in(slack, AN_ARCHIVE, mentions=WROTE_THE_POSTMORTEM),
                _the_only_message_in(slack, AN_ARCHIVE, mentions=its_page),
                _the_only_message_in(slack, A_WAR_ROOM, mentions=AN_ARCHIVE),
                _the_only_message_in(slack, A_WAR_ROOM, mentions=its_page)
            ))


@pytest.mark.component
def test_a_page_handed_over_with_a_line_is_said_with_it(
        slack: str, a_clean_database: None) -> None:
    # The one destination the relay has adds a write-up's page itself and hands
    # any other on. One dropped on the way is a line that reads whole and leads
    # nowhere, with nothing to say a page was ever there.
    dont_care_briefed_to = ""
    some_page = Link(url=f"{ARGUS_AT}/some-page", label="some label")

    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := a_destination_per_register(
                    conversation=_a_destination_pointed_at(slack),
                    archive=_a_destination_pointed_at(slack, channel=AN_ARCHIVE),
                    briefing=_a_briefing_pointed_at(slack, sent_to=dont_care_briefed_to,
                                                    argus_at=DONT_CARE_ARGUS_AT),
                    argus_at=DONT_CARE_ARGUS_AT,
                    filed_in=DONT_CARE_FILED_IN
                )
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_onset_of(an_incident_id)),
                                        Register.ANNOUNCED, some_page)) \
            .then(_the_only_message_in(slack, A_WAR_ROOM, mentions=some_page.url))


@pytest.mark.component
def test_a_line_refused_for_good_is_logged_as_an_error(
        slack: str, a_clean_database: None, caplog: pytest.LogCaptureFixture) -> None:
    # A line of the incident's account that nobody will ever read in Slack, and
    # a channel or a token somebody has to go and fix before the next one.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack),
                calling(lambda: _slack_will_refuse(slack))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_onset_of(an_incident_id)),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(
                one_record_was_logged(caplog, LOGGED_BY,
                                      logging.ERROR, "line will never be said",
                                      values={ARGUS_INCIDENT_ID: an_incident_id,
                                              "channel": A_WAR_ROOM,
                                              "refusal": CHANNEL_NOT_FOUND})
            )


@pytest.mark.component
def test_a_line_said_is_logged_with_the_incident_it_is_of(
        slack: str, a_clean_database: None, caplog: pytest.LogCaptureFixture) -> None:
    # For whoever turns DEBUG on to trace one conversation: several incidents' lines
    # go out of this one process, and a channel is shared by them all.
    caplog.set_level(logging.DEBUG, logger=LOGGED_BY)

    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_onset_of(an_incident_id)),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(
                one_record_was_logged(caplog, LOGGED_BY, logging.DEBUG, "line said",
                                      values={ARGUS_INCIDENT_ID: an_incident_id,
                                              "channel": A_WAR_ROOM})
            )


@pytest.mark.component
def test_an_offer_that_keeps_its_button_is_logged_as_a_warning(
        slack: str, a_clean_database: None, caplog: pytest.LogCaptureFixture) -> None:
    # A warning rather than an error: the incident is over and a press on what
    # is left changes nothing. What somebody may want to know is which channel
    # and why, since a message that still asks is a small lie in that channel.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack),
                calling(lambda: _an_offer_slack_no_longer_holds(conn, an_incident_id))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_resolved_by(
                                            an_incident_id,
                                            SOME_PERSON_NAME,
                                            ReportChannel.CHAT_PLATFORM,
                                            THE_CHAT_PLATFORM
                                        )),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(
                one_record_was_logged(caplog, LOGGED_BY,
                                      logging.WARNING, "offer keeps its button",
                                      values={ARGUS_INCIDENT_ID: an_incident_id,
                                              "channel": A_WAR_ROOM,
                                              "refusal": MESSAGE_NOT_FOUND})
            )


@pytest.mark.component
def test_a_synopsis_is_sent_to_each_id_configured_and_nowhere_else(
        slack: str, a_clean_database: None) -> None:
    # It states what each title's time on the incident cost, so it goes to the
    # people it is for and to nobody else: not the war room, not a thread, not
    # the postmortem channel, all of which the responders it prices read. A
    # member's id is a direct message and a channel's a post there - Slack
    # takes either as where to post, so one list holds both.
    with connect_from_env() as conn:
        an_incident_id = an_incident_with_a_synopsis(conn)

        Scenario() \
            .given(
                a_destination := a_destination_per_register(
                    conversation=_a_destination_pointed_at(slack),
                    archive=_a_destination_pointed_at(slack, channel=AN_ARCHIVE),
                    briefing=_a_briefing_pointed_at(slack, sent_to=f"{A_MEMBER},{A_BOARD_CHANNEL}",
                                                    argus_at=DONT_CARE_ARGUS_AT),
                    argus_at=DONT_CARE_ARGUS_AT,
                    filed_in=DONT_CARE_FILED_IN
                )
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_synopsis_written_for(an_incident_id)),
                                        Register.BRIEFED, NO_LINK)) \
            .then(all_of(
                _it_landed(),
                _the_messages_in(slack, A_MEMBER, count=1),
                _the_messages_in(slack, A_BOARD_CHANNEL, count=1),
                _the_messages_in(slack, A_WAR_ROOM, count=0),
                _the_messages_in(slack, AN_ARCHIVE, count=0)
            ))


@pytest.mark.component
def test_a_synopsis_is_its_overview_and_a_link_to_the_whole_of_it(
        slack: str, a_clean_database: None) -> None:
    # The overview is what a notification shows before the message is opened,
    # so it is the message's line, said once. The rest of the synopsis is not
    # in the message: it is a click away, in its PDF, as the postmortem is.
    some_overview = "Checkout failed for 7m 12s after a flag change; Argus turned it off."

    with connect_from_env() as conn:
        an_incident_id = an_incident_with_a_synopsis(conn, overview=some_overview)
        its_pdf = f"{ARGUS_AT}/incidents/{an_incident_id}/synopsis.pdf"

        Scenario() \
            .given(
                a_destination := _a_briefing_pointed_at(slack, sent_to=A_MEMBER,
                                                        argus_at=ARGUS_AT)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_synopsis_written_for(an_incident_id)),
                                        Register.BRIEFED, NO_LINK)) \
            .then(all_of(
                _that_message_opens_with(slack, f"Postmortem Writer: {some_overview}"),
                _that_message_says_once(slack, some_overview),
                _that_message_does_not_say(slack, "Human cost"),
                _that_message_says(slack, its_pdf)
            ))


@pytest.mark.component
def test_ids_written_with_a_space_after_each_comma_are_each_sent_it(
        slack: str, a_clean_database: None) -> None:
    # How a person writes a list. An id with a space in front of it is one
    # Slack has never heard of.
    with connect_from_env() as conn:
        an_incident_id = an_incident_with_a_synopsis(conn)

        Scenario() \
            .given(
                a_destination := _a_briefing_pointed_at(slack,
                                                        sent_to=f"{A_MEMBER}, {A_BOARD_CHANNEL}",
                                                        argus_at=DONT_CARE_ARGUS_AT)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_synopsis_written_for(an_incident_id)),
                                        Register.BRIEFED, NO_LINK)) \
            .then(all_of(
                _the_messages_in(slack, A_MEMBER, count=1),
                _the_messages_in(slack, A_BOARD_CHANNEL, count=1)
            ))


@pytest.mark.component
def test_nothing_is_sent_where_no_id_is_configured(
        slack: str, a_clean_database: None) -> None:
    # The synopsis is written whatever is configured, and here it is for
    # nobody. Nothing was owed to anyone, so the relay moves on past it.
    no_ids = ""

    with connect_from_env() as conn:
        an_incident_id = an_incident_with_a_synopsis(conn)

        Scenario() \
            .given(
                a_destination := _a_briefing_pointed_at(slack, sent_to=no_ids,
                                                        argus_at=DONT_CARE_ARGUS_AT)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_synopsis_written_for(an_incident_id)),
                                        Register.BRIEFED, NO_LINK)) \
            .then(all_of(
                _it_landed(),
                _slack_holds_nothing(slack)
            ))


@pytest.mark.component
def test_an_id_slack_refuses_is_written_down_and_the_others_are_still_sent_it(
        slack: str, a_clean_database: None) -> None:
    # A member who left, a channel the app was never invited to: refused for
    # good, and nothing to do with the next id on the list. The timeline says
    # which id and why, since each needs somebody different to fix it.
    with connect_from_env() as conn:
        an_incident_id = an_incident_with_a_synopsis(conn)

        Scenario() \
            .given(
                a_destination := _a_briefing_pointed_at(slack,
                                                        sent_to=f"{A_CHANNEL_GONE},{A_MEMBER}",
                                                        argus_at=DONT_CARE_ARGUS_AT),
                calling(lambda: _slack_will_refuse(slack))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_synopsis_written_for(an_incident_id)),
                                        Register.BRIEFED, NO_LINK)) \
            .then(all_of(
                _it_landed(),
                _the_messages_in(slack, A_MEMBER, count=1),
                _that_failure_says(conn, an_incident_id,
                                   refusal=CHANNEL_NOT_FOUND,
                                   channel=A_CHANNEL_GONE,
                                   about=_the_synopsis_written_for(an_incident_id).kind)
            ))


@pytest.mark.component
def test_a_synopsis_every_id_refuses_never_lands(
        slack: str, a_clean_database: None) -> None:
    # Nobody it was for has it, and the next pass would be refused the same.
    with connect_from_env() as conn:
        an_incident_id = an_incident_with_a_synopsis(conn)

        Scenario() \
            .given(
                a_destination := _a_briefing_pointed_at(slack, sent_to=A_CHANNEL_GONE,
                                                        argus_at=DONT_CARE_ARGUS_AT),
                calling(lambda: _slack_will_refuse(slack))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_synopsis_written_for(an_incident_id)),
                                        Register.BRIEFED, NO_LINK)) \
            .then(
                _it_will_never_land()
            )


@pytest.mark.component
def test_an_id_slack_asks_to_wait_is_sent_it_on_the_next_pass_and_nobody_twice(
        slack: str, a_clean_database: None) -> None:
    # A throttle says nothing about the message, so the line waits and comes
    # round again. Whoever already has the synopsis is not sent it a second
    # time: each id it reached is remembered against the incident.
    with connect_from_env() as conn:
        an_incident_id = an_incident_with_a_synopsis(conn)
        a_line, its_offers = _told(_the_synopsis_written_for(an_incident_id))

        Scenario() \
            .given(
                a_destination := _a_briefing_pointed_at(slack,
                                                        sent_to=f"{A_MEMBER},{A_BOARD_CHANNEL}",
                                                        argus_at=DONT_CARE_ARGUS_AT),
                calling(lambda: slack_will_throttle(slack))
            ) \
            .when(lambda: [a_destination(an_incident_id, a_line, its_offers, Register.BRIEFED,
                                         NO_LINK),
                           a_destination(an_incident_id, a_line, its_offers, Register.BRIEFED,
                                         NO_LINK)]) \
            .then(all_of(
                _the_outcomes_were([Outcome.NOT_NOW, Outcome.SAID]),
                _the_messages_in(slack, A_MEMBER, count=1),
                _the_messages_in(slack, A_BOARD_CHANNEL, count=1)
            ))


@pytest.mark.component
def test_an_id_refused_while_another_is_told_to_wait_is_written_down_once(
        slack: str, a_clean_database: None, caplog: pytest.LogCaptureFixture) -> None:
    # The refused id is asked again with the one that waits, and refused again.
    # Written down each time, a throttle of a minute would put one refusal on
    # the timeline thirty times - so it is written by the look that leaves
    # nobody waiting.
    with connect_from_env() as conn:
        an_incident_id = an_incident_with_a_synopsis(conn)
        a_line, its_offers = _told(_the_synopsis_written_for(an_incident_id))

        Scenario() \
            .given(
                a_destination := _a_briefing_pointed_at(slack,
                                                        sent_to=f"{A_CHANNEL_GONE},{A_MEMBER}",
                                                        argus_at=DONT_CARE_ARGUS_AT),
                calling(lambda: _slack_will_refuse(slack)),
                calling(lambda: slack_will_throttle(slack)),
                calling(lambda: _slack_will_refuse(slack))
            ) \
            .when(lambda: [a_destination(an_incident_id, a_line, its_offers, Register.BRIEFED,
                                         NO_LINK),
                           a_destination(an_incident_id, a_line, its_offers, Register.BRIEFED,
                                         NO_LINK)]) \
            .then(all_of(
                _the_outcomes_were([Outcome.NOT_NOW, Outcome.SAID]),
                _the_messages_in(slack, A_MEMBER, count=1),
                the_gaps_written_down_are(conn, an_incident_id,
                                          [(A_CHANNEL_GONE, CHANNEL_NOT_FOUND)]),
                one_record_was_logged(caplog, LOGGED_BY, logging.ERROR,
                                      "synopsis will never be sent",
                                      values={ARGUS_INCIDENT_ID: an_incident_id,
                                              "channel": A_CHANNEL_GONE,
                                              "refusal": CHANNEL_NOT_FOUND})
            ))


@pytest.mark.component
def test_a_synopsis_nobody_can_read_never_lands_and_is_written_down(
        slack: str, a_clean_database: None, caplog: pytest.LogCaptureFixture) -> None:
    # Raised instead, every start of the relay would end at this line, and no
    # incident's line behind it would be said again.
    with connect_from_env() as conn:
        an_incident_id = an_incident_with_a_synopsis(conn)

        Scenario() \
            .given(
                a_destination := _a_briefing_pointed_at(slack, sent_to=A_MEMBER,
                                                        argus_at=DONT_CARE_ARGUS_AT),
                calling(lambda: _its_synopsis_rewritten(conn, an_incident_id,
                                                        "cost_by_title = '{}'"))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_synopsis_written_for(an_incident_id)),
                                        Register.BRIEFED, NO_LINK)) \
            .then(all_of(
                _it_will_never_land(),
                _slack_holds_nothing(slack),
                _that_failure_says(conn, an_incident_id,
                                   refusal=SYNOPSIS_UNREADABLE,
                                   channel=A_MEMBER,
                                   about=_the_synopsis_written_for(an_incident_id).kind),
                one_record_was_logged(caplog, LOGGED_BY, logging.ERROR,
                                      "synopsis will never be sent: it cannot be read")
            ))


@pytest.mark.component
def test_a_synopsis_a_newer_release_wrote_is_waited_for(
        slack: str, a_clean_database: None, caplog: pytest.LogCaptureFixture) -> None:
    # The release that knows its shape will send it, as it will say an event
    # this one cannot read.
    with connect_from_env() as conn:
        an_incident_id = an_incident_with_a_synopsis(conn)
        a_line, its_offers = _told(_the_synopsis_written_for(an_incident_id))

        Scenario() \
            .given(
                a_destination := _a_briefing_pointed_at(slack, sent_to=A_MEMBER,
                                                        argus_at=DONT_CARE_ARGUS_AT),
                calling(lambda: _its_synopsis_rewritten(
                    conn, an_incident_id,
                    f"shape = {RECORD_SHAPES.current(EXECUTIVE_SYNOPSIS) + 1}"))
            ) \
            .when(lambda: [a_destination(an_incident_id, a_line, its_offers,
                                         Register.BRIEFED, NO_LINK)]) \
            .then(all_of(
                _the_outcomes_were([Outcome.NOT_NOW]),
                _slack_holds_nothing(slack),
                one_record_was_logged(caplog, LOGGED_BY, logging.ERROR,
                                      "synopsis waiting: it was written by a newer release")
            ))


def _its_synopsis_rewritten(conn: psycopg.Connection,
                            incident_id: str,
                            assignment: str) -> None:
    """The incident's synopsis with one column set by hand, and committed -
    standing in for a row a newer release or a step gone wrong left behind."""
    conn.execute(f"UPDATE executive_synopsis SET {assignment} WHERE incident_id = %s",
                 (incident_id,))
    conn.commit()


def _told(event: IncidentEvent) -> tuple[NarrationLine, OfferFacts]:
    """An event as the relay hands it to a destination: its line, and what it
    does to the thread's offers."""
    return a_narration_line(event), the_offers_in(event)


def _a_destination_pointed_at(base_url: str, channel: str = A_WAR_ROOM) -> Destination:
    return a_chat_destination(connect_from_env, channel=channel, chat=_slack_at(base_url))


def _a_briefing_pointed_at(base_url: str, sent_to: str, argus_at: str) -> Destination:
    return a_briefing(connect_from_env, sent_to=sent_to, chat=_slack_at(base_url),
                      argus_at=argus_at)


def _the_synopsis_written_for(incident_id: str) -> IncidentEvent:
    return ExecutiveSynopsisWritten(incident_id=incident_id)


def _the_onset_of(incident_id: str) -> IncidentEvent:
    return OnsetDetected(incident_id=incident_id, onset=to_iso(DONT_CARE_ONSET))


def _the_action_on(incident_id: str) -> IncidentEvent:
    return ActionTaken(
        incident_id=incident_id,
        hypothesis_id=None,
        action_type=REVERT_FEATURE_FLAG,
        subject=SOME_FLAG,
        enabled=False
    )


def _the_offer_on(incident_id: str) -> IncidentEvent:
    return ResolutionOffered(
        incident_id=incident_id,
        message=a_chat_message(THE_CHAT_PLATFORM, A_WAR_ROOM, SOME_PERSONS_MESSAGE),
        person_id=DONT_CARE_PERSON_ID,
        person_name=SOME_PERSON_NAME,
        said=DONT_CARE_SAID
    )


def _resolved_by(incident_id: str,
                 by: str,
                 through: ReportChannel,
                 platform: str) -> IncidentEvent:
    return StatusChanged(incident_id=incident_id,
                         to_status=IncidentStatus.RESOLVED,
                         reported=Report(by=by, channel=through, platform=platform))


def _a_move_of(incident_id: str, to: IncidentStatus) -> IncidentEvent:
    return StatusChanged(incident_id=incident_id, to_status=to)


def _the_withdrawal_offer_on(incident_id: str) -> IncidentEvent:
    """An offer to stand down, about a different message than `_the_offer_on`'s,
    so that an incident can hold both."""
    return WithdrawalOffered(
        incident_id=incident_id,
        message=a_chat_message(THE_CHAT_PLATFORM, A_WAR_ROOM, ANOTHER_PERSONS_MESSAGE),
        person_id=DONT_CARE_OTHER_PERSON_ID,
        person_name=DONT_CARE_OTHER_PERSON_NAME,
        said=DONT_CARE_OTHER_SAID
    )


def _the_offer_expiring_on(incident_id: str) -> IncidentEvent:
    return OfferExpired(
        incident_id=incident_id,
        message=a_chat_message(THE_CHAT_PLATFORM, A_WAR_ROOM, SOME_PERSONS_MESSAGE)
    )


def _an_offer_slack_no_longer_holds(conn: psycopg.Connection, incident_id: str) -> None:
    """An offer the incident remembers, for a message Slack never posted."""
    references.add(conn, incident_id,
                   [a_chat_resolution_offer(THE_CHAT_PLATFORM, A_WAR_ROOM,
                                            A_MESSAGE_NEVER_POSTED)])
    conn.commit()


def _the_incident_ending(incident_id: str) -> IncidentEvent:
    return StatusChanged(incident_id=incident_id, to_status=IncidentStatus.RESOLVED)


def _the_write_up_of(incident_id: str) -> IncidentEvent:
    return PostmortemWritten(
        incident_id=incident_id,
        cause_in_plain_words=DONT_CARE_CAUSE,
        executive_summary=DONT_CARE_SUMMARY,
        engineer_minutes=DONT_CARE_ENGINEER_MINUTES
    )


def _no_fix_found_on(incident_id: str, explanation: str) -> IncidentEvent:
    return FixAttempted(incident_id=incident_id,
                        outcome=FixOutcome.NOT_WARRANTED,
                        detail=DONT_CARE_DETAIL,
                        explanation=explanation)


def _a_fix_proposed_on(incident_id: str, pull_request: OpenedPullRequest) -> IncidentEvent:
    """A fix proposed as `pull_request`."""
    return FixAttempted(incident_id=incident_id,
                        outcome=FixOutcome.PROPOSED,
                        pull_request=pull_request,
                        detail=DONT_CARE_DETAIL)


def _the_setting_moving(quoted: Callable[[str], str]) -> str:
    """The setting going from one value to the other, each name quoted by
    `quoted`."""
    return (f"{quoted(SOME_SETTING)} went from {quoted(SOME_OLD_VALUE)} "
            f"to {quoted(SOME_NEW_VALUE)}")


def _a_postmortem_quoting_names_on(incident_id: str) -> IncidentEvent:
    """A write-up whose cause - the part its line marks - quotes names."""
    some_cause = _the_setting_moving(lambda name: f"[{name}]")
    return PostmortemWritten(incident_id=incident_id,
                             executive_summary=some_cause,
                             cause_in_plain_words=some_cause)


def _the_commit_address(revision: str) -> str:
    """Where `revision` opens, in the repository the service's source is kept in."""
    return f"{SOME_REPOSITORY_ADDRESS}/commit/{revision}"


def _a_deploy_read_on(incident_id: str, revision: str) -> IncidentEvent:
    """A deploy of `revision` read, which can be opened where its repository is."""
    return ChangesRetrieved(
        incident_id=incident_id,
        window_start=to_iso(DONT_CARE_MOMENT),
        window_end=to_iso(DONT_CARE_MOMENT + timedelta(minutes=5)),
        changes=[ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at=to_iso(DONT_CARE_MOMENT),
                             reference=revision, summary=DONT_CARE_PROSE,
                             revision_source=RevisionSource(
                                 repository=SOME_REPOSITORY,
                                 repository_address=SOME_REPOSITORY_ADDRESS,
                                 revision_address=_the_commit_address(revision)))])


def _a_postmortem_naming_on(incident_id: str, revision: str) -> IncidentEvent:
    """A write-up whose cause - the part its line marks - names `revision`."""
    some_cause = f"[{revision}] {SOME_CONSEQUENCE}"
    return PostmortemWritten(incident_id=incident_id,
                             executive_summary=some_cause,
                             cause_in_plain_words=some_cause)


def _a_candidate_formed_on(incident_id: str,
                           summary: str,
                           rank: int = 1,
                           number: int = 1) -> IncidentEvent:
    return HypothesisFormed(incident_id=incident_id, hypothesis_id=new_id(), summary=summary,
                            failure_mode=None, confidence=None, subject=None, rank=rank,
                            number=number)


def _slack_will_refuse(base_url: str) -> None:
    """Queues the refusal the next post is met with."""
    httpx2.post(f"{base_url}/double-control/seed",
                json={"error": CHANNEL_NOT_FOUND}).raise_for_status()


def _it_landed() -> Assertion[Outcome]:
    def assertion(outcome: Outcome) -> bool:
        if outcome is not Outcome.SAID:
            raise AssertionError(
                f"Expected the line to have landed, it reported [{outcome}]."
            )

        return True

    return assertion


def _it_will_never_land() -> Assertion[Outcome]:
    """A refusal about the message itself, which the next pass would meet too.

    The relay reads this as "pass over it": the line is lost and said so on the
    timeline, and holding the place for it would lose every line behind it too.
    """
    def assertion(outcome: Outcome) -> bool:
        if outcome is not Outcome.NEVER:
            raise AssertionError(
                f"Expected the line never to land, it reported [{outcome}]."
            )

        return True

    return assertion


def _the_outcomes_were(expected: list[Outcome]) -> Assertion[list[Outcome]]:
    def assertion(outcomes: list[Outcome]) -> bool:
        if outcomes != expected:
            raise AssertionError(f"Expected the passes to report {expected}, got {outcomes}.")

        return True

    return assertion


def _slack_holds_one_message(base_url: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        held = messages_posted_to(base_url)
        if len(held) != 1:
            raise AssertionError(f"Expected one message in Slack, got {len(held)}: {held}")

        return True

    return assertion


def _slack_holds_nothing(base_url: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        held = messages_posted_to(base_url)
        if held:
            raise AssertionError(f"Expected nothing said, Slack holds {held}")

        return True

    return assertion


def _that_message_went_to(base_url: str, channel: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        addressed = [message["channel"] for message in messages_posted_to(base_url)]
        if addressed != [channel]:
            raise AssertionError(f"Expected it addressed to [{channel}], got {addressed}")

        return True

    return assertion


def _that_message_was_not_a_reply(base_url: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        held = messages_posted_to(base_url)
        replied_to = [message["thread_ts"] for message in held]
        if any(replied_to):
            raise AssertionError(
                f"Expected a message to the channel itself, it replied to {replied_to}"
            )

        return True

    return assertion


def _the_last_message_replied_to_the_first(base_url: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        held = messages_posted_to(base_url)
        if len(held) != 2:
            raise AssertionError(f"Expected two messages in Slack, got {len(held)}: {held}")

        if held[-1]["thread_ts"] != held[0]["ts"]:
            raise AssertionError(
                f"Expected a reply in thread [{held[0]['ts']}], it replied to "
                f"[{held[-1]['thread_ts']}]."
            )

        if held[-1]["channel"] != held[0]["channel"]:
            raise AssertionError(
                f"Expected the reply in [{held[0]['channel']}], it went to "
                f"[{held[-1]['channel']}]."
            )

        return True

    return assertion


def _the_last_message_carries_one_button(base_url: str,
                                         action_id: str,
                                         value: str) -> Assertion[Any]:
    """One button, in an actions block, naming the action and the message it
    answers.

    Read out of the blocks the way Slack lays them out, rather than by looking
    for the action anywhere in the message: a button outside an actions block
    is one Slack refuses to draw, and a test finding it anyway would pass on a
    message nobody could press.
    """
    def assertion(_: Any) -> bool:
        blocks = messages_posted_to(base_url)[-1]["blocks"]
        buttons = [element
                   for block in blocks if block[BLOCK_TYPE] == ACTIONS_BLOCK
                   for element in block[ELEMENTS] if element[BLOCK_TYPE] == BUTTON_ELEMENT]
        if len(buttons) != 1:
            raise AssertionError(f"Expected one button, got {len(buttons)} in {blocks}.")

        pressed_as = (buttons[0].get(ACTION_ID), buttons[0].get(VALUE))
        if pressed_as != (action_id, value):
            raise AssertionError(
                f"Expected a button for [{action_id}] on [{value}], got "
                f"[{pressed_as[0]}] on [{pressed_as[1]}]."
            )

        return True

    return assertion


def _that_message_names(base_url: str, who: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        said = messages_posted_to(base_url)[-1]["text"]
        if who not in said:
            raise AssertionError(f"Expected [{who}] named in [{said}].")

        return True

    return assertion


def _that_message_says(base_url: str, words: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        said = messages_posted_to(base_url)[-1]["text"]
        if words not in said:
            raise AssertionError(f"Expected [{words}] said in [{said}].")

        return True

    return assertion


def _that_message_marks(base_url: str, word: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        said = messages_posted_to(base_url)[-1]["text"]
        if f"*{word}*" not in said:
            raise AssertionError(f"Expected [*{word}*] marked in [{said}].")

        return True

    return assertion


def _that_message_opens_with(base_url: str, words: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        said = messages_posted_to(base_url)[-1]["text"]
        if not said.startswith(words):
            raise AssertionError(f"Expected [{said}] to open with [{words}].")

        return True

    return assertion


def _that_message_does_not_say(base_url: str, words: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        said = messages_posted_to(base_url)[-1]["text"]
        if words in said:
            raise AssertionError(f"Expected nothing of [{words}] said in [{said}].")

        return True

    return assertion


def _that_message_says_once(base_url: str, words: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        said = messages_posted_to(base_url)[-1]["text"]
        times = said.count(words)
        if times != 1:
            raise AssertionError(f"Expected [{words}] said once, it was said {times} times "
                                 f"in [{said}].")

        return True

    return assertion


def _it_is_the_thread_slack_opened(base_url: str) -> Assertion[str | None]:
    def assertion(remembered: str | None) -> bool:
        held = messages_posted_to(base_url)
        if not held:
            raise AssertionError("Expected a message in Slack to compare the thread against.")

        if remembered != held[0]["ts"]:
            raise AssertionError(
                f"Expected the incident to be in thread [{held[0]['ts']}], "
                f"it is in [{remembered}]."
            )

        return True

    return assertion


def _the_incident_now_has_a_thread(conn: psycopg.Connection,
                                   incident_id: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if _the_thread_in(conn, incident_id, A_WAR_ROOM) is None:
            raise AssertionError(
                "Expected the message that went to the channel to become the "
                "incident's thread, it was not remembered."
            )

        return True

    return assertion


def _the_incident_has_no_thread(conn: psycopg.Connection,
                                incident_id: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        remembered = _the_thread_in(conn, incident_id, A_WAR_ROOM)
        if remembered is not None:
            raise AssertionError(
                f"Expected no thread for a message nobody received, got [{remembered}]."
            )

        return True

    return assertion


def _the_offers_remembered_are_the_ones_slack_holds(
        conn: psycopg.Connection,
        incident_id: str,
        base_url: str,
        an_offer: OfferPlace = a_chat_resolution_offer) -> Assertion[Any]:
    """Every offer of `an_offer`'s kind the incident remembers, against every
    message Slack holds.

    Compared whole rather than counted, because the claim is that the offer can
    be found again: a reference to the wrong message is one the ending would
    rewrite, and that message is somebody else's line.
    """
    def assertion(_: Any) -> bool:
        held = [an_offer(THE_CHAT_PLATFORM, message["channel"], message["ts"])
                for message in messages_posted_to(base_url)]
        kind = held[0].kind if held else "nothing posted"
        remembered = references.get_values_for(conn, incident_id, kind)
        if remembered != [offer.value for offer in held]:
            raise AssertionError(
                f"Expected the offers {held} remembered, got {remembered}."
            )

        return True

    return assertion


def _no_offer_is_remembered(conn: psycopg.Connection,
                            incident_id: str,
                            kind: str = CHAT_RESOLUTION_OFFER) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        remembered = references.get_values_for(conn, incident_id, kind)
        if remembered:
            raise AssertionError(f"Expected no offer remembered as [{kind}], got {remembered}.")

        return True

    return assertion


def _the_offer_now_says(base_url: str, *words: str, at: int = 1) -> Assertion[Any]:
    """The offer - by default the second message, after the one that opened
    the thread - rewritten to name how the incident ended, with nothing left to
    press."""
    def assertion(_: Any) -> bool:
        offer = messages_posted_to(base_url)[at]
        if not offer["updated"] or offer["blocks"]:
            raise AssertionError(
                f"Expected the offer rewritten with no blocks, it reads {offer}."
            )

        missing = [word for word in words if word not in offer["text"]]
        if missing:
            raise AssertionError(f"Expected {missing} in [{offer['text']}].")

        return True

    return assertion


def _the_offer_still_asks(base_url: str, at: int = 1) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        offer = messages_posted_to(base_url)[at]
        if offer["updated"] or not offer["blocks"]:
            raise AssertionError(
                f"Expected the offer as it was posted, button and all, it reads {offer}."
            )

        return True

    return assertion


def _the_last_message_s_button_says(base_url: str, label: str) -> Assertion[Any]:
    """What the one button reads, which is the only place in an offer that
    says which ending a press brings about."""
    def assertion(_: Any) -> bool:
        blocks = messages_posted_to(base_url)[-1]["blocks"]
        labels = [element[TEXT_FIELD][TEXT_FIELD]
                  for block in blocks if block[BLOCK_TYPE] == ACTIONS_BLOCK
                  for element in block[ELEMENTS] if element[BLOCK_TYPE] == BUTTON_ELEMENT]
        if labels != [label]:
            raise AssertionError(f"Expected one button reading [{label}], got {labels}.")

        return True

    return assertion


def _the_thread_in(conn: psycopg.Connection, incident_id: str, channel: str) -> str | None:
    """The thread the incident is told in in this channel, as Slack named its
    first message, or `None`."""
    for value in references.get_values_for(conn, incident_id, CHAT_THREAD):
        in_channel, message = the_place_of(value)

        if in_channel == channel:
            return message

    return None


def _the_failures_on(conn: psycopg.Connection,
                     incident_id: str) -> list[CommunicationFailed]:
    """Every line this incident's timeline says could not be said."""
    return [written for written in events.get_by_incident(conn, incident_id)
            if isinstance(written, CommunicationFailed)]


def _that_failure_says(conn: psycopg.Connection,
                       incident_id: str,
                       refusal: str,
                       channel: str,
                       about: str) -> Assertion[Any]:
    """The gap explained: which line was lost, where it was going, and why.

    All three together, because each alone leaves the reader guessing. Without
    the channel nobody knows which destination went quiet, without the refusal
    nobody knows whether to fix the token or the channel, and without the line
    it was about the timeline says only that something went unsaid.
    """
    def assertion(_: Any) -> bool:
        written = _the_failures_on(conn, incident_id)
        if not written:
            raise AssertionError("Expected a failure on the timeline, there is none.")

        said = written[0]
        if (said.refusal, said.channel, said.about_kind) != (refusal, channel, about):
            raise AssertionError(
                f"Expected [{refusal}] in [{channel}] about [{about}], got "
                f"[{said.refusal}] in [{said.channel}] about [{said.about_kind}]."
            )

        return True

    return assertion


def _the_messages_in(base_url: str, channel: str, count: int) -> Assertion[Any]:
    """How many messages one channel is holding, and only that channel.

    Counted per channel rather than in total, because the claim is about where
    lines went: two messages in the right place and two in the wrong one add
    up to the same total as four correct ones.
    """
    def assertion(_: Any) -> bool:
        held = [
            message for message in messages_posted_to(base_url)
            if message["channel"] == channel
        ]
        if len(held) != count:
            raise AssertionError(
                f"Expected {count} message(s) in [{channel}], got {len(held)}: {held}"
            )

        return True

    return assertion


def _the_only_message_in(base_url: str, channel: str, mentions: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        held = [
            message for message in messages_posted_to(base_url)
            if message["channel"] == channel
        ]
        if len(held) != 1:
            raise AssertionError(
                f"Expected one message in [{channel}] to read, got {len(held)}."
            )

        if mentions not in held[0]["text"]:
            raise AssertionError(
                f"Expected it to mention [{mentions}], it said [{held[0]['text']}]."
            )

        return True

    return assertion


def _slack_at(base_url: str) -> Slack:
    """The chat platform's adapter, aimed at `base_url` as the relay's process
    would aim it.

    A token because a workspace without one builds no platform, and an empty
    signing secret because nothing here reads a delivery.
    """
    return Slack(
        as_handed(SlackSettings)(slack_bot_token=DONT_CARE_TOKEN, slack_base_url=base_url),
        signing_secret=DONT_CARE_SIGNING_SECRET,
        client_of=WebClient,
        clock=utc_now
    )
