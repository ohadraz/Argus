"""What people wrote in an incident's thread, kept as part of its record.

The one input to an incident Argus did not produce. The event log says it
arrived; this is where whatever decides on it - the wait, the press, the agents
a lead reaches - reads it, because an account that could change an outcome
would be a participant (`incident_events`).

A message is written once. The chat platform retries a delivery it believes
went unanswered, and its own name for the message is the row's key, so the
second write writes nothing and says so.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Final, LiteralString

import psycopg
from conversation_contract import (
    FailedSoFar,
    Meaning,
    Offer,
    OfferedEnding,
    Standing,
    ThreadMessage,
    Weighing,
)
from core.models import IncidentStatus, Reference
from core.stored import the_word

_COLUMNS: Final = ("incident_id, source, kind, value, person_id, person_name, text, written_at, "
            "meaning, offered_ending, offer_expired, standing, standing_reason")

# When to try a message again, kept as a try at it begins, on a message still
# owed the try and due to have it. Which is how a try is claimed: of two readers
# that found one message, the second to write finds it no longer due, and changes
# nothing. It says nothing of a failure, there being none yet, and reads back how
# many the message has counted against it.
_UNDERSTANDING_PUT_OFF: Final = (
    "UPDATE thread_message SET understanding_retry_at = %(until)s "
    " WHERE source = %(source)s AND kind = %(kind)s AND value = %(value)s "
    "   AND meaning IS NULL "
    "   AND (understanding_retry_at IS NULL OR understanding_retry_at <= %(now)s) "
    "RETURNING understanding_failures"
)
_ANSWER_PUT_OFF: Final = (
    "UPDATE thread_message SET answer_retry_at = %(until)s "
    " WHERE source = %(source)s AND kind = %(kind)s AND value = %(value)s "
    "   AND answer_pending "
    "   AND (answer_retry_at IS NULL OR answer_retry_at <= %(now)s) "
    "RETURNING answer_failures"
)
# A failure kept, on a message still owed what failed: a counted one adds to
# the count, the first of any kind is when the day starts, and every one says
# when to try again. Read back in the same statement, for the decision to read.
_NOT_UNDERSTOOD_YET: Final = (
    "UPDATE thread_message "
    "   SET understanding_failures = understanding_failures + %(counted)s, "
    "       understanding_first_failed_at = COALESCE(understanding_first_failed_at, %(now)s), "
    "       understanding_retry_at = %(retry_at)s "
    " WHERE source = %(source)s AND kind = %(kind)s AND value = %(value)s "
    "   AND meaning IS NULL "
    "RETURNING understanding_failures, understanding_first_failed_at"
)
_NOT_ANSWERED_YET: Final = (
    "UPDATE thread_message "
    "   SET answer_failures = answer_failures + %(counted)s, "
    "       answer_first_failed_at = COALESCE(answer_first_failed_at, %(now)s), "
    "       answer_retry_at = %(retry_at)s "
    " WHERE source = %(source)s AND kind = %(kind)s AND value = %(value)s "
    "   AND answer_pending "
    "RETURNING answer_failures, answer_first_failed_at"
)


def write(conn: psycopg.Connection, written: ThreadMessage) -> bool:
    """Records the message, and says whether this was the write that recorded
    it.

    No commit: the message and the account of its arrival are one transaction,
    or a crash between them leaves one without the other.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO thread_message "
            "    (incident_id, source, kind, value, person_id, text, written_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT DO NOTHING",
            (written.incident_id,
             written.message.source,
             written.message.kind,
             written.message.value,
             written.person_id,
             written.text,
             written.written_at)
        )

        return cursor.rowcount == 1


def understood(conn: psycopg.Connection, message: Reference, meaning: Meaning) -> bool:
    """Records what the message was understood to mean - and, for a question,
    that it awaits its answer, in the same write, so no question is ever kept
    as understood with nothing left to say it is owed one - and says whether
    this was the write that recorded it.

    Only a message nobody has understood yet is changed, so of two writes about
    one message only the first says it did - and only that one may publish what
    it meant, or its writer is made the same offer twice.

    Committing is the caller's, as in every repository here.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE thread_message SET meaning = %s, answer_pending = %s "
            " WHERE source = %s AND kind = %s AND value = %s AND meaning IS NULL",
            (meaning, meaning is Meaning.QUESTION,
             message.source, message.kind, message.value)
        )

        return cursor.rowcount == 1


def answered(conn: psycopg.Connection, message: Reference) -> bool:
    """Records that the question was answered, and says whether this was the
    write that recorded it.

    Only a question still awaiting its answer is changed, so of two writes
    answering one question only the first says it did - and only that one may
    publish the answer, or the person is told it twice.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE thread_message SET answer_pending = false "
            " WHERE source = %s AND kind = %s AND value = %s AND answer_pending",
            (message.source, message.kind, message.value)
        )

        return cursor.rowcount == 1


def understanding_put_off(conn: psycopg.Connection,
                          message: Reference,
                          *,
                          now: datetime,
                          until: datetime) -> int | None:
    """Records that the message, due to be understood at `now`, is not due
    again before `until`, and says how many failures are counted against it - or
    `None` where it is no longer waiting to be understood, or not due: another
    reader has put it off, and the try is that one's.

    Not a failure: it neither counts nor starts the day a message is given up
    after.
    """
    return _put_off(conn, message, _UNDERSTANDING_PUT_OFF, now=now, until=until)


def answer_put_off(conn: psycopg.Connection,
                   message: Reference,
                   *,
                   now: datetime,
                   until: datetime) -> int | None:
    """Records that the question, due to be answered at `now`, is not due again
    before `until`, and says how many failures are counted against it - or
    `None` where it no longer awaits its answer, or is not due.
    `understanding_put_off`, for answers."""
    return _put_off(conn, message, _ANSWER_PUT_OFF, now=now, until=until)


def not_understood_yet(conn: psycopg.Connection,
                       message: Reference,
                       *,
                       counted: bool,
                       now: datetime,
                       retry_at: datetime) -> FailedSoFar | None:
    """Records that understanding the message failed, and when to try again,
    and says how it has failed so far, counting this one - or `None` where it
    is no longer waiting to be understood.

    One write, which the give-up decision reads back, so it decides by what
    the write left rather than by what a read before it saw.
    """
    return _failed(conn, message, _NOT_UNDERSTOOD_YET,
                   counted=counted, now=now, retry_at=retry_at)


def not_answered_yet(conn: psycopg.Connection,
                     message: Reference,
                     *,
                     counted: bool,
                     now: datetime,
                     retry_at: datetime) -> FailedSoFar | None:
    """Records that answering the question failed, and when to try again, and
    says how it has failed so far, counting this one - or `None` where it no
    longer awaits its answer. `not_understood_yet`, for answers."""
    return _failed(conn, message, _NOT_ANSWERED_YET,
                   counted=counted, now=now, retry_at=retry_at)


def named(conn: psycopg.Connection, message: Reference, person_name: str | None) -> None:
    """Records what the chat platform calls the message's writer, or that it
    could not say."""
    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE thread_message SET person_name = %s "
            " WHERE source = %s AND kind = %s AND value = %s",
            (person_name, message.source, message.kind, message.value)
        )


def offered(conn: psycopg.Connection, message: Reference, ending: OfferedEnding) -> None:
    """Records that the message's writer was offered this ending."""
    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE thread_message SET offered_ending = %s "
            " WHERE source = %s AND kind = %s AND value = %s",
            (ending, message.source, message.kind, message.value)
        )


def expired(conn: psycopg.Connection, message: Reference) -> None:
    """Records that the offer made on this message has expired."""
    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE thread_message SET offer_expired = true "
            " WHERE source = %s AND kind = %s AND value = %s",
            (message.source, message.kind, message.value)
        )


def weighed(conn: psycopg.Connection, message: Reference, weighing: Weighing) -> None:
    """Records what the Investigator made of a lead, in place of anything it
    made of it before."""
    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE thread_message SET standing = %s, standing_reason = %s "
            " WHERE source = %s AND kind = %s AND value = %s",
            (weighing.standing, weighing.reason,
             message.source, message.kind, message.value)
        )


def get(conn: psycopg.Connection, message: Reference) -> ThreadMessage | None:
    """The message the chat platform calls by this name, or `None`."""
    with conn.cursor() as cursor:
        cursor.execute(
            f"SELECT {_COLUMNS} FROM thread_message "
            " WHERE source = %s AND kind = %s AND value = %s",
            (message.source, message.kind, message.value)
        )
        row = cursor.fetchone()

    return _a_message_from(row) if row is not None else None


def get_all_by_incident(conn: psycopg.Connection, incident_id: str) -> list[ThreadMessage]:
    """Everything people wrote in this incident's thread, in the order they
    wrote it."""
    with conn.cursor() as cursor:
        cursor.execute(
            f"SELECT {_COLUMNS} FROM thread_message "
            " WHERE incident_id = %s "
            " ORDER BY written_at, source, kind, value",
            (incident_id,)
        )

        return [_a_message_from(row) for row in cursor.fetchall()]


def get_leads_by_incident(conn: psycopg.Connection, incident_id: str) -> list[ThreadMessage]:
    """This incident's leads - what people told it as information - in the
    order they wrote them."""
    with conn.cursor() as cursor:
        cursor.execute(
            f"SELECT {_COLUMNS} FROM thread_message "
            " WHERE incident_id = %s AND meaning = %s "
            " ORDER BY written_at, source, kind, value",
            (incident_id, Meaning.INFORMATION)
        )

        return [_a_message_from(row) for row in cursor.fetchall()]


def get_not_understood(conn: psycopg.Connection, now: datetime, limit: int) -> list[ThreadMessage]:
    """Up to `limit` messages to understand at `now`: each incident's oldest
    message nobody has understood yet, where it is due - never tried, or
    tried and due to be tried again - oldest first.

    Each incident's oldest alone, because a message understood out of order
    can be offered after a later one that changed it; and chosen before asking
    whether it is due, so one waiting to be tried again holds back the
    messages written after it in its own incident and nobody else's.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            f"SELECT {_COLUMNS} FROM ("
            "    SELECT DISTINCT ON (incident_id) * FROM thread_message "
            "     WHERE meaning IS NULL "
            "     ORDER BY incident_id, written_at, source, kind, value"
            ") AS oldest "
            " WHERE understanding_retry_at IS NULL OR understanding_retry_at <= %s "
            " ORDER BY written_at, source, kind, value "
            " LIMIT %s",
            (now, limit)
        )

        return [_a_message_from(row) for row in cursor.fetchall()]


def get_awaiting_an_answer(conn: psycopg.Connection,
                           now: datetime,
                           limit: int) -> list[ThreadMessage]:
    """Up to `limit` questions to answer at `now`: understood, not yet
    answered, and due - never tried, or tried and due to be tried again -
    in every incident, oldest first, the order people asked them in.

    No answer depends on another's, so one waiting to be tried again holds
    back nothing."""
    with conn.cursor() as cursor:
        cursor.execute(
            f"SELECT {_COLUMNS} FROM thread_message "
            " WHERE answer_pending "
            "   AND (answer_retry_at IS NULL OR answer_retry_at <= %s) "
            " ORDER BY written_at, source, kind, value "
            " LIMIT %s",
            (now, limit)
        )

        return [_a_message_from(row) for row in cursor.fetchall()]


def _put_off(conn: psycopg.Connection,
             message: Reference,
             statement: LiteralString,
             *,
             now: datetime,
             until: datetime) -> int | None:
    """Puts a try off by `statement` - `_UNDERSTANDING_PUT_OFF` or
    `_ANSWER_PUT_OFF` - and reads back the failures counted, or `None` where
    the message is no longer owed the try, or not due to have it."""
    with conn.cursor() as cursor:
        cursor.execute(statement, {"now": now, "until": until,
                                   "source": message.source, "kind": message.kind,
                                   "value": message.value})
        row = cursor.fetchone()

    return row[0] if row is not None else None


def _failed(conn: psycopg.Connection,
            message: Reference,
            statement: LiteralString,
            *,
            counted: bool,
            now: datetime,
            retry_at: datetime) -> FailedSoFar | None:
    """Keeps a failure by `statement` - `_NOT_UNDERSTOOD_YET` or
    `_NOT_ANSWERED_YET` - and reads back
    what it left - or `None` where the message is no longer owed what failed."""
    with conn.cursor() as cursor:
        cursor.execute(statement, {"counted": int(counted), "now": now, "retry_at": retry_at,
                                   "source": message.source, "kind": message.kind,
                                   "value": message.value})
        row = cursor.fetchone()

    if row is None:
        return None

    failures, since = row

    return FailedSoFar(counted=failures, since=since)


def _a_message_from(row: tuple[Any, ...]) -> ThreadMessage:
    """One row, in the order `_COLUMNS` names them, as the message it is.

    Raises `NewerShape` at a meaning, an offered ending or a standing this
    reader does not know."""
    (incident_id, source, kind, value, person_id, person_name, text, written_at, meaning,
     offered_ending, offer_expired, standing, standing_reason) = row

    return ThreadMessage(incident_id=str(incident_id),
                         message=Reference(source=source, kind=kind, value=value),
                         person_id=person_id,
                         person_name=person_name,
                         text=text,
                         written_at=written_at,
                         meaning=(the_word(Meaning, meaning, "a message's [meaning]")
                                  if meaning is not None else None),
                         # Validated rather than constructed, so a stored ending
                         # no press can bring about is refused on the way out.
                         offer=(Offer.model_validate({
                             "ending": the_word(IncidentStatus, offered_ending,
                                                "a message's [offered_ending]"),
                             "expired": offer_expired
                         })
                                if offered_ending is not None else None),
                         weighing=(Weighing(standing=the_word(Standing, standing,
                                                              "a lead's [standing]"),
                                            reason=standing_reason)
                                   if standing is not None else None))
