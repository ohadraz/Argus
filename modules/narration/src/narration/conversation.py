"""What is said of what passed with people: what a person wrote and what it
was read as, the offers made to them and their expiry, the questions answered,
and a message that could not be sent.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Final, assert_never

from conversation_contract import Meaning
from incident_events import (
    CommunicationFailed,
    IncidentEvent,
    MessageUnderstood,
    OfferExpired,
    PersonWrote,
    QuestionAnswered,
    ResolutionOffered,
    WithdrawalOffered,
)

from narration.clauses import NOT_CONFIRMED_IN_TIME, THE_OFFER_RAN_OUT
from narration.lines import NarrationLine, Said, set_apart
from narration.voices import A_PERSON, ARGUS, COMMUNICATOR, INTENT

# What a person's message was read as, said as what it is rather than as the
# label. "Other" is said as what it means for the person who wrote it.
_A_MEANING: Final = {
    Meaning.RESOLVE: "a resolution",
    Meaning.QUESTION: "a question",
    Meaning.INFORMATION: "new information",
    Meaning.WITHDRAW: "a request to stand down",
    Meaning.OTHER: "nothing to act on"
}

# Said under a person's message that Argus has not read in the time one takes. The
# same words however long it has been: a count of minutes would be a new page every
# minute, with nothing new on it.
NOT_READ_YET: Final = "Argus has not read this message yet"

# How long a message waits before that is said. Reading one takes seconds, so
# past this something is in its way: the Intent Reader is down, or its model is.
_LONG_ENOUGH_TO_BE_READ: Final = timedelta(minutes=1)

# This context's events, by which `narrating` hands one here.
ConversationEvent = (
    CommunicationFailed
    | PersonWrote
    | MessageUnderstood
    | ResolutionOffered
    | WithdrawalOffered
    | OfferExpired
    | QuestionAnswered
)


def said_of_conversation(event: ConversationEvent) -> Said:
    """What is said of one event of this context, and by whom."""
    match event:
        case CommunicationFailed():
            return _said_of_communication_failed(event)
        case PersonWrote():
            return _said_of_person_wrote(event)
        case MessageUnderstood():
            return _said_of_message_understood(event)
        case ResolutionOffered():
            return _said_of_resolution_offered(event)
        case WithdrawalOffered():
            return _said_of_withdrawal_offered(event)
        case OfferExpired():
            return _said_of_offer_expired(event)
        case QuestionAnswered():
            return _said_of_question_answered(event)
        case _:
            assert_never(event)


def the_messages_not_read_yet(events: Sequence[IncidentEvent], now: datetime) -> frozenset[str]:
    """Each message a person wrote that nothing has read by `now`, though it has
    waited long enough to be, by the id of the event that tells of it.

    Worked out from the account rather than published as a line of it: a reader that
    is down can say nothing, its own silence least of all. So a message that was read,
    and whose line saying so was lost, is one of these too.
    """
    read = [event.message for event in events if isinstance(event, MessageUnderstood)]

    return frozenset(event.id for event in events
                     if isinstance(event, PersonWrote)
                     and event.message not in read
                     and now - event.at > _LONG_ENOUGH_TO_BE_READ)


def said_as_meant(line: NarrationLine, meaning: Meaning, name: str | None) -> NarrationLine:
    """A person's message said as what it turned out to mean, by the person
    who wrote it - for a destination telling the incident once it is over.

    Told as it arrived, the line can say only that somebody wrote; what it
    meant is decided after, and said on a line of its own. A telling written
    afterwards has both, and a report said as no more than something written
    reads as one Argus was free to pass over - so the two that end an incident
    are said as the report and the request they were. Any other meaning is said
    as written: what came of it is its own line.

    `name` is who the chat platform says wrote it, `None` where it could not
    say, and then the line keeps the person unnamed.
    """
    match meaning:
        case Meaning.RESOLVE:
            text = f"Reported the incident resolved in the thread: {line.emphasis}"
        case Meaning.WITHDRAW:
            text = f"Asked Argus to stand down in the thread: {line.emphasis}"
        case Meaning.QUESTION | Meaning.INFORMATION | Meaning.OTHER:
            return line
        case _:
            assert_never(meaning)

    before, marked, after = set_apart(text, line.emphasis)

    return line.model_copy(update={"who": name or A_PERSON,
                                   "text": text,
                                   "before_emphasis": before,
                                   "emphasis": marked,
                                   "after_emphasis": after})


def _said_of_communication_failed(event: CommunicationFailed) -> Said:
    who = COMMUNICATOR
    # The one line on the page about the page's own rival: everything
    # else here was read in Slack too, and this says which line was
    # not. The refusal is set apart because it is the actionable half
    # - a renamed channel and a revoked token are fixed by different
    # people, and neither is fixed by knowing that something failed.
    emphasis = event.refusal
    text = f"Could not tell {event.channel} - {emphasis}"

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_person_wrote(event: PersonWrote) -> Said:
    who = A_PERSON
    # Their words, untouched and set apart. What Argus made of them is
    # the next line, in the intent reader's voice, so that the person and
    # Argus's classification of them are never one sentence.
    emphasis = event.text
    text = f"Wrote in the incident's thread: {emphasis}"

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_message_understood(event: MessageUnderstood) -> Said:
    who = INTENT
    emphasis = _A_MEANING[event.meaning]
    # One nobody could classify is said as such, not as the model's reading
    # of it: "nothing to act on" was a judgement, and here nobody made one.
    text = (f"Could not classify the message, so took it as {emphasis}" if event.unclassified
            else f"Classified the message as {emphasis}")

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_resolution_offered(event: ResolutionOffered) -> Said:
    who = INTENT
    # Named, because only that person's press counts. Somebody the chat
    # platform could not name was still asked, and is said as such
    # rather than left out of the sentence.
    emphasis = event.person_name or "whoever wrote it"
    text = f"Asked {emphasis} to confirm the incident is resolved"

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_withdrawal_offered(event: WithdrawalOffered) -> Said:
    who = INTENT
    # Named for the reason a resolution offer is, and saying what the
    # press does, because it does something a person might not expect:
    # Argus puts back what it changed on the way out.
    emphasis = event.person_name or "whoever wrote it"
    text = (f"Asked {emphasis} to confirm Argus should stand down "
            f"and put back what it changed")

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_offer_expired(event: OfferExpired) -> Said:
    who = ARGUS
    # Argus's line, not the intent reader's: carrying on is the walk's
    # decision. It says why the next step came, so it does not read as
    # one taken over the head of a person who asked for an ending.
    # Whichever ending: the expiry names only the message.
    emphasis = NOT_CONFIRMED_IN_TIME
    text = THE_OFFER_RAN_OUT

    return Said(who=who, text=text, emphasis=emphasis)


def _said_of_question_answered(event: QuestionAnswered) -> Said:
    who = INTENT
    # The reply owed to whoever asked, in their own thread: the answer
    # whole and set apart, because a shortened answer sends the reader
    # looking for the rest of it somewhere else.
    emphasis = event.answer
    text = f"Answered the question from the thread: {emphasis}"

    return Said(who=who, text=text, emphasis=emphasis)
