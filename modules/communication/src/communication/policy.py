"""Which of the things Argus publishes a human hears, and how loudly.

Everything is published and everything is on the dashboard; a channel is not a
dashboard. What earns an interruption is what Argus found, what it changed,
what it concluded and where the incident now stands - not the reading it did to
get there, which is evidence somebody goes looking for rather than news.

Here rather than where events are published. A component that knew which of its
own lines were worth interrupting a person with would be making an editorial
decision in the middle of doing its job - and the decision would then be made
once per publisher, differently each time.

And an allow-list rather than an answer about every event there is. What a
channel says is named below; anything not named is unsaid. Narration has to be
exhaustive, because an event nobody wrote a sentence for renders as nothing and
that is a bug - but delivery is the other way round. An event nobody has
decided about is one a channel stays quiet on, which is the right answer for
every event added so far and the safe answer for the rest: silence here costs a
reader a line they can still find on the page, where noise costs them the four
lines that mattered. Being heard is the thing that has to be asked for.
"""

from __future__ import annotations

from enum import StrEnum

from incident_events import (
    ActionRecommended,
    ActionRefused,
    ActionTaken,
    AlarmDisproven,
    AlertAcknowledged,
    AlertJoined,
    AnchoredOnTheAlarm,
    AwaitingRecovery,
    CandidateSelected,
    ChangeUndone,
    ExecutiveSynopsisWritten,
    FixAttempted,
    HypothesisFormed,
    IncidentEvent,
    JoinedAlertSettled,
    LeadWeighed,
    NobodyHasStarted,
    OfferExpired,
    OnsetDetected,
    PostmortemWritten,
    QuestionAnswered,
    ResolutionOffered,
    StatusChanged,
    StepRunAgain,
    VerdictReached,
    WithdrawalOffered,
)


class Register(StrEnum):
    """How loudly a line is said, if it is said at all.

    Said in words a destination can translate rather than in any destination's
    own: Slack reads these as a channel message and a thread reply, email as a
    send and a digest. A register named `thread` would put Slack's furniture in
    the one module that is supposed to outlast the choice of destination.
    """

    UNSAID = "unsaid"
    # Heard by whoever chose to follow this incident. The body of the story,
    # and the reason following is a choice made once rather than an
    # interruption taken repeatedly.
    FOLLOWED = "followed"
    # Addressed to everyone, including whoever is not watching: how an incident
    # opened, and how it ended.
    ANNOUNCED = "announced"
    # Kept rather than said: the write-up an incident leaves behind, which
    # belongs where write-ups are looked for rather than in the conversation
    # about an incident that is already over. A chat reads this as the
    # postmortem channel, email as an attachment.
    FILED = "filed"
    # Said only to the people it is for, and nowhere anybody else reads: the
    # executive synopsis, which states what each title's time on the incident
    # cost. A chat reads this as the ids configured to receive it.
    BRIEFED = "briefed"


def how_it_is_said(event: IncidentEvent) -> Register:
    """The register one published event is said in, or that it is not said.

    A `match` over the event types rather than a lookup keyed on `kind`,
    because a register is not always a property of the type alone: an incident
    changing status is announced or merely followed depending on where it got
    to, and that is read off the event rather than looked up.

    The wildcard at the end is the policy itself, not the place the cases ran
    out. It is why an event kind added next month reaches the page and the
    postmortem without anybody having to hold an opinion about the chat.
    """
    match event:
        case AlertAcknowledged():
            # The one line nobody can have chosen to follow yet, because it is
            # what there is to follow.
            return Register.ANNOUNCED
        case NobodyHasStarted():
            # Whoever read that the alert was received has reason to think somebody is on
            # it, and heard it in the channel: this takes that back, so it is said there.
            return Register.ANNOUNCED
        case AlertJoined() | JoinedAlertSettled():
            # A second alarm on the service that opened no incident is one people see in
            # their monitor and look for here: this says where it went, and, once the
            # incident is over, that it stopped or who goes on with it. Followed, since
            # the incident it is part of was announced, and one it opens is announced
            # itself.
            return Register.FOLLOWED
        case StatusChanged():
            # Terminal rather than named: `fixing` reads like an ending and is
            # not one, and the state machine already knows the difference.
            return (Register.ANNOUNCED if event.to_status.is_terminal()
                    else Register.FOLLOWED)
        case (OnsetDetected() | AnchoredOnTheAlarm() | HypothesisFormed()
              | CandidateSelected() | ActionTaken() | VerdictReached() | ChangeUndone()):
            # `anchored-on-the-alarm` is the onset's counterpart where nothing
            # dated the incident, and followed where it is: a thread that heard
            # when one incident began and nothing of when another did would
            # read the silence as an onset nobody looked for.
            #
            # `candidate-selected` earns its place beside the findings even
            # though the list was already published: the walk skips any
            # candidate it cannot act on, so which explanation the next few
            # lines are about is not derivable from a ranking sent earlier.
            #
            # `change-undone` is what Argus changed, said backwards. A
            # withdrawal that restored two flags of three is not a withdrawal
            # that worked, and the one it left alone is somebody's to look at.
            return Register.FOLLOWED
        case ActionRefused():
            # The most important line this system produces. Every other event
            # says what Argus did; this says what it declined to do and why,
            # which is the autonomy boundary (spec §13) visibly holding - and
            # the one moment a person may need to finish the job by hand.
            return Register.FOLLOWED
        case ActionRecommended():
            # The other half of it, and the only line in an incident that asks
            # a reader to do something. A refusal heard without this tells
            # somebody Argus stopped and not what stopping left them holding.
            #
            # The one place where the silence this policy defaults to would be
            # wrong rather than merely quiet. Everything else unsaid is still
            # on the page for whoever goes looking; this is a change nobody has
            # made to a service that is still wrong, and a reader who never
            # goes looking is a reader for whom the incident never ends.
            return Register.FOLLOWED
        case AlarmDisproven():
            # The only line in any incident that says there was no incident, and
            # the one place a silence would be read as agreement: a thread that
            # went from an alert to a terminal status with nothing in between
            # reads as an incident Argus could not work out, which is the
            # opposite finding.
            #
            # Said here rather than in the channel announcement because this
            # carries the grounds - which signals were judged and over how long -
            # and grounds belong where the incident is followed. The channel
            # hears the ending and its reason, as it does for every other ending.
            return Register.FOLLOWED
        case AwaitingRecovery():
            # Said, unlike the looks that follow it: this is the longest
            # silence in an incident, and a conversation that went quiet for
            # six minutes without saying it was waiting reads as one that
            # stopped.
            return Register.FOLLOWED
        case FixAttempted():
            # The one step that ends with somebody else's turn, so the people
            # following the incident have to hear how it went - a draft pull
            # request is work handed over, and nobody collects work they were
            # not told about.
            #
            # Said whichever way it went. "I read the code and there is nothing
            # to change" closes the question; "the repository refused" is a
            # thing somebody can go and repair. Only the third case is good
            # news, and a policy that said only the good news would be a
            # channel that goes quiet exactly when something is wrong.
            return Register.FOLLOWED
        case PostmortemWritten():
            # The one line that is not about the incident being worked but
            # about the record it leaves. Filed rather than announced, so that
            # a team keeping its write-ups somewhere of their own gets them
            # there - and a team that does not has said so by leaving the
            # channel unset, and gets them in the war room.
            return Register.FILED
        case ExecutiveSynopsisWritten():
            # Pay, so never where the responders it prices read - the war
            # room, a thread, the postmortem channel. One given up says
            # nothing: there is nothing to send, and the page says why.
            return Register.BRIEFED
        case ResolutionOffered():
            # The one line that waits on a particular person, and it is the
            # button they press: unsaid, it is an incident somebody said was
            # over sitting open because Argus asked only its own page. Followed
            # rather than announced, because it answers somebody who wrote in
            # the incident's own conversation - the channel hears the ending
            # their press brings about, as it hears every other ending.
            return Register.FOLLOWED
        case WithdrawalOffered():
            # For the resolution offer's reason: a person asked Argus to stand
            # down, and an offer only the page showed would leave Argus working
            # on over their head.
            return Register.FOLLOWED
        case OfferExpired():
            # Said, because saying it is what takes the button away: unsaid, an
            # offer goes on asking a question Argus stopped waiting for.
            # Followed, where the offer was made - it answers the person who
            # was asked, and nobody else was waiting on it.
            return Register.FOLLOWED
        case LeadWeighed():
            # The answer owed to whoever told Argus something it may not have
            # known: what it made of it, in the thread they wrote it in.
            # Followed rather than announced - it answers them, and nobody
            # else was asking.
            return Register.FOLLOWED
        case QuestionAnswered():
            # The reply owed to whoever asked, in the thread they asked it in:
            # an answer only the page showed is no answer to them. Followed
            # rather than announced - nobody else was asking.
            return Register.FOLLOWED
        case StepRunAgain():
            # Followed, where the interrupted step's lines went: the thread
            # heard them, and is about to hear some of them said again. It cannot
            # unsay them, and without this would hear one thing twice with
            # nothing saying why.
            return Register.FOLLOWED
        case _:
            # Everything else, which today is everything that reports a look
            # rather than a finding. Forty log lines read is a fact about the
            # investigation's method, and a channel reporting it would bury the
            # four lines that matter; which of Argus's agents is working, which
            # order memory put the candidates in, and what was filed for the
            # next incident are facts about how Argus is built. A resumed
            # mitigation is the same again: the verdict it carries was written
            # and published in one transaction by the walk that reached it, so
            # a follower already has that answer.
            #
            # What a person wrote, and what Argus took it to mean, are unsaid
            # too. Their message is already in the conversation, so saying it
            # back is an echo; the classification is a fact about how Argus
            # classifies, and when it leads anywhere the offer it leads to is
            # what is said.
            #
            # Two of them are unsaid for a stronger reason than volume.
            # `communication-failed` is written because a destination refused a
            # line: telling the chat that the chat could not be told is either
            # impossible or noise, and a relay that tried would make a new
            # failure out of every failure. `remembering-failed` costs this
            # incident nothing at all, because it is over.
            #
            # All of it is on the page, which is where evidence is looked for.
            return Register.UNSAID
