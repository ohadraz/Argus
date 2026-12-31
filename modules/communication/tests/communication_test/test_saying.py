"""How a register becomes a message: the channel, or a reply in the thread.

The policy says how loudly a line is said and this is the only module that
knows what loudly means in a chat - a message in the channel reaches everyone,
a reply reaches whoever is following that thread. Nothing above here has an
opinion about threads, and nothing below here has one about what is worth
interrupting a person with.

The chat platform and the incident record are stood in for: how a platform spells a
marked word, a link or a button is `chat_platform`'s and tested there, and what
the record holds of an incident once a line was said is asked of a real one in
`component/test_saying.py`. What is asserted here is what each is asked for:
where a line is posted, what it says, and what is kept of it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from unittest.mock import Mock, call, create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of, one_record_was_logged
from chat_platform import ChatPlatformWrites, Line, Link, Offer, Posted
from communication import SayingRecord
from communication.offers import OfferFacts, the_offers_in
from communication.policy import Register
from communication.relaying import Destination, Outcome
from communication.saying import a_briefing, a_chat_destination, a_destination_per_register
from conversation_contract import Report, ReportChannel
from core import new_id, to_iso
from core.models import (
    CHAT_RESOLUTION_OFFER,
    CHAT_THREAD,
    CHAT_WITHDRAWAL_OFFER,
    IncidentStatus,
    Reference,
    a_chat_briefing,
    a_chat_message,
    a_chat_thread,
)
from core.telemetry import ARGUS_INCIDENT_ID
from fix_contract import FixOutcome, OpenedPullRequest
from incident_events import (
    ActionTaken,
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
from mitigation_contract import REVERT_FEATURE_FLAG
from narration import NarrationLine, a_narration_line

# The chat platform's name, as its adapter gives it - what the incident's
# references are filed under.
THE_CHAT_PLATFORM = "some-chat-platform"
# The on-call platform's name, as its adapter gives it.
THE_ON_CALL_PLATFORM = "PagerDuty"

SOME_INCIDENT = new_id()

A_WAR_ROOM = "C-war-room"

# Where write-ups are kept, which a team may well configure to be the war room
# itself. Separate here because two channels is the case that can go wrong.
AN_ARCHIVE = "C-postmortems"

# Who an executive synopsis is sent to: a member, as a direct message, and a
# channel. The platform takes either as somewhere to post.
A_MEMBER = "U-some-member"
A_BOARD_CHANNEL = "C-board"

# An id the platform refuses to post to - a channel the app was never invited to.
A_CHANNEL_GONE = "C-gone"

# Where Argus answers, as somebody outside it would reach it.
ARGUS_AT = "http://argus.example"

# What a line with no page of its own is handed over with, as the relay hands
# over every line.
NO_LINK = None

# The messages an incident is known by before a line is said.
SOME_THREAD = "1788999990.000001"
AN_OFFER_TO_RESOLVE = "1788999991.000001"
AN_OFFER_TO_WITHDRAW = "1788999992.000001"

# What the platform calls the message it takes.
SOME_NEW_MESSAGE = "1789000000.000001"

# What the platform answers: a message taken, one refused for good, and one it
# asks to be sent later.
TAKEN = Posted(message=SOME_NEW_MESSAGE)
SOME_REFUSAL = "channel_not_found"
REFUSED = Posted(message=None, refusal=SOME_REFUSAL)
DONT_CARE_REFUSAL = "rate_limited"
TOLD_TO_WAIT = Posted(message=None, refusal=DONT_CARE_REFUSAL, worth_another_go=True)

# The message a person wrote in the war room's thread - what an offer is about,
# and what its button has to carry back.
SOME_PERSONS_MESSAGE = a_chat_message(THE_CHAT_PLATFORM, A_WAR_ROOM, "1788999999.000001")
SOME_PERSON_NAME = "some person"

# What the incident's lines are about, where a message has to name it.
SOME_FLAG = "monthly-spend-feature"

# The fix Code-Fix proposed.
DONT_CARE_BRANCH = "argus/fix-abc"
SOME_PULL_REQUEST_NUMBER = 7
A_PULL_REQUEST = OpenedPullRequest(
    number=SOME_PULL_REQUEST_NUMBER,
    url=f"https://github.invalid/acme/shop/pull/{SOME_PULL_REQUEST_NUMBER}",
    branch=DONT_CARE_BRANCH)

# The words the line for a written postmortem says it with.
WROTE_THE_POSTMORTEM = "Wrote the postmortem"

# The logger a line that could not be said, or changed, is logged by.
LOGGED_BY = "communication.saying"

# Nothing these tests assert reads any of these.
DONT_CARE_ONSET = datetime(2026, 8, 30, 10, 3, tzinfo=UTC)
DONT_CARE_DETAIL = "dont care what the node said"
DONT_CARE_CAUSE = "A month with no purchases broke the account pages."
DONT_CARE_SUMMARY = f"Account pages failed for a third of shoppers. {DONT_CARE_CAUSE}"
DONT_CARE_PERSON_ID = "some-person-id"
DONT_CARE_SAID = "rolled the flag back by hand, we're fine"
DONT_CARE_OVERVIEW = "dont care what the overview says"
DONT_CARE_ARGUS_AT = ""
DONT_CARE_FILED_IN = ""
DONT_CARE_BRIEFED_TO = ""

# The messages an incident is known by, by their kind and where each is.
type Known = dict[tuple[str, str], list[str]]

# An incident told in a thread of the war room, and one that holds an offer of
# each kind in it.
IN_ITS_THREAD: Known = {(CHAT_THREAD, A_WAR_ROOM): [SOME_THREAD]}
WITH_AN_OFFER_OF_EACH_KIND: Known = {
    **IN_ITS_THREAD,
    (CHAT_RESOLUTION_OFFER, A_WAR_ROOM): [AN_OFFER_TO_RESOLVE],
    (CHAT_WITHDRAWAL_OFFER, A_WAR_ROOM): [AN_OFFER_TO_WITHDRAW]
}
WITH_AN_OFFER_TO_RESOLVE: Known = {
    **IN_ITS_THREAD,
    (CHAT_RESOLUTION_OFFER, A_WAR_ROOM): [AN_OFFER_TO_RESOLVE]
}


@pytest.mark.unit
def test_an_announced_line_is_posted_to_the_channel() -> None:
    # Addressed to everyone, including whoever is not following this incident.
    # A reply would reach only the people who already know.
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_war_room(chat, _a_record(IN_ITS_THREAD))) \
        .when(lambda: _said_to(a_destination, _the_incident_ending(), Register.ANNOUNCED)) \
        .then(all_of(
            _it_answered(Outcome.SAID),
            _these_were_posted(chat, [(A_WAR_ROOM, None)])
        ))


@pytest.mark.unit
def test_a_followed_line_is_a_reply_in_the_incident_s_own_thread() -> None:
    # The body of an incident, kept out of everybody's way: following it is a
    # choice made once, rather than an interruption taken per line.
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_war_room(chat, _a_record(IN_ITS_THREAD))) \
        .when(lambda: _said_to(a_destination, _the_action(), Register.FOLLOWED)) \
        .then(all_of(
            _it_answered(Outcome.SAID),
            _these_were_posted(chat, [(A_WAR_ROOM, SOME_THREAD)])
        ))


@pytest.mark.unit
def test_a_followed_line_with_no_thread_yet_goes_to_the_channel() -> None:
    # The opening message failed, or this relay arrived mid-incident. A line in
    # the wrong shape is worth more than silence about an incident being
    # worked, so it goes to the channel - and becomes the thread the rest of
    # the incident joins.
    chat = _a_chat()
    record = _a_record()

    Scenario() \
        .given(a_destination := _the_war_room(chat, record)) \
        .when(lambda: _said_to(a_destination, _the_action(), Register.FOLLOWED)) \
        .then(all_of(
            _it_answered(Outcome.SAID),
            _these_were_posted(chat, [(A_WAR_ROOM, None)]),
            _the_incident_is_now_known_by(
                record, [a_chat_thread(THE_CHAT_PLATFORM, A_WAR_ROOM, SOME_NEW_MESSAGE)])
        ))


@pytest.mark.unit
def test_a_line_names_who_did_it_and_marks_the_word_the_dashboard_marks() -> None:
    # The same account the page shows. `who` is on the line because "what did
    # Argus do" is really "which of its agents did what", and the marked word is
    # the flag, the status, the verdict - the one thing somebody scanning a
    # channel needs to find without reading.
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_war_room(chat, _a_record())) \
        .when(lambda: _said_to(a_destination, _the_action(), Register.FOLLOWED)) \
        .then(all_of(
            _the_line_is_said_by(chat, "Mitigator"),
            _the_line_marks(chat, SOME_FLAG)
        ))


@pytest.mark.unit
def test_what_code_fix_said_of_the_code_is_said_under_its_line() -> None:
    # Somebody following the thread is owed what somebody on the page reads:
    # no code-level fix here, and what Code-Fix says would have to change.
    some_explanation = "scrape.yaml would have to name the port http-metrics"
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_war_room(chat, _a_record())) \
        .when(lambda: _said_to(
            a_destination,
            FixAttempted(incident_id=SOME_INCIDENT, outcome=FixOutcome.NOT_WARRANTED,
                         detail=DONT_CARE_DETAIL, explanation=some_explanation),
            Register.FOLLOWED)) \
        .then(_the_aside_is(chat, some_explanation))


@pytest.mark.unit
def test_an_answer_written_in_markdown_is_handed_over_as_markdown() -> None:
    # The model answers in Markdown, and `**` in a chat is two stars. Which
    # markup it is said in is the platform's, once it is told what this one is.
    some_answer = "**Investigation (14:15)**\n- Reverted the flag"
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_war_room(chat, _a_record())) \
        .when(lambda: _said_to(
            a_destination,
            QuestionAnswered(incident_id=SOME_INCIDENT, message=SOME_PERSONS_MESSAGE,
                             answer=some_answer),
            Register.FOLLOWED)) \
        .then(all_of(
            _the_line_marks(chat, some_answer),
            _the_marked_part_is_markdown(chat)
        ))


@pytest.mark.unit
def test_a_name_the_walk_quoted_is_said_as_code() -> None:
    # The brackets mark a name off for a model reading the record, and a reader
    # of the channel needs it marked off too - in the marked word as well.
    some_setting, some_old_value, some_new_value = "categoriser.model", "v1", "v2"
    some_cause = f"[{some_setting}] went from [{some_old_value}] to [{some_new_value}]"
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_war_room(chat, _a_record())) \
        .when(lambda: _said_to(
            a_destination,
            PostmortemWritten(incident_id=SOME_INCIDENT, executive_summary=some_cause,
                              cause_in_plain_words=some_cause),
            Register.ANNOUNCED)) \
        .then(_the_line_marks(
            chat, f"`{some_setting}` went from `{some_old_value}` to `{some_new_value}`"))


@pytest.mark.unit
def test_a_proposed_fix_is_said_by_its_name_and_opens_the_pull_request() -> None:
    # An address is a name for a browser. Said by the name Argus gives the pull
    # request everywhere it mentions it, and leading there.
    its_name = f"PR #{A_PULL_REQUEST.number}"
    chat = _a_chat()

    Scenario() \
        .given(
            a_proposal := _a_fix_proposed(),
            a_destination := _the_war_room(chat, _a_record(account=[a_proposal]))
        ) \
        .when(lambda: _said_to(a_destination, a_proposal, Register.ANNOUNCED)) \
        .then(all_of(
            _the_line_marks(chat, its_name),
            _the_line_leads(chat, {its_name: A_PULL_REQUEST.url})
        ))


@pytest.mark.unit
def test_the_escalation_a_proposed_fix_left_says_it_by_its_name_too() -> None:
    # The line moving the incident to escalated names the pull request it is
    # waiting on, and says it as the proposal's own line does.
    its_name = f"PR #{A_PULL_REQUEST.number}"
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_war_room(chat, _a_record(account=[_a_fix_proposed()]))) \
        .when(lambda: _said_to(
            a_destination,
            StatusChanged(incident_id=SOME_INCIDENT, to_status=IncidentStatus.ESCALATED,
                          detail=f"a draft pull request is open at {A_PULL_REQUEST.url}",
                          reported=None),
            Register.ANNOUNCED)) \
        .then(all_of(
            _the_line_says(chat, f"open at {its_name}"),
            _the_line_leads(chat, {its_name: A_PULL_REQUEST.url})
        ))


@pytest.mark.unit
def test_a_candidate_formed_is_said_by_its_number_with_what_it_is() -> None:
    # Said each on its own message, "Formed 1 candidate cause, best first:" twice
    # read as two lists of one. By its number as the walk page shows it instead,
    # and never by its rank: rank restarts each round, so a second round's first
    # would be said as the first round's - where the number counts on, as the
    # postmortem's C labels do. This one is a second round's first.
    some_summary = "the scrape still selects the port by its old name"
    its_rank = 1
    candidates_formed_before = 2
    its_number = its_rank + candidates_formed_before
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_war_room(chat, _a_record())) \
        .when(lambda: _said_to(
            a_destination,
            HypothesisFormed(incident_id=SOME_INCIDENT, hypothesis_id=new_id(),
                             summary=some_summary, failure_mode=None, confidence=None,
                             subject=None, rank=its_rank, number=its_number),
            Register.FOLLOWED)) \
        .then(_the_line_says(chat, f"Formed candidate cause #{its_number}: {some_summary}"))


@pytest.mark.unit
def test_a_flag_moved_says_from_what_to_what() -> None:
    # The page shows the move as two states, one struck through; a message has
    # only the sentence, which ended on "moved" with nowhere it moved to.
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_war_room(chat, _a_record())) \
        .when(lambda: _said_to(a_destination, _the_action(), Register.FOLLOWED)) \
        .then(all_of(
            _the_line_says(chat, "moved from ON to OFF"),
            _what_follows_the_marked_word_says(chat, "moved from ON to OFF")
        ))


@pytest.mark.unit
def test_an_offer_is_a_reply_whose_button_answers_the_person_s_own_message() -> None:
    # The one line a person answers with a press. The button names the message
    # it is about, because a press is matched to its offer by that message -
    # and only whoever wrote it may confirm. In the thread, beside the message
    # it answers, rather than in the channel where nobody wrote anything.
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_war_room(chat, _a_record(IN_ITS_THREAD))) \
        .when(lambda: _said_to(a_destination, _an_offer_to_resolve(), Register.FOLLOWED)) \
        .then(all_of(
            _it_answered(Outcome.SAID),
            _these_were_posted(chat, [(A_WAR_ROOM, SOME_THREAD)]),
            _its_button_answers(chat, SOME_PERSONS_MESSAGE)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("offered", "label"), [
    (ResolutionOffered, "Mark resolved"),
    (WithdrawalOffered, "Stand Argus down")
], ids=["resolution", "withdrawal"])
def test_an_offer_s_button_says_what_pressing_it_does(
        offered: type[ResolutionOffered] | type[WithdrawalOffered], label: str) -> None:
    # The one button looks the same to the platform whatever it confirms, so
    # its words are the only place a person reads which ending they are about
    # to bring about - and standing Argus down puts back what it changed.
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_war_room(chat, _a_record())) \
        .when(lambda: _said_to(a_destination, _an_offer_of(offered), Register.FOLLOWED)) \
        .then(_its_button_says(chat, label))


@pytest.mark.unit
def test_a_line_that_offers_nothing_is_not_remembered_as_an_offer() -> None:
    # Only a message with a button has a button to retire. Every other line
    # remembered as an offer would be one more message rewritten when the
    # incident ends - the account of it, overwritten by its ending.
    record = _a_record(IN_ITS_THREAD)

    Scenario() \
        .given(a_destination := _the_war_room(_a_chat(), record)) \
        .when(lambda: _said_to(a_destination, _the_action(), Register.FOLLOWED)) \
        .then(_the_incident_is_now_known_by(record, []))


@pytest.mark.unit
def test_an_offer_the_platform_refused_leaves_no_offer_to_retire() -> None:
    # Refused for good, so there is no message to come back to. Remembering one
    # would send the ending looking for a button nobody was ever shown.
    record = _a_record()

    Scenario() \
        .given(a_destination := _the_war_room(_a_chat(posting=[REFUSED]), record)) \
        .when(lambda: _said_to(a_destination, _an_offer_to_resolve(), Register.FOLLOWED)) \
        .then(all_of(
            _it_answered(Outcome.NEVER),
            _the_incident_is_now_known_by(record, [])
        ))


@pytest.mark.unit
def test_a_move_that_still_takes_a_resolution_leaves_its_offer_and_takes_a_withdrawal_s() -> None:
    # Mitigated is as far as Argus goes and not as far as the incident goes: the
    # person who said it is fixed may still be the one who resolves it. Nobody
    # can withdraw it now - its unwind would put back the change holding the
    # service up - so that button would do nothing.
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_war_room(chat, _a_record(WITH_AN_OFFER_OF_EACH_KIND))) \
        .when(lambda: _said_to(
            a_destination,
            StatusChanged(incident_id=SOME_INCIDENT, to_status=IncidentStatus.MITIGATED,
                          reported=None),
            Register.ANNOUNCED)) \
        .then(_these_were_rewritten_to_say(chat, "MITIGATED", [AN_OFFER_TO_WITHDRAW]))


@pytest.mark.unit
def test_a_move_that_still_takes_a_resolution_leaves_the_offer_standing() -> None:
    # Taking their button away here would leave them the page and nothing else.
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_war_room(chat, _a_record(WITH_AN_OFFER_TO_RESOLVE))) \
        .when(lambda: _said_to(
            a_destination,
            StatusChanged(incident_id=SOME_INCIDENT, to_status=IncidentStatus.MITIGATED,
                          reported=None),
            Register.ANNOUNCED)) \
        .then(_nothing_was_rewritten(chat))


@pytest.mark.unit
def test_an_offer_not_confirmed_in_time_loses_its_button() -> None:
    # Argus stopped waiting and carried on, so the question is no longer being
    # asked. A button left on it would resolve an incident on an answer nobody
    # was waiting for any more - the person who still means it writes again.
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_war_room(chat, _a_record(WITH_AN_OFFER_TO_RESOLVE))) \
        .when(lambda: _said_to(a_destination, _the_offer_expiring(), Register.FOLLOWED)) \
        .then(all_of(
            _it_answered(Outcome.SAID),
            _these_were_rewritten_to_say(chat, "not confirmed in time", [AN_OFFER_TO_RESOLVE])
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("an_ending", "said"), [
    pytest.param(StatusChanged(incident_id=SOME_INCIDENT, to_status=IncidentStatus.RESOLVED,
                               reported=Report(by=SOME_PERSON_NAME,
                                               channel=ReportChannel.ON_CALL_PLATFORM,
                                               platform=THE_ON_CALL_PLATFORM)),
                 THE_ON_CALL_PLATFORM, id="resolved"),
    pytest.param(OfferExpired(incident_id=SOME_INCIDENT, message=SOME_PERSONS_MESSAGE),
                 "not confirmed in time", id="expired")
])
def test_an_ending_past_resolving_or_an_expiry_takes_the_button_off_every_offer(
        an_ending: IncidentEvent, said: str) -> None:
    # Neither ending is possible after a resolution, and an expiry is Argus
    # carrying on without either answer - so both buttons go, whichever kind.
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_war_room(chat, _a_record(WITH_AN_OFFER_OF_EACH_KIND))) \
        .when(lambda: _said_to(a_destination, an_ending, Register.FOLLOWED)) \
        .then(_these_were_rewritten_to_say(chat, said,
                                           [AN_OFFER_TO_RESOLVE, AN_OFFER_TO_WITHDRAW]))


@pytest.mark.unit
def test_an_offer_the_platform_would_not_take_the_button_off_is_written_down() -> None:
    # Somebody deleted the offer, or the workspace lost it. The incident is
    # resolved all the same - this is a line that could not be changed, not a
    # decision that failed - and the timeline says so, as it does for a line
    # that could not be said.
    an_ending = _the_incident_ending()
    record = _a_record(WITH_AN_OFFER_TO_RESOLVE)

    Scenario() \
        .given(a_destination := _the_war_room(_a_chat(rewriting=[REFUSED]), record)) \
        .when(lambda: _said_to(a_destination, an_ending, Register.ANNOUNCED)) \
        .then(all_of(
            _it_answered(Outcome.SAID),
            _these_never_arrived(record, [(A_WAR_ROOM, SOME_REFUSAL, an_ending.kind)])
        ))


@pytest.mark.unit
def test_an_offer_that_keeps_its_button_is_logged_as_a_warning(
        caplog: pytest.LogCaptureFixture) -> None:
    # A warning rather than an error: the incident is over and a press on what
    # is left changes nothing. What somebody may want to know is which channel
    # and why, since a message that still asks is a small lie in that channel.
    Scenario() \
        .given(a_destination := _the_war_room(_a_chat(rewriting=[REFUSED]),
                                              _a_record(WITH_AN_OFFER_TO_RESOLVE))) \
        .when(lambda: _said_to(a_destination, _the_incident_ending(), Register.ANNOUNCED)) \
        .then(one_record_was_logged(caplog, LOGGED_BY, logging.WARNING, "offer keeps its button",
                                    values={ARGUS_INCIDENT_ID: SOME_INCIDENT,
                                            "channel": A_WAR_ROOM,
                                            "refusal": SOME_REFUSAL}))


@pytest.mark.unit
def test_a_message_refused_for_good_is_reported_as_never_landing() -> None:
    # A channel that is not there is not there on the next pass either. The
    # relay reads this as "pass over it" - answering that it landed would count
    # a line nobody saw, and answering "not now" would stop the account here
    # for as long as the workspace stays the way it is.
    record = _a_record()

    Scenario() \
        .given(a_destination := _the_war_room(_a_chat(posting=[REFUSED]), record)) \
        .when(lambda: _said_to(a_destination, _the_onset(), Register.ANNOUNCED)) \
        .then(all_of(
            _it_answered(Outcome.NEVER),
            _the_incident_is_now_known_by(record, [])
        ))


@pytest.mark.unit
def test_a_line_refused_for_good_is_logged_as_an_error(
        caplog: pytest.LogCaptureFixture) -> None:
    # A line of the incident's account that nobody will ever read in the chat, and
    # a channel or a token somebody has to go and fix before the next one.
    Scenario() \
        .given(a_destination := _the_war_room(_a_chat(posting=[REFUSED]), _a_record())) \
        .when(lambda: _said_to(a_destination, _the_onset(), Register.ANNOUNCED)) \
        .then(one_record_was_logged(caplog, LOGGED_BY, logging.ERROR, "line will never be said",
                                    values={ARGUS_INCIDENT_ID: SOME_INCIDENT,
                                            "channel": A_WAR_ROOM,
                                            "refusal": SOME_REFUSAL}))


@pytest.mark.unit
def test_a_line_said_is_logged_with_the_incident_it_is_of(
        caplog: pytest.LogCaptureFixture) -> None:
    # For whoever turns DEBUG on to trace one conversation: several incidents' lines
    # go out of this one process, and a channel is shared by them all.
    caplog.set_level(logging.DEBUG, logger=LOGGED_BY)

    Scenario() \
        .given(a_destination := _the_war_room(_a_chat(), _a_record())) \
        .when(lambda: _said_to(a_destination, _the_onset(), Register.ANNOUNCED)) \
        .then(one_record_was_logged(caplog, LOGGED_BY, logging.DEBUG, "line said",
                                    values={ARGUS_INCIDENT_ID: SOME_INCIDENT,
                                            "channel": A_WAR_ROOM}))


@pytest.mark.unit
def test_a_filed_line_goes_to_the_archive_and_everything_else_to_the_war_room() -> None:
    # Two channels, one destination. Which one a line lands in is decided by
    # its register and nothing else - so a team that keeps its write-ups
    # somewhere of their own gets them there, and the conversation about the
    # incident is not interrupted by the record of it. No name for the archive,
    # which the war room would be told in a message of its own.
    no_name_for_the_archive = ""
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _every_register(chat, _a_record(),
                                                filed_in=no_name_for_the_archive)) \
        .when(lambda: (_said_to(a_destination, _the_incident_ending(), Register.ANNOUNCED),
                       _said_to(a_destination, _the_write_up(), Register.FILED))) \
        .then(all_of(
            _these_were_posted(chat, [(A_WAR_ROOM, None), (AN_ARCHIVE, None)]),
            _the_line_says(chat, WROTE_THE_POSTMORTEM)
        ))


@pytest.mark.unit
def test_an_offer_said_through_the_registers_keeps_its_button() -> None:
    # The relay has one destination, and it is this one. What an event offers
    # is handed on to whichever destination the register chooses - one that
    # dropped it on the way would post every offer as a sentence nobody can
    # answer.
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _every_register(chat, _a_record(IN_ITS_THREAD))) \
        .when(lambda: _said_to(a_destination, _an_offer_to_resolve(), Register.FOLLOWED)) \
        .then(_its_button_answers(chat, SOME_PERSONS_MESSAGE))


@pytest.mark.unit
def test_a_write_up_filed_elsewhere_is_pointed_at_from_the_war_room() -> None:
    # A conversation that ends without mentioning the write-up leaves whoever
    # followed the incident to guess that one exists. Told where to look rather
    # than told what it says - the postmortem is long, it is already somewhere,
    # and both messages carry the link to the page that holds all of it.
    its_page = f"{ARGUS_AT}/incidents/{SOME_INCIDENT}/postmortem"
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _every_register(chat, _a_record(), argus_at=ARGUS_AT,
                                                filed_in=AN_ARCHIVE)) \
        .when(lambda: _said_to(a_destination, _the_write_up(), Register.FILED)) \
        .then(all_of(
            _these_were_posted(chat, [(AN_ARCHIVE, None), (A_WAR_ROOM, None)]),
            _the_line_says(chat, WROTE_THE_POSTMORTEM, at=0),
            _the_line_links_to(chat, its_page, at=0),
            _the_line_says(chat, AN_ARCHIVE, at=1),
            _the_line_links_to(chat, its_page, at=1)
        ))


@pytest.mark.unit
def test_a_page_handed_over_with_a_line_is_said_with_it() -> None:
    # The one destination the relay has adds a write-up's page itself and hands
    # any other on. One dropped on the way is a line that reads whole and leads
    # nowhere, with nothing to say a page was ever there.
    some_page = Link(url=f"{ARGUS_AT}/some-page", label="some label")
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _every_register(chat, _a_record())) \
        .when(lambda: _said_to(a_destination, _the_onset(), Register.ANNOUNCED, some_page)) \
        .then(_the_line_links_to(chat, some_page.url))


@pytest.mark.unit
def test_a_synopsis_is_sent_to_each_id_configured_and_nowhere_else() -> None:
    # It states what each title's time on the incident cost, so it goes to the
    # people it is for and to nobody else: not the war room, not a thread, not
    # the postmortem channel, all of which the responders it prices read. A
    # member's id is a direct message and a channel's a post there - the platform
    # takes either as where to post, so one list holds both.
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _every_register(chat, _a_record(IN_ITS_THREAD),
                                                sent_to=f"{A_MEMBER},{A_BOARD_CHANNEL}")) \
        .when(lambda: _said_to(a_destination, _the_synopsis_written(), Register.BRIEFED)) \
        .then(all_of(
            _it_answered(Outcome.SAID),
            _these_were_posted(chat, [(A_MEMBER, None), (A_BOARD_CHANNEL, None)])
        ))


@pytest.mark.unit
def test_ids_written_with_a_space_after_each_comma_are_each_sent_it() -> None:
    # How a person writes a list. An id with a space in front of it is one the
    # platform has never heard of.
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_briefing(chat, _a_record(),
                                              sent_to=f"{A_MEMBER}, {A_BOARD_CHANNEL}")) \
        .when(lambda: _said_to(a_destination, _the_synopsis_written(), Register.BRIEFED)) \
        .then(_these_were_posted(chat, [(A_MEMBER, None), (A_BOARD_CHANNEL, None)]))


@pytest.mark.unit
def test_nothing_is_sent_where_no_id_is_configured() -> None:
    # The synopsis is written whatever is configured, and here it is for
    # nobody. Nothing was owed to anyone, so the relay moves on past it.
    no_ids = ""
    chat = _a_chat()

    Scenario() \
        .given(a_destination := _the_briefing(chat, _a_record(), sent_to=no_ids)) \
        .when(lambda: _said_to(a_destination, _the_synopsis_written(), Register.BRIEFED)) \
        .then(all_of(
            _it_answered(Outcome.SAID),
            _these_were_posted(chat, [])
        ))


@pytest.mark.unit
def test_an_id_the_platform_refuses_is_written_down_and_the_others_are_still_sent_it() -> None:
    # A member who left, a channel the app was never invited to: refused for
    # good, and nothing to do with the next id on the list. The timeline says
    # which id and why, since each needs somebody different to fix it.
    written = _the_synopsis_written()
    record = _a_record()

    Scenario() \
        .given(a_destination := _the_briefing(_a_chat(posting=[REFUSED, TAKEN]), record,
                                              sent_to=f"{A_CHANNEL_GONE},{A_MEMBER}")) \
        .when(lambda: _said_to(a_destination, written, Register.BRIEFED)) \
        .then(all_of(
            _it_answered(Outcome.SAID),
            _the_incident_is_now_known_by(
                record, [a_chat_briefing(THE_CHAT_PLATFORM, A_MEMBER, SOME_NEW_MESSAGE)]),
            _these_never_arrived(record, [(A_CHANNEL_GONE, SOME_REFUSAL, written.kind)])
        ))


@pytest.mark.unit
def test_a_synopsis_every_id_refuses_never_lands() -> None:
    # Nobody it was for has it, and the next pass would be refused the same.
    Scenario() \
        .given(a_destination := _the_briefing(_a_chat(posting=[REFUSED]), _a_record(),
                                              sent_to=A_CHANNEL_GONE)) \
        .when(lambda: _said_to(a_destination, _the_synopsis_written(), Register.BRIEFED)) \
        .then(_it_answered(Outcome.NEVER))


@pytest.mark.unit
def test_an_id_refused_while_another_is_told_to_wait_is_written_down_once(
        caplog: pytest.LogCaptureFixture) -> None:
    # The refused id is asked again with the one that waits, and refused again.
    # Written down each time, a throttle of a minute would put one refusal on
    # the timeline thirty times - so it is written by the look that leaves
    # nobody waiting.
    written = _the_synopsis_written()
    record = _a_record()

    Scenario() \
        .given(a_destination := _the_briefing(
            _a_chat(posting=[REFUSED, TOLD_TO_WAIT, REFUSED, TAKEN]), record,
            sent_to=f"{A_CHANNEL_GONE},{A_MEMBER}")) \
        .when(lambda: [_said_to(a_destination, written, Register.BRIEFED),
                       _said_to(a_destination, written, Register.BRIEFED)]) \
        .then(all_of(
            _they_answered([Outcome.NOT_NOW, Outcome.SAID]),
            _these_never_arrived(record, [(A_CHANNEL_GONE, SOME_REFUSAL, written.kind)]),
            one_record_was_logged(caplog, LOGGED_BY, logging.ERROR,
                                  "synopsis will never be sent",
                                  values={ARGUS_INCIDENT_ID: SOME_INCIDENT,
                                          "channel": A_CHANNEL_GONE,
                                          "refusal": SOME_REFUSAL})
        ))


def _a_chat(*,
            posting: Sequence[Posted] | None = None,
            rewriting: Sequence[Posted] | None = None) -> Mock:
    """The chat platform, answering each post and each rewrite in turn as said -
    or taking every one."""
    chat: Mock = create_autospec(ChatPlatformWrites, instance=True)
    chat.name = THE_CHAT_PLATFORM
    chat.post.return_value = TAKEN
    chat.post.side_effect = posting
    chat.rewrite.return_value = TAKEN
    chat.rewrite.side_effect = rewriting

    return chat


def _a_record(known_by: Known | None = None,
              *,
              account: Sequence[IncidentEvent] = ()) -> Mock:
    """The incident record, knowing the incident by these messages and saying
    this of it so far, with a synopsis to send."""
    held = known_by or {}
    record: Mock = create_autospec(SayingRecord, instance=True)
    record.messages.side_effect = lambda _, kind, channel: held.get((kind, channel), [])
    record.readable_account.return_value = list(account)
    record.synopsis_overview.return_value = DONT_CARE_OVERVIEW

    return record


def _the_war_room(chat: ChatPlatformWrites, record: SayingRecord) -> Destination:
    return a_chat_destination(record, channel=A_WAR_ROOM, chat=chat)


def _the_briefing(chat: ChatPlatformWrites, record: SayingRecord, *, sent_to: str) -> Destination:
    return a_briefing(record, sent_to=sent_to, chat=chat, argus_at=DONT_CARE_ARGUS_AT)


def _every_register(chat: ChatPlatformWrites,
                    record: SayingRecord,
                    *,
                    sent_to: str = DONT_CARE_BRIEFED_TO,
                    argus_at: str = DONT_CARE_ARGUS_AT,
                    filed_in: str = DONT_CARE_FILED_IN) -> Destination:
    """The one destination the relay has, over the three its process builds."""
    return a_destination_per_register(
        conversation=_the_war_room(chat, record),
        archive=a_chat_destination(record, channel=AN_ARCHIVE, chat=chat),
        briefing=_the_briefing(chat, record, sent_to=sent_to),
        argus_at=argus_at,
        filed_in=filed_in
    )


def _said_to(destination: Destination,
             event: IncidentEvent,
             register: Register,
             link: Link | None = NO_LINK) -> Outcome:
    """What `destination` answers of `event`, handed over as the relay hands it:
    its line, and what it does to the thread's offers."""
    line, offers = _told(event)

    return destination(SOME_INCIDENT, line, offers, register, link)


def _told(event: IncidentEvent) -> tuple[NarrationLine, OfferFacts]:
    return a_narration_line(event), the_offers_in(event)


def _the_onset() -> IncidentEvent:
    return OnsetDetected(incident_id=SOME_INCIDENT, onset=to_iso(DONT_CARE_ONSET))


def _the_action() -> IncidentEvent:
    return ActionTaken(incident_id=SOME_INCIDENT, hypothesis_id=None,
                       action_type=REVERT_FEATURE_FLAG, subject=SOME_FLAG, enabled=False,
                       candidate_number=None)


def _the_incident_ending() -> IncidentEvent:
    return StatusChanged(incident_id=SOME_INCIDENT, to_status=IncidentStatus.RESOLVED,
                         reported=None)


def _the_write_up() -> IncidentEvent:
    return PostmortemWritten(incident_id=SOME_INCIDENT, cause_in_plain_words=DONT_CARE_CAUSE,
                             executive_summary=DONT_CARE_SUMMARY)


def _the_synopsis_written() -> IncidentEvent:
    return ExecutiveSynopsisWritten(incident_id=SOME_INCIDENT)


def _the_offer_expiring() -> IncidentEvent:
    return OfferExpired(incident_id=SOME_INCIDENT, message=SOME_PERSONS_MESSAGE)


def _an_offer_to_resolve() -> IncidentEvent:
    return _an_offer_of(ResolutionOffered)


def _an_offer_of(offered: type[ResolutionOffered] | type[WithdrawalOffered]) -> IncidentEvent:
    return offered(incident_id=SOME_INCIDENT, message=SOME_PERSONS_MESSAGE,
                   person_id=DONT_CARE_PERSON_ID, person_name=SOME_PERSON_NAME,
                   said=DONT_CARE_SAID)


def _a_fix_proposed() -> IncidentEvent:
    return FixAttempted(incident_id=SOME_INCIDENT, outcome=FixOutcome.PROPOSED,
                        pull_request=A_PULL_REQUEST, detail=DONT_CARE_DETAIL)


def _it_answered(expected: Outcome) -> Assertion[Outcome]:
    def assertion(outcome: Outcome) -> bool:
        if outcome is not expected:
            raise AssertionError(f"Expected the line to be answered [{expected}], "
                                 f"it was answered [{outcome}].")

        return True

    return assertion


def _they_answered(expected: list[Outcome]) -> Assertion[list[Outcome]]:
    def assertion(outcomes: list[Outcome]) -> bool:
        if outcomes != expected:
            raise AssertionError(f"Expected the passes to answer {expected}, got {outcomes}.")

        return True

    return assertion


def _these_were_posted(chat: Mock, expected: list[tuple[str, str | None]]) -> Assertion[object]:
    """Every post the platform was asked for, as where it went and the thread it
    replied in, in order."""
    def assertion(_: object) -> bool:
        posted = [(asked.args[0], asked.kwargs["thread"]) for asked in chat.post.call_args_list]

        if posted != expected:
            raise AssertionError(f"Expected posts to {expected}, as (channel, thread), "
                                 f"got {posted}.")

        return True

    return assertion


def _of_the_line(chat: Mock,
                 at: int,
                 what: str,
                 holds: Callable[[Line], bool]) -> Assertion[object]:
    """That `holds` is true of the line posted `at` that place."""
    def assertion(_: object) -> bool:
        line: Line = chat.post.call_args_list[at].args[1]

        if not holds(line):
            raise AssertionError(f"Expected the line {what}, got {line}.")

        return True

    return assertion


def _the_line_is_said_by(chat: Mock, who: str) -> Assertion[object]:
    return _of_the_line(chat, -1, f"said by [{who}]", lambda line: line.who == who)


def _the_line_says(chat: Mock, words: str, *, at: int = -1) -> Assertion[object]:
    return _of_the_line(chat, at, f"to say [{words}]", lambda line: words in line.text)


def _the_line_marks(chat: Mock, words: str) -> Assertion[object]:
    return _of_the_line(chat, -1, f"to mark [{words}]", lambda line: line.emphasis == words)


def _what_follows_the_marked_word_says(chat: Mock, words: str) -> Assertion[object]:
    """What a platform that marks the word says after it, which it takes from here
    and not from the whole line."""
    return _of_the_line(chat, -1, f"to say [{words}] after its marked word",
                        lambda line: words in line.after_emphasis)


def _the_marked_part_is_markdown(chat: Mock) -> Assertion[object]:
    return _of_the_line(chat, -1, "to say its marked part is Markdown",
                        lambda line: line.emphasis_is_markdown)


def _the_aside_is(chat: Mock, words: str) -> Assertion[object]:
    return _of_the_line(chat, -1, f"to say [{words}] under it", lambda line: words in line.aside)


def _the_line_leads(chat: Mock, links: dict[str, str]) -> Assertion[object]:
    return _of_the_line(chat, -1, f"to lead to {links}", lambda line: line.links == links)


def _the_line_links_to(chat: Mock, url: str, *, at: int = -1) -> Assertion[object]:
    return _of_the_line(chat, at, f"to link to [{url}]",
                        lambda line: line.link is not None and line.link.url == url)


def _its_button_answers(chat: Mock, message: Reference) -> Assertion[object]:
    return _of_the_button(chat, f"about {message}", lambda offer: offer.about == message)


def _its_button_says(chat: Mock, label: str) -> Assertion[object]:
    return _of_the_button(chat, f"reading [{label}]", lambda offer: offer.label == label)


def _of_the_button(chat: Mock, what: str, holds: Callable[[Offer], bool]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        offer: Offer | None = chat.post.call_args.kwargs["offer"]

        if offer is None or not holds(offer):
            raise AssertionError(f"Expected the message to carry a button {what}, got {offer}.")

        return True

    return assertion


def _these_were_rewritten_to_say(chat: Mock,
                                 words: str,
                                 expected: list[str]) -> Assertion[object]:
    """These messages of the war room and no others, each rewritten to a line
    saying `words`. A rewrite leaves no button."""
    def assertion(_: object) -> bool:
        rewritten = [asked.args for asked in chat.rewrite.call_args_list]
        messages = [(channel, message) for channel, message, _ in rewritten]

        if messages != [(A_WAR_ROOM, message) for message in expected]:
            raise AssertionError(f"Expected {expected} rewritten in [{A_WAR_ROOM}], "
                                 f"got {messages}.")

        silent = [line.text for _, _, line in rewritten if words not in line.text]

        if silent:
            raise AssertionError(f"Expected each rewritten to say [{words}], got {silent}.")

        return True

    return assertion


def _nothing_was_rewritten(chat: Mock) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if chat.rewrite.called:
            raise AssertionError(f"Expected no message rewritten, got "
                                 f"{chat.rewrite.call_args_list}.")

        return True

    return assertion


def _the_incident_is_now_known_by(record: Mock, expected: list[Reference]) -> Assertion[object]:
    """What saying the line had the incident known by, beside what it already
    was."""
    def assertion(_: object) -> bool:
        told = record.know_it_as.call_args_list

        if told != [call(SOME_INCIDENT, message) for message in expected]:
            raise AssertionError(f"Expected the incident known by {expected} from now on, "
                                 f"the record was told {told}.")

        return True

    return assertion


def _these_never_arrived(record: Mock,
                         expected: list[tuple[str, str, str]]) -> Assertion[object]:
    """Each gap written down on the incident: where the line was going, why it
    did not get there, and which line it was."""
    def assertion(_: object) -> bool:
        written: list[CommunicationFailed] = [asked.args[0] for asked
                                              in record.never_arrived.call_args_list]
        gaps = [(failed.channel, failed.refusal, failed.about_kind) for failed in written]

        if gaps != expected:
            raise AssertionError(f"Expected {expected} written down, as (channel, refusal, "
                                 f"line), got {gaps}.")

        return True

    return assertion
