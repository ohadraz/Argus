"""What the intent reader does with one thing a person wrote.

It keeps what the message was classified as, whatever that was, on the
incident's record, and says so, so the timeline says Argus understood it -
including that it found nothing to act on. And where the person asked for an
ending - the incident is over, or Argus is to stand down - and the incident can
still end that way, it offers that person the chance to confirm: named, so the
offer says who it is to, and carrying their own words, which become the
ending's note. A lead's writer is named too, because the postmortem owes them
the line it reports their lead in. A question is answered from the incident's
record, whatever the incident's status.

What a message meant, who wrote it and the ending it was offered are kept in
one write, and nothing is kept until all of it is known. A message kept as
understood is never looked at again, so one kept before its offer would leave a
person who said the incident was over never offered the chance to confirm it,
where anything failed in between; not kept, the message is tried again
(`message_intent.retrying`). The record is the work and the event the account of
it: what decides on a message - the wait, the press - reads the record, and a
missing line saying a message was understood costs the timeline that line. The
offer's is the exception, since its button is posted from it: an offer whose
line could not be written was not made.

A question is answered after it is understood, and apart from it
(`answer_awaiting`): the walk waits on a message until it is understood, and an
answer is a whole model call it has no reason to wait on. The meaning is kept
with a mark that the question awaits its answer, and the answer is published in
the write that clears the mark - so a process that dies between the two leaves
the question marked, and due again once its claim runs out, never kept as
understood and left unanswered.

It never ends anything. Towards an ending, the offer is the whole of what a
classification can do, because a model's classification of a sentence is not a
person's decision - the press that answers the offer is (spec §16). That holds
for a withdrawal more than for anything: it puts back what Argus changed.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Final, Protocol, assert_never

from conversation_contract import Meaning, ThreadMessage
from core.models import IncidentStatus, Reference
from core.stored import RowUnreadable
from core.telemetry import ARGUS_INCIDENT_ID
from incident_events import (
    IncidentEvent,
    MessageUnderstood,
    Offered,
    QuestionAnswered,
    ResolutionOffered,
    WithdrawalOffered,
)
from incident_record import accepts_what_was_asked

logger = logging.getLogger(__name__)

# What a message meant, as the model classifies it, or `None` where it could not.
type MeaningOf = Callable[[str], Meaning | None]
# The answer to a question, from the account of the incident it was asked in as
# it is handed over, or `None` where the model gave none it could use.
type AnswerOf = Callable[[ThreadMessage, Sequence[IncidentEvent]], str | None]
# Everything an incident's account says, by the incident's id, in the order said.
type AccountOf = Callable[[str], Sequence[IncidentEvent]]

# What a person whose question could not be answered is told, so they learn it
# was read.
COULD_NOT_ANSWER: Final = (
    "I could not work out an answer to that. The incident's page has the whole "
    "timeline."
)
# Where an incident, by id, stands now, or `None` where it cannot be found.
type StatusOf = Callable[[str], IncidentStatus | None]
# What the chat platform calls a person, by its id for them, or `None`.
type PersonNamed = Callable[[str], str | None]


class ConversationRecord(Protocol):
    """The incident's record of what people wrote, as far as understanding a
    message writes to it."""

    def understood(self,
                   understood: MessageUnderstood,
                   /,
                   *,
                   person_name: str | None,
                   offer: Offered | None) -> None:
        """Keeps what the message was understood to mean - a question as
        awaiting its answer - with what the chat platform calls its writer and
        the ending they were offered, where they were, and publishes both: all
        of it, or none - and none where the message was understood already."""
        ...

    def answered(self, question: Reference, answer: QuestionAnswered | None) -> None:
        """Keeps that the question was answered, publishing `answer` with it
        where this is the first to - or nothing, where there was nothing to
        answer from."""
        ...


def understand(written: ThreadMessage,
               *,
               meaning_of: MeaningOf,
               status_of: StatusOf,
               person_named: PersonNamed,
               record: ConversationRecord) -> None:
    """Records what a person's message meant, and offers them the chance to
    confirm the ending they asked for where the incident can still take it. A
    question is kept awaiting its answer, which `answer_awaiting` gives.

    Where the incident's status, the writer's name or the write fails, nothing
    is kept and the failure is raised, so the message is tried again. Each is
    asked for only where the meaning needs it, so a message is never held up by
    the failure of something it did not need."""
    meaning = meaning_of(written.text)

    if meaning is None:
        # This is how anybody learns which message it was.
        logger.warning("message not classified", extra={
            ARGUS_INCIDENT_ID: written.incident_id,
            "chat_message": written.message.value
        })
        _kept_unclassified(written, record)

        return

    understood = MessageUnderstood(incident_id=written.incident_id,
                                   message=written.message,
                                   meaning=meaning)

    if meaning is Meaning.QUESTION:
        # Answered apart, once the walk is free to go on (`answer_awaiting`).
        _kept_as_understood(understood, record)

        return

    if meaning is Meaning.INFORMATION:
        # A lead is reported in the postmortem, which owes its writer the line.
        _kept_as_understood(understood, record, person_name=person_named(written.person_id))

        return

    offered = _the_offer_for(meaning)

    if offered is None or not _still_accepts(status_of(written.incident_id), meaning):
        _kept_as_understood(understood, record)

        return

    # Named here, once, because the name is what the ending will be credited
    # by - and asked only for an offer or a lead, so a thread full of chatter
    # costs the chat platform nothing.
    person_name = person_named(written.person_id)

    _kept_as_understood(understood, record,
                        person_name=person_name,
                        offer=offered(incident_id=written.incident_id,
                                      message=written.message,
                                      person_id=written.person_id,
                                      person_name=person_name,
                                      said=written.text))


def _kept_as_understood(understood: MessageUnderstood,
                        record: ConversationRecord,
                        *,
                        person_name: str | None = None,
                        offer: Offered | None = None) -> None:
    """Keeps what a message was understood to mean, and says so once it is kept."""
    record.understood(understood, person_name=person_name, offer=offer)
    logger.info("message understood", extra={
        ARGUS_INCIDENT_ID: understood.incident_id,
        "chat_message": understood.message.value,
        "meaning": understood.meaning.value
    })


def give_up_understanding(written: ThreadMessage, *, record: ConversationRecord) -> None:
    """Stops trying to understand a message, keeping it as unclassified.

    For a message the intent reader has failed at for long enough
    (`message_intent.retrying`): it stops holding up its incident's later
    messages, and the timeline says nobody could classify it rather than
    leaving it unsaid.
    """
    _kept_unclassified(written, record)


def give_up_answering(question: ThreadMessage,
                      *,
                      status_of: StatusOf,
                      record: ConversationRecord) -> None:
    """Stops trying to answer a question, telling the person it could not be
    answered, so they learn it was read and it is not asked again - or nothing,
    as `answer_awaiting` says nothing, where the incident cannot be found.

    One whose status cannot be read is there, and the person is told: raised
    from here, the question would be given up on again every time it fell due,
    with nobody ever told."""
    record.answered(question.message,
                    (QuestionAnswered(incident_id=question.incident_id,
                                      message=question.message,
                                      answer=COULD_NOT_ANSWER)
                     if _is_there(question.incident_id, status_of) else None))


def _is_there(incident_id: str, status_of: StatusOf) -> bool:
    """Whether there is such an incident, its status readable or not."""
    try:
        return status_of(incident_id) is not None
    except RowUnreadable:
        return True


def answer_awaiting(question: ThreadMessage,
                    *,
                    account_of: AccountOf,
                    answer_of: AnswerOf,
                    status_of: StatusOf,
                    record: ConversationRecord) -> None:
    """Answers a question understood and awaiting its answer, from the
    incident's account as it stood when the question was understood, and keeps
    that it was answered in the write that publishes the answer.

    As it stood then: the account up to the line saying the question was
    understood, that line left out - or the whole account, where that line could
    not be published. The walk waits on a message until it is understood, so up
    to that line nothing of the walk's is in the account that the person could
    not have seen when they asked; after it, the walk goes on while the answer
    is worked out, and an answer read from the account as it then stands would
    depend on how far it had got.

    Answered whatever the incident's status: a question about an incident that
    has ended is still about something Argus recorded. Where the model gave no
    usable answer, the person is told so rather than left with nothing, and
    the warning is how anybody learns which question it was. Where the incident
    cannot be found there is no record to answer from: nothing is said, and the
    question is answered all the same, so it is not asked again.
    """
    answer = _the_answer_to(question, account_of, answer_of, status_of)
    record.answered(question.message, answer)

    if answer is not None:
        logger.info("question replied to", extra={
            ARGUS_INCIDENT_ID: question.incident_id,
            "chat_message": question.message.value
        })


def _the_answer_to(question: ThreadMessage,
                   account_of: AccountOf,
                   answer_of: AnswerOf,
                   status_of: StatusOf) -> QuestionAnswered | None:
    """What the person is told in answer to their question, or `None` where
    the incident cannot be found."""
    if status_of(question.incident_id) is None:
        return None

    answered = answer_of(question, _as_it_stood_when_understood(
        account_of(question.incident_id), question.message
    ))

    if answered is None:
        logger.warning("question not answered", extra={
            ARGUS_INCIDENT_ID: question.incident_id,
            "chat_message": question.message.value
        })

    return QuestionAnswered(incident_id=question.incident_id,
                            message=question.message,
                            answer=answered if answered is not None else COULD_NOT_ANSWER)


def _as_it_stood_when_understood(account: Sequence[IncidentEvent],
                                 message: Reference) -> list[IncidentEvent]:
    """The account up to the line saying `message` was understood, that line
    left out, or the whole account where it holds no such line
    (`answer_awaiting` says why)."""
    for at, event in enumerate(account):
        if isinstance(event, MessageUnderstood) and event.message == message:
            return list(account[:at])

    return list(account)


def _kept_unclassified(written: ThreadMessage, record: ConversationRecord) -> None:
    """Keeps a message nobody could classify as asking for nothing, and says
    so.

    Nothing to act on is the one meaning that does nothing, so the message
    costs the person an offer and nothing else - which they can still make for
    themselves, from the page.
    """
    record.understood(MessageUnderstood(incident_id=written.incident_id,
                                        message=written.message,
                                        meaning=Meaning.OTHER,
                                        unclassified=True),
                      person_name=None,
                      offer=None)


def _the_offer_for(meaning: Meaning
                   ) -> type[ResolutionOffered] | type[WithdrawalOffered] | None:
    """The offer a message calls for, or `None` where it asks for no ending."""
    match meaning:
        case Meaning.RESOLVE:
            return ResolutionOffered
        case Meaning.WITHDRAW:
            return WithdrawalOffered
        case Meaning.QUESTION | Meaning.INFORMATION | Meaning.OTHER:
            return None
        case _:
            assert_never(meaning)


def _still_accepts(status: IncidentStatus | None, meaning: Meaning) -> bool:
    """Whether the incident - if it can be found at all - can still end the way
    the message asked."""
    return status is not None and accepts_what_was_asked(status, meaning)
