"""The incident's conversation: what people wrote in its thread, and what Argus
made of each message.

The reader of people's messages writes what it understood a message to mean,
who wrote it and what it offered them, and asks which messages nobody has
understood yet and which questions await their answer, gives that answer, and
keeps how it failed at either and when it is to try again;
the web application finds the message a press answers. What the
Investigator made of a lead is the walk's own write (`TheWalksWrites`), and the
leads themselves are read with the rest of the incident (`IncidentReads`).

Built two ways, as `IncidentReads` is: `incident_conversation_on` on a
connection its caller holds and commits, and `incident_conversation_over` for a
caller holding only where connections come from, each write its own unit of
work. Neither opens anything when it is built.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

import psycopg
from core.events import QuestionAnswered
from core.models import FailedSoFar, Meaning, OfferedEnding, Reference, ThreadMessage
from postgres import Connections, unit_of_work

from incident_record.repository import conversation, events


class IncidentConversation(Protocol):
    """What people wrote in an incident's thread, as Argus keeps it."""

    def understood(self, message: Reference, meaning: Meaning, /) -> None:
        """Keeps what the message was understood to mean - a question as
        awaiting its answer."""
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

    def named(self, message: Reference, person_name: str | None, /) -> None:
        """Keeps what the person who wrote the message is called."""
        ...

    def offered(self, message: Reference, ending: OfferedEnding, /) -> None:
        """Keeps the ending the message was offered."""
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


class _OnAConnection:
    """The conversation, on a connection somebody else holds and commits."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def understood(self, message: Reference, meaning: Meaning, /) -> None:
        conversation.understood(self._conn, message, meaning)

    def answered(self, question: Reference, answer: QuestionAnswered | None, /) -> None:
        # Recorded on the connection rather than published beside it: the
        # answer is the whole of what this write is for, so one that fails
        # takes the write with it and the question stays owed.
        if conversation.answered(self._conn, question) and answer is not None:
            events.record(self._conn, answer)

    def named(self, message: Reference, person_name: str | None, /) -> None:
        conversation.named(self._conn, message, person_name)

    def offered(self, message: Reference, ending: OfferedEnding, /) -> None:
        conversation.offered(self._conn, message, ending)

    def message(self, message: Reference, /) -> ThreadMessage | None:
        return conversation.get(self._conn, message)

    def not_understood(self, now: datetime, limit: int, /) -> list[ThreadMessage]:
        return conversation.get_not_understood(self._conn, now, limit)

    def awaiting_an_answer(self, now: datetime, limit: int, /) -> list[ThreadMessage]:
        return conversation.get_awaiting_an_answer(self._conn, now, limit)

    def not_understood_yet(self,
                           message: Reference,
                           /,
                           *,
                           counted: bool,
                           now: datetime,
                           retry_at: datetime) -> FailedSoFar | None:
        return conversation.not_understood_yet(self._conn, message,
                                               counted=counted, now=now, retry_at=retry_at)

    def not_answered_yet(self,
                         question: Reference,
                         /,
                         *,
                         counted: bool,
                         now: datetime,
                         retry_at: datetime) -> FailedSoFar | None:
        return conversation.not_answered_yet(self._conn, question,
                                             counted=counted, now=now, retry_at=retry_at)


class _OverConnections:
    """The conversation, each call on a connection of its own from
    `connections` - every write its own unit of work."""

    def __init__(self, connections: Connections) -> None:
        self._connections = connections

    def understood(self, message: Reference, meaning: Meaning, /) -> None:
        with unit_of_work(self._connections) as conn:
            incident_conversation_on(conn).understood(message, meaning)

    def answered(self, question: Reference, answer: QuestionAnswered | None, /) -> None:
        with unit_of_work(self._connections) as conn:
            incident_conversation_on(conn).answered(question, answer)

    def named(self, message: Reference, person_name: str | None, /) -> None:
        with unit_of_work(self._connections) as conn:
            incident_conversation_on(conn).named(message, person_name)

    def offered(self, message: Reference, ending: OfferedEnding, /) -> None:
        with unit_of_work(self._connections) as conn:
            incident_conversation_on(conn).offered(message, ending)

    def message(self, message: Reference, /) -> ThreadMessage | None:
        with self._connections() as conn:
            return incident_conversation_on(conn).message(message)

    def not_understood(self, now: datetime, limit: int, /) -> list[ThreadMessage]:
        with self._connections() as conn:
            return incident_conversation_on(conn).not_understood(now, limit)

    def awaiting_an_answer(self, now: datetime, limit: int, /) -> list[ThreadMessage]:
        with self._connections() as conn:
            return incident_conversation_on(conn).awaiting_an_answer(now, limit)

    def not_understood_yet(self,
                           message: Reference,
                           /,
                           *,
                           counted: bool,
                           now: datetime,
                           retry_at: datetime) -> FailedSoFar | None:
        with unit_of_work(self._connections) as conn:
            return incident_conversation_on(conn).not_understood_yet(
                message, counted=counted, now=now, retry_at=retry_at
            )

    def not_answered_yet(self,
                         question: Reference,
                         /,
                         *,
                         counted: bool,
                         now: datetime,
                         retry_at: datetime) -> FailedSoFar | None:
        with unit_of_work(self._connections) as conn:
            return incident_conversation_on(conn).not_answered_yet(
                question, counted=counted, now=now, retry_at=retry_at
            )


def incident_conversation_on(conn: psycopg.Connection) -> IncidentConversation:
    """The incident's conversation, on `conn`, which the caller holds and
    commits."""
    return _OnAConnection(conn)


def incident_conversation_over(connections: Connections) -> IncidentConversation:
    """The incident's conversation for a caller holding only where connections
    come from - each call on a connection of its own, none opened until
    asked."""
    return _OverConnections(connections)
