"""The incident's conversation: what people wrote in its thread, and what Argus
made of each message.

The reader of people's messages writes what it understood a message to mean,
who wrote it and what it offered them, in one write, and asks which messages
nobody has understood yet and which questions await their answer, gives that
answer, and keeps when it is to try again at either, before each try, and how
it has failed; the web
application finds the message a press answers. What the Investigator made of a
lead is the walk's own write (`TheWalksWrites`), and the leads themselves are
read with the rest of the incident (`IncidentReads`).

Built two ways, as `IncidentReads` is: `incident_conversation_on` on a unit
of work its caller holds and commits, and `incident_conversation_over` for a
caller holding only where connections come from, each write its own unit of
work. Neither opens anything when it is built.
"""

from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime
from typing import Protocol, assert_never

from conversation_contract import FailedSoFar, OfferedEnding, ThreadMessage
from core.models import IncidentStatus, Reference
from incident_events import (
    MessageUnderstood,
    Offered,
    QuestionAnswered,
    ResolutionOffered,
    WithdrawalOffered,
)
from postgres import Connections, UnitOfWork, unit_of_work
from postgres.driver import driver_of

from incident_record.publishing import events_into_connection, publish_beside
from incident_record.repository import conversation, events


class IncidentConversation(Protocol):
    """What people wrote in an incident's thread, as Argus keeps it."""

    def understood(self,
                   understood: MessageUnderstood,
                   /,
                   *,
                   person_name: str | None,
                   offer: Offered | None) -> None:
        """Keeps what the message was understood to mean - a question as
        awaiting its answer - with what its writer is called and the ending they
        were offered, where they were, and publishes both lines after it.

        One unit of work, so a message is never kept as understood without the
        offer it calls for: an offer that could not be kept, or published - which
        is how its button is posted - leaves the message not understood, to be
        understood again. The line saying it was understood may fail alone, and
        costs the timeline that line.

        Kept and published only by the write that found the message still waiting
        to be understood, as an answer is: of two readers of one message, its
        writer hears from the first alone.
        """
        ...

    def answered(self, question: Reference, answer: QuestionAnswered | None, /) -> None:
        """Keeps that the question was answered, and publishes `answer` with
        it - or nothing, where there was nothing to answer from.

        Published only by the write that found the question still awaiting its
        answer, and in its unit of work: a question answered twice is told
        once, and an answer that could not be published leaves the question
        awaiting it, to be answered again.
        """
        ...

    def message(self, message: Reference, /) -> ThreadMessage | None:
        """The message by its own name, where one was written."""
        ...

    def not_understood(self, now: datetime, limit: int, /) -> list[ThreadMessage]:
        """Up to `limit` messages to understand at `now`: each incident's oldest
        nobody has understood yet, where it is due, oldest first."""
        ...

    def awaiting_an_answer(self, now: datetime, limit: int, /) -> list[ThreadMessage]:
        """Up to `limit` questions to answer at `now`: understood, not yet
        answered and due, oldest first."""
        ...

    def understanding_put_off(self,
                              message: Reference,
                              /,
                              *,
                              now: datetime,
                              until: datetime) -> int | None:
        """Claims a try at understanding the message, due at `now`, by keeping
        that it is not due again before `until`, and says how many failures are
        counted against it - or `None` where it is no longer waiting to be
        understood, or another reader claimed the try first."""
        ...

    def answer_put_off(self,
                       question: Reference,
                       /,
                       *,
                       now: datetime,
                       until: datetime) -> int | None:
        """Claims a try at answering the question, due at `now`, by keeping
        that it is not due again before `until`, and says how many failures are
        counted against it - or `None` where it no longer awaits its answer, or
        another reader claimed the try first."""
        ...

    def not_understood_yet(self,
                           message: Reference,
                           /,
                           *,
                           counted: bool,
                           now: datetime,
                           retry_at: datetime) -> FailedSoFar | None:
        """Keeps that understanding the message failed and when to try again,
        and says how it has failed so far, this failure counted - or `None`
        where it is no longer waiting to be understood."""
        ...

    def not_answered_yet(self,
                         question: Reference,
                         /,
                         *,
                         counted: bool,
                         now: datetime,
                         retry_at: datetime) -> FailedSoFar | None:
        """Keeps that answering the question failed and when to try again,
        and says how it has failed so far, this failure counted - or `None`
        where it no longer awaits its answer."""
        ...


class _Conversation:
    """The conversation, each read made on what `reading` opens and each write on
    what `writing` does. Two, neither with a default: a write made on a
    connection nobody commits would be lost with nothing said."""

    def __init__(self, *, reading: Connections, writing: Connections) -> None:
        self._reading = reading
        self._writing = writing

    def understood(self,
                   understood: MessageUnderstood,
                   /,
                   *,
                   person_name: str | None,
                   offer: Offered | None) -> None:
        with self._writing() as work:
            conn = driver_of(work)

            if not conversation.understood(conn, understood.message, understood.meaning):
                return

            if person_name is not None:
                conversation.named(conn, understood.message, person_name)

            publish_beside(conn, understood, events_into_connection(conn))

            if offer is not None:
                conversation.offered(conn, offer.message, _the_ending_of(offer))
                # Recorded rather than published beside it, as an answer is: the
                # button is posted from this line alone, so an offer kept without
                # it is one nobody was shown.
                events.record(conn, offer)

    def answered(self, question: Reference, answer: QuestionAnswered | None, /) -> None:
        # Recorded on the connection rather than published beside it: the
        # answer is the whole of what this write is for, so one that fails
        # takes the write with it and the question stays owed.
        with self._writing() as work:
            conn = driver_of(work)

            if conversation.answered(conn, question) and answer is not None:
                events.record(conn, answer)

    def message(self, message: Reference, /) -> ThreadMessage | None:
        with self._reading() as work:
            return conversation.get(driver_of(work), message)

    def not_understood(self, now: datetime, limit: int, /) -> list[ThreadMessage]:
        with self._reading() as work:
            return conversation.get_not_understood(driver_of(work), now, limit)

    def awaiting_an_answer(self, now: datetime, limit: int, /) -> list[ThreadMessage]:
        with self._reading() as work:
            return conversation.get_awaiting_an_answer(driver_of(work), now, limit)

    def understanding_put_off(self,
                              message: Reference,
                              /,
                              *,
                              now: datetime,
                              until: datetime) -> int | None:
        with self._writing() as work:
            return conversation.understanding_put_off(driver_of(work), message,
                                                      now=now, until=until)

    def answer_put_off(self,
                       question: Reference,
                       /,
                       *,
                       now: datetime,
                       until: datetime) -> int | None:
        with self._writing() as work:
            return conversation.answer_put_off(driver_of(work), question,
                                               now=now, until=until)

    def not_understood_yet(self,
                           message: Reference,
                           /,
                           *,
                           counted: bool,
                           now: datetime,
                           retry_at: datetime) -> FailedSoFar | None:
        with self._writing() as work:
            return conversation.not_understood_yet(driver_of(work), message,
                                                   counted=counted, now=now, retry_at=retry_at)

    def not_answered_yet(self,
                         question: Reference,
                         /,
                         *,
                         counted: bool,
                         now: datetime,
                         retry_at: datetime) -> FailedSoFar | None:
        with self._writing() as work:
            return conversation.not_answered_yet(driver_of(work), question,
                                                 counted=counted, now=now, retry_at=retry_at)


def incident_conversation_on(work: UnitOfWork) -> IncidentConversation:
    """The incident's conversation, on `work`, which the caller holds and
    commits."""
    return _Conversation(reading=lambda: nullcontext(work), writing=lambda: nullcontext(work))


def incident_conversation_over(connections: Connections) -> IncidentConversation:
    """The incident's conversation for a caller holding only where connections
    come from - each call on a connection of its own, none opened until
    asked."""
    return _Conversation(reading=connections, writing=lambda: unit_of_work(connections))


def _the_ending_of(offer: Offered) -> OfferedEnding:
    """How the incident ends if the person offered it presses."""
    match offer:
        case ResolutionOffered():
            return IncidentStatus.RESOLVED
        case WithdrawalOffered():
            return IncidentStatus.WITHDRAWN
        case _:
            assert_never(offer)
