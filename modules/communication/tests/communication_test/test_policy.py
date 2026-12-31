"""Which of the things Argus publishes a human actually hears, and how loudly.

Everything is published and everything is on the dashboard; a channel is not a
dashboard. What earns an interruption is what Argus found, what it changed, what
it concluded and where the incident now stands - not the reading it did to get
there, which is evidence a reader goes looking for rather than news.

Register, not a flag: the opening of an incident and its ending are addressed to
everyone, and everything in between is addressed to whoever is following it.
Said in words a destination can translate - Slack into a channel message and a
thread reply, email into a send and a digest - rather than in Slack's own.

The policy lives here and not where events are published. A component that knew
which of its own lines were worth interrupting somebody with would be a
component making an editorial decision in the middle of doing its job.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import Assertion, Scenario
from communication.policy import Register, how_it_is_said
from conversation_contract import Meaning, Standing
from core import new_id, to_iso
from core.models import Alert, IncidentStatus, a_chat_message
from core.stored import NOT_RECORDED
from fix_contract import FixOutcome, OpenedPullRequest
from incident_events import (
    ActionRecommended,
    ActionRefused,
    ActionTaken,
    Actor,
    AgentInvoked,
    AlarmDisproven,
    AlertAcknowledged,
    AlertJoined,
    AnchoredOnTheAlarm,
    AwaitingRecovery,
    CandidateSelected,
    CandidatesReordered,
    ChangesRetrieved,
    ChangeUndone,
    ChannelsUnread,
    CommunicationFailed,
    ExecutiveSynopsisWithheld,
    ExecutiveSynopsisWritten,
    FixAttempted,
    FlagChangesRetrieved,
    HypothesisFormed,
    IncidentEvent,
    IncidentRemembered,
    JoinedAlertOutcome,
    JoinedAlertSettled,
    LeadWeighed,
    LogsRetrieved,
    MessageUnderstood,
    MetricsRetrieved,
    MitigationResumed,
    NobodyHasStarted,
    OfferExpired,
    OnsetDetected,
    PersonWrote,
    PostmortemWritten,
    QuestionAnswered,
    RecoveryChecked,
    RememberingFailed,
    ResolutionOffered,
    RetrievalRequested,
    StatusChanged,
    StepRunAgain,
    VerdictReached,
    WithdrawalOffered,
)
from investigation_contract import FailureMode, RetrievalChannel
from mitigation_contract import REVERT_FEATURE_FLAG, ActionIdentity, Refusal, Undone, Verdict

AN_INCIDENT = new_id()
# Another incident, whose change to a subject may still stand.
ANOTHER_INCIDENT = new_id()

SOME_MESSAGE = a_chat_message("some-chat", "some-channel", "some-message")

# Every event here is said, or not, by its kind alone: nothing it carries
# changes how loudly it is said.
DONT_CARE_ALERT = Alert(service="io-shop", alert_name="HighErrorRate")
DONT_CARE_FLAG = "monthly-spend-feature"
DONT_CARE_PERSON_ID = "some-person-id"
DONT_CARE_PERSON_NAME = "some person"
DONT_CARE_SAID = "rolled the flag back by hand, we're fine"
DONT_CARE_REASON = "dont care"
DONT_CARE_DETAIL = "dont care what it said"
DONT_CARE_RECORD_ID = "3f2b1a09-0000-4000-8000-00000000000a"
DONT_CARE_CONFIDENCE = 0.8

# A window read, and the minutes an incident's lines name inside it.
DONT_CARE_WINDOW_START = datetime(2026, 8, 30, 10, 2, tzinfo=UTC)
DONT_CARE_WINDOW_END = DONT_CARE_WINDOW_START + timedelta(minutes=10)
DONT_CARE_MINUTE = to_iso(DONT_CARE_WINDOW_START + timedelta(minutes=1))

DONT_CARE_REPOSITORY_ADDRESS = "https://example.invalid"
DONT_CARE_BRANCH = "argus/fix-abc"
DONT_CARE_PULL_REQUEST_NUMBER = 7


@pytest.mark.unit
def test_what_argus_read_is_not_said_at_all() -> None:
    # The retrievals are the bulk of an incident's account and the least of its
    # news: forty log lines read is a fact about the investigation's method,
    # and a channel that reported it would bury the four lines that matter.
    Scenario() \
        .given(
            an_account_of_everything_it_read := _everything_argus_read()
        ) \
        .when(lambda: [(event.kind, how_it_is_said(event))
                       for event in an_account_of_everything_it_read]) \
        .then(_they_are_all(Register.UNSAID))


@pytest.mark.unit
def test_what_argus_found_and_did_is_said_in_the_incident_s_own_conversation() -> None:
    # The body of the story. Heard by whoever chose to follow this incident,
    # and not by everyone else: the point of a conversation per incident is
    # that following one is a choice made once rather than an interruption
    # taken repeatedly.
    Scenario() \
        .given(
            an_account_of_what_it_found_and_did := _what_argus_found_and_did()
        ) \
        .when(lambda: [(event.kind, how_it_is_said(event))
                       for event in an_account_of_what_it_found_and_did]) \
        .then(_they_are_all(Register.FOLLOWED))


@pytest.mark.unit
def test_an_incident_nobody_has_started_on_is_announced() -> None:
    # The channel read that the alert was received, and takes it that somebody is on it.
    # Said in the thread, it is heard by whoever follows an incident nobody works on.
    nobody_has_started = NobodyHasStarted(incident_id=AN_INCIDENT, since=DONT_CARE_WINDOW_START)

    Scenario() \
        .given(nobody_has_started) \
        .when(lambda: how_it_is_said(nobody_has_started)) \
        .then(_it_is_said(Register.ANNOUNCED))


@pytest.mark.unit
def test_an_incident_opening_is_announced() -> None:
    # The one line nobody can have chosen to follow yet, because it is what
    # there is to follow. Announced, or the incident is invisible.
    Scenario() \
        .given(
            an_alert_arriving := AlertAcknowledged(incident_id=AN_INCIDENT,
                                                   alert=DONT_CARE_ALERT)
        ) \
        .when(lambda: how_it_is_said(an_alert_arriving)) \
        .then(_it_is_said(Register.ANNOUNCED))


@pytest.mark.unit
def test_a_claim_refused_for_a_subject_already_open_is_said_in_the_incident_s_conversation(
) -> None:
    # Declined at the claim rather than at the gate, and still Argus declining
    # to act - which is what a refusal is. Heard where the gate's refusals are,
    # by whoever follows the incident: the line naming the other incident is
    # the one thing that says why nothing was done.
    an_open_subject_s_refusal = ActionRefused(
        incident_id=AN_INCIDENT,
        hypothesis_id=new_id(),
        refusal=Refusal.SUBJECT_ALREADY_OPEN,
        open_in=ANOTHER_INCIDENT,
        candidate_number=None
    )

    Scenario() \
        .given(an_open_subject_s_refusal) \
        .when(lambda: how_it_is_said(an_open_subject_s_refusal)) \
        .then(_it_is_said(Register.FOLLOWED))


@pytest.mark.unit
@pytest.mark.parametrize("ending", [IncidentStatus.RESOLVED,
                                    IncidentStatus.ESCALATED,
                                    IncidentStatus.DISPROVEN,
                                    IncidentStatus.WITHDRAWN])
def test_an_incident_ending_is_announced(ending: IncidentStatus) -> None:
    # How it ended is addressed to everyone who did not follow it - including
    # the one ending that needs somebody to act: an escalation heard only by
    # whoever was already watching is an escalation to nobody.
    Scenario() \
        .given(
            an_incident_ending := StatusChanged(incident_id=AN_INCIDENT,
                                                to_status=ending,
                                                reported=None)
        ) \
        .when(lambda: how_it_is_said(an_incident_ending)) \
        .then(_it_is_said(Register.ANNOUNCED))


@pytest.mark.unit
def test_the_grounds_for_a_disproof_are_followed_rather_than_announced() -> None:
    # Which signals were judged and over how long is the case for the ending
    # rather than the ending, and a case belongs where the incident is followed.
    # The channel hears what happened; the thread is where somebody can check
    # whether the window was wide enough to have held the condition at all.
    #
    # Not unsaid, though, which is where the policy's wildcard would leave it. A
    # thread that went from an alert to a terminal status with nothing in between
    # reads as an incident Argus could not work out - the opposite finding.
    dont_care_condition = "error rate above 5% for 5m"
    dont_care_signals = ("error_rate", "p95_ms")
    dont_care_minutes_judged = 30
    dont_care_earliest_minute = datetime(2026, 10, 3, 9, 0, tzinfo=UTC)
    dont_care_latest_minute = (dont_care_earliest_minute
                               + timedelta(minutes=dont_care_minutes_judged - 1))
    a_disproof = AlarmDisproven(
        incident_id=AN_INCIDENT,
        condition=dont_care_condition,
        signals_judged=dont_care_signals,
        earliest_minute=to_iso(dont_care_earliest_minute),
        latest_minute=to_iso(dont_care_latest_minute),
        minutes_judged=dont_care_minutes_judged
    )

    Scenario() \
        .given(a_disproof) \
        .when(lambda: how_it_is_said(a_disproof)) \
        .then(_it_is_said(Register.FOLLOWED))


@pytest.mark.unit
def test_a_failure_to_say_something_is_itself_not_said() -> None:
    # Written because a destination refused a line, and sent nowhere itself.
    # Telling Slack that Slack could not be told is either impossible or noise,
    # and a relay that tried would make a new failure out of every failure.
    # The page is where this one is read.
    dont_care_channel = "#war-room"
    dont_care_refusal = "channel_not_found"
    dont_care_about_kind = "verdict-reached"

    Scenario() \
        .given(
            a_line_that_was_lost := CommunicationFailed(
                incident_id=AN_INCIDENT,
                channel=dont_care_channel,
                refusal=dont_care_refusal,
                about_kind=dont_care_about_kind
            )
        ) \
        .when(lambda: how_it_is_said(a_line_that_was_lost)) \
        .then(_it_is_said(Register.UNSAID))


@pytest.mark.unit
def test_an_order_memory_changed_is_not_said_either() -> None:
    # Which order Argus tries its candidates in is a fact about how Argus
    # works. What the people following the incident hear is which candidate is
    # being tested now, and that line is said where it is decided.
    Scenario() \
        .given(
            a_reordering_by_memory := CandidatesReordered(
                incident_id=AN_INCIDENT,
                action_type=REVERT_FEATURE_FLAG,
                subject=DONT_CARE_FLAG,
                on_the_strength_of=DONT_CARE_RECORD_ID
            )
        ) \
        .when(lambda: how_it_is_said(a_reordering_by_memory)) \
        .then(_it_is_said(Register.UNSAID))


@pytest.mark.unit
def test_what_was_filed_for_the_next_incident_is_not_said_in_this_one() -> None:
    # A fact about how Argus is built rather than about the incident: what was
    # written into long-term memory changes nothing for the people following
    # this one, and is read on the page by whoever wonders later.
    Scenario() \
        .given(
            a_filing := IncidentRemembered(
                incident_id=AN_INCIDENT,
                tried=[ActionIdentity(action_type=REVERT_FEATURE_FLAG,
                                      subject=DONT_CARE_FLAG)]
            )
        ) \
        .when(lambda: how_it_is_said(a_filing)) \
        .then(_it_is_said(Register.UNSAID))


@pytest.mark.unit
def test_a_memory_that_could_not_be_written_is_not_said_either() -> None:
    # A store that is down costs the next incident an advantage and costs this
    # one nothing, and a war room is about this one. It is on the page, where
    # whoever maintains Argus reads it.
    dont_care_refusal = "connection refused"

    Scenario() \
        .given(
            a_filing_that_failed := RememberingFailed(
                incident_id=AN_INCIDENT,
                refusal=dont_care_refusal
            )
        ) \
        .when(lambda: how_it_is_said(a_filing_that_failed)) \
        .then(_it_is_said(Register.UNSAID))


@pytest.mark.unit
def test_a_postmortem_is_filed_rather_than_announced() -> None:
    # Where postmortems are kept, which is not where an incident is worked.
    # A register rather than a channel name: Slack reads this as the postmortem
    # channel, email as an attachment, and the policy has an opinion about
    # neither - only that this is the one line that belongs with the archive
    # rather than in the conversation about the incident.
    dont_care_cause = "A month with no purchases broke the account pages."
    dont_care_summary = f"Account pages failed for a third of shoppers. {dont_care_cause}"
    dont_care_engineer_minutes = 34

    Scenario() \
        .given(
            a_write_up := PostmortemWritten(
                incident_id=AN_INCIDENT,
                cause_in_plain_words=dont_care_cause,
                executive_summary=dont_care_summary,
                engineer_minutes=dont_care_engineer_minutes
            )
        ) \
        .when(lambda: how_it_is_said(a_write_up)) \
        .then(_it_is_said(Register.FILED))


@pytest.mark.unit
def test_an_executive_synopsis_is_briefed_to_the_people_it_is_for() -> None:
    # It states what each title's time on the incident cost, so it is said to
    # the people configured to receive it and to nobody else - not the war
    # room, not a thread, not the postmortem channel, all of which the
    # responders it prices read.
    Scenario() \
        .given(
            a_synopsis := ExecutiveSynopsisWritten(incident_id=AN_INCIDENT)
        ) \
        .when(lambda: how_it_is_said(a_synopsis)) \
        .then(_it_is_said(Register.BRIEFED))


@pytest.mark.unit
def test_a_synopsis_given_up_is_not_said() -> None:
    # Nothing was written to send. Why it was given up is on the page, which
    # is where whoever maintains Argus reads it.
    Scenario() \
        .given(
            a_synopsis_given_up := ExecutiveSynopsisWithheld(
                incident_id=AN_INCIDENT,
                reason=DONT_CARE_REASON
            )
        ) \
        .when(lambda: how_it_is_said(a_synopsis_given_up)) \
        .then(_it_is_said(Register.UNSAID))


@pytest.mark.unit
def test_what_code_fix_concluded_is_said_in_the_incident_s_own_conversation() -> None:
    # The step that ends with somebody else's turn, so it has to reach them.
    # Followed rather than announced: it belongs to the incident being worked,
    # and the ending that does interrupt already carries where things stand.
    # Said whichever way it went - "I read the code and there is nothing to
    # change" and "the repository refused" are both things the people watching
    # this incident are waiting to hear.
    a_proposal = FixAttempted(
        incident_id=new_id(),
        outcome=FixOutcome.PROPOSED,
        pull_request=OpenedPullRequest(
            number=DONT_CARE_PULL_REQUEST_NUMBER,
            url=f"{DONT_CARE_REPOSITORY_ADDRESS}/pull/{DONT_CARE_PULL_REQUEST_NUMBER}",
            branch=DONT_CARE_BRANCH
        ),
        detail=DONT_CARE_DETAIL
    )

    Scenario() \
        .given(a_proposal) \
        .when(lambda: how_it_is_said(a_proposal)) \
        .then(_it_is_said(Register.FOLLOWED))


@pytest.mark.unit
@pytest.mark.parametrize("move", [IncidentStatus.INVESTIGATING,
                                  IncidentStatus.MITIGATING,
                                  IncidentStatus.FIXING])
def test_a_move_that_is_not_an_ending_stays_in_the_conversation(
        move: IncidentStatus) -> None:
    # A walk moves between these several times and none of them is news to
    # somebody who is not following the incident. `fixing` reads like an ending
    # and is not one, which is exactly why the question asked here is whether
    # the status is terminal rather than what it is called.
    Scenario() \
        .given(
            an_incident_moving := StatusChanged(incident_id=AN_INCIDENT,
                                                to_status=move,
                                                reported=None)
        ) \
        .when(lambda: how_it_is_said(an_incident_moving)) \
        .then(_it_is_said(Register.FOLLOWED))


@pytest.mark.unit
def test_a_resumed_walk_does_not_re_announce_a_verdict_the_thread_already_has() -> None:
    # The verdict was written and published by the walk that reached it, in one
    # transaction, so a follower has already heard this answer. What a resumed
    # walk adds is that Argus restarted and caught up - a fact about how Argus
    # is built rather than about the incident, which is the same reason
    # `agent-invoked` says nothing. The page still shows it; a channel does not
    # interrupt with a conclusion it already delivered.
    a_resumption = MitigationResumed(
        incident_id=AN_INCIDENT,
        hypothesis_id=new_id(),
        outcome=Verdict.REFUTED
    )

    Scenario() \
        .given(a_resumption) \
        .when(lambda: how_it_is_said(a_resumption)) \
        .then(_it_is_said(Register.UNSAID))


@pytest.mark.unit
def test_an_offer_to_resolve_is_said_where_the_person_wrote() -> None:
    # The one line in an incident that waits on a particular person, and it is
    # the button they press. Unsaid, the policy's default, would be an offer
    # nobody was shown - an incident a person said was over, sitting open
    # because Argus asked the question only to its own page.
    #
    # Followed rather than announced: it answers somebody who wrote in the
    # incident's own conversation, and the channel hears the ending their press
    # brings about, as it hears every other ending.
    an_offer = ResolutionOffered(
        incident_id=AN_INCIDENT,
        message=SOME_MESSAGE,
        person_id=DONT_CARE_PERSON_ID,
        person_name=DONT_CARE_PERSON_NAME,
        said=DONT_CARE_SAID
    )

    Scenario() \
        .given(an_offer) \
        .when(lambda: how_it_is_said(an_offer)) \
        .then(_it_is_said(Register.FOLLOWED))


@pytest.mark.unit
def test_an_offer_to_withdraw_is_said_where_the_person_wrote() -> None:
    # For the resolution offer's reason: a person asked Argus to stand down,
    # and an offer only Argus's own page showed would leave Argus working on
    # over their head.
    dont_care_said = "stop, I've got this"
    an_offer = WithdrawalOffered(
        incident_id=AN_INCIDENT,
        message=SOME_MESSAGE,
        person_id=DONT_CARE_PERSON_ID,
        person_name=DONT_CARE_PERSON_NAME,
        said=dont_care_said
    )

    Scenario() \
        .given(an_offer) \
        .when(lambda: how_it_is_said(an_offer)) \
        .then(_it_is_said(Register.FOLLOWED))


@pytest.mark.unit
def test_an_offer_not_confirmed_in_time_is_said_where_it_was_made() -> None:
    # Said, because saying it is what takes the button away: a line the relay
    # never handles is an offer left asking a question Argus stopped waiting
    # for. Followed, where the offer was made, because it answers the person
    # who was asked - nobody else was waiting on it.
    an_expiry = OfferExpired(incident_id=AN_INCIDENT, message=SOME_MESSAGE)

    Scenario() \
        .given(an_expiry) \
        .when(lambda: how_it_is_said(an_expiry)) \
        .then(_it_is_said(Register.FOLLOWED))


@pytest.mark.unit
def test_how_a_lead_was_weighed_is_said_where_the_person_wrote_it() -> None:
    # The answer owed to whoever told Argus something it may not have known:
    # what it made of it, in the thread they wrote it in. Followed rather than
    # announced, because it answers them and nobody else was asking.
    a_weighing = LeadWeighed(incident_id=AN_INCIDENT,
                             message=SOME_MESSAGE,
                             standing=Standing.SUPPORTED,
                             reason=DONT_CARE_REASON)

    Scenario() \
        .given(a_weighing) \
        .when(lambda: how_it_is_said(a_weighing)) \
        .then(_it_is_said(Register.FOLLOWED))


@pytest.mark.unit
def test_an_answer_to_a_question_is_said_where_the_person_asked_it() -> None:
    # The reply owed to whoever asked: unsaid, the policy's default, would be
    # an answer only Argus's own page showed, to a person who asked in the
    # thread. Followed rather than announced, because it answers them and
    # nobody else was asking.
    dont_care_answer = "Argus reverted the checkout flag"
    an_answering = QuestionAnswered(incident_id=AN_INCIDENT,
                                    message=SOME_MESSAGE,
                                    answer=dont_care_answer)

    Scenario() \
        .given(an_answering) \
        .when(lambda: how_it_is_said(an_answering)) \
        .then(_it_is_said(Register.FOLLOWED))


@pytest.mark.unit
def test_a_step_run_again_is_said_where_the_interrupted_step_was_heard() -> None:
    # The thread heard the interrupted step's lines and is about to hear some of
    # them again. It cannot unsay them, and with this line left unsaid - the
    # policy's default - it would hear one thing twice with nothing saying why.
    dont_care_step = "investigator"
    a_step_run_again = StepRunAgain(incident_id=AN_INCIDENT, step=dont_care_step)

    Scenario() \
        .given(a_step_run_again) \
        .when(lambda: how_it_is_said(a_step_run_again)) \
        .then(_it_is_said(Register.FOLLOWED))


@pytest.mark.unit
@pytest.mark.parametrize("event", [
    AlertJoined(incident_id=new_id(), alert=Alert(service="some-service",
                                                  alert_name="SomeAlert", rule="some-rule")),
    JoinedAlertSettled(incident_id=new_id(), rule="some-rule", alert_name="SomeAlert",
                       became=JoinedAlertOutcome.STOPPED)
], ids=["joined", "settled"])
def test_where_another_rule_s_alert_went_is_said_in_the_incident_s_conversation(
        event: IncidentEvent) -> None:
    # Its page went off and opened nothing here, so whoever saw it looks for it in the
    # incident it is part of.
    Scenario() \
        .given(event) \
        .when(lambda: how_it_is_said(event)) \
        .then(_it_is_said(Register.FOLLOWED))


@pytest.mark.unit
def test_what_a_person_wrote_and_what_it_was_read_as_are_not_said_back() -> None:
    # A person's own message is already in the conversation, and saying it
    # back to them is an echo. What Argus took it to mean is a fact about how
    # Argus reads rather than about the incident: when the reading leads
    # anywhere, the offer it leads to is the line that is said. Both are on
    # the page, which is where the timeline shows Argus heard.
    Scenario() \
        .given(
            an_account_of_what_was_heard := _what_a_person_wrote_and_how_it_was_read()
        ) \
        .when(lambda: [(event.kind, how_it_is_said(event))
                       for event in an_account_of_what_was_heard]) \
        .then(_they_are_all(Register.UNSAID))


def _what_a_person_wrote_and_how_it_was_read() -> list[IncidentEvent]:
    """A person's message, and Argus's reading of it as the one meaning that
    leads to an offer - the reading most tempting to say out loud."""
    return [
        PersonWrote(incident_id=AN_INCIDENT,
                    message=SOME_MESSAGE,
                    person_id=DONT_CARE_PERSON_ID,
                    text=DONT_CARE_SAID),
        MessageUnderstood(incident_id=AN_INCIDENT,
                          message=SOME_MESSAGE,
                          meaning=Meaning.RESOLVE)
    ]


def _everything_argus_read() -> list[IncidentEvent]:
    """Every event that reports a look rather than a finding.

    `agent-invoked` is here too. Which of Argus's agents is working is a fact
    about how Argus is built rather than about the incident, and the line that
    follows it says what that agent did.
    """
    return [
        AgentInvoked(incident_id=AN_INCIDENT, agent=Actor.INVESTIGATOR),
        RetrievalRequested(
            incident_id=AN_INCIDENT,
            channel=RetrievalChannel.LOGS,
            window_start=to_iso(DONT_CARE_WINDOW_START),
            window_end=to_iso(DONT_CARE_WINDOW_END)
        ),
        MetricsRetrieved(
            incident_id=AN_INCIDENT,
            window_start=to_iso(DONT_CARE_WINDOW_START),
            window_end=to_iso(DONT_CARE_WINDOW_END),
            buckets=[]
        ),
        LogsRetrieved(
            incident_id=AN_INCIDENT,
            window_start=to_iso(DONT_CARE_WINDOW_START),
            window_end=to_iso(DONT_CARE_WINDOW_END),
            entries=[]
        ),
        ChangesRetrieved(
            incident_id=AN_INCIDENT,
            window_start=to_iso(DONT_CARE_WINDOW_START),
            window_end=to_iso(DONT_CARE_WINDOW_END),
            changes=[]
        ),
        FlagChangesRetrieved(incident_id=AN_INCIDENT, changes=[],
                             window_start=NOT_RECORDED,
                             window_end=NOT_RECORDED),
        ChannelsUnread(incident_id=AN_INCIDENT, channels=[]),
        RecoveryChecked(incident_id=AN_INCIDENT,
                        minute=DONT_CARE_MINUTE,
                        recovered=False)
    ]


def _what_argus_found_and_did() -> list[IncidentEvent]:
    """Every event that reports a finding, a change, or a conclusion.

    `awaiting-recovery` is here rather than among the looks: it is the longest
    silence in an incident, and a conversation that went quiet for six minutes
    without saying it was waiting reads as one that stopped.

    `action-refused` is the one a reader would most want to have been told: it
    is the autonomy boundary holding, and a system that changed nothing because
    it would not risk the change has said the most important thing it can say.

    `action-recommended` is the other half of it, and the only line in an
    incident that asks a reader to do something. A refusal heard without it
    tells somebody Argus stopped and not what stopping left them holding - and
    for this incident the shop is still writing wrong totals while they read it.
    """
    first_candidate = 1
    six_minutes = int(timedelta(minutes=6).total_seconds())

    return [
        OnsetDetected(incident_id=AN_INCIDENT, onset=DONT_CARE_MINUTE),
        AnchoredOnTheAlarm(incident_id=AN_INCIDENT, minute=DONT_CARE_MINUTE),
        HypothesisFormed(
            incident_id=AN_INCIDENT,
            hypothesis_id=new_id(),
            rank=first_candidate,
            number=first_candidate,
            summary=f"the {DONT_CARE_FLAG} flag was turned on",
            failure_mode=FailureMode.FEATURE_FLAG_TOGGLE,
            confidence=DONT_CARE_CONFIDENCE,
            subject=DONT_CARE_FLAG,
            evidence=[]
        ),
        CandidateSelected(
            incident_id=AN_INCIDENT,
            hypothesis_id=new_id(),
            candidate_number=first_candidate
        ),
        ActionRefused(
            incident_id=AN_INCIDENT,
            hypothesis_id=new_id(),
            refusal=Refusal.NOT_A_GENERIC_MITIGATION,
            candidate_number=None
        ),
        ActionRecommended(
            incident_id=AN_INCIDENT,
            hypothesis_id=new_id(),
            action_type=REVERT_FEATURE_FLAG,
            subject=DONT_CARE_FLAG,
            candidate_number=None
        ),
        ActionTaken(
            incident_id=AN_INCIDENT,
            hypothesis_id=None,
            action_type=REVERT_FEATURE_FLAG,
            subject=DONT_CARE_FLAG,
            enabled=False,
            candidate_number=None
        ),
        AwaitingRecovery(
            incident_id=AN_INCIDENT,
            from_minute=DONT_CARE_MINUTE,
            seconds_allowed=six_minutes
        ),
        VerdictReached(incident_id=AN_INCIDENT,
                       hypothesis_id=None,
                       outcome=Verdict.CONFIRMED,
                       candidate_number=None,
                       action_type=NOT_RECORDED,
                       subject=NOT_RECORDED,
                       performed=True),
        ChangeUndone(
            incident_id=AN_INCIDENT,
            subject=DONT_CARE_FLAG,
            outcome=Undone.RESTORED,
            detail=DONT_CARE_DETAIL
        )
    ]


def _it_is_said(expected: Register) -> Assertion[Register]:
    def assertion(register: Register) -> bool:
        if register != expected:
            raise AssertionError(f"Expected [{expected}], got [{register}].")

        return True

    return assertion


def _they_are_all(expected: Register) -> Assertion[list[tuple[str, Register]]]:
    def assertion(said: list[tuple[str, Register]]) -> bool:
        wrong = {kind: register for kind, register in said if register != expected}
        if wrong:
            raise AssertionError(
                f"Expected every one of them to be [{expected}], "
                f"{len(wrong)} of {len(said)} were not: {wrong}."
            )

        return True

    return assertion
