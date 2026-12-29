from __future__ import annotations

from typing import Any, Final

import psycopg
from core.stored import Shapes, Unreadable
from incident_events import (
    EVENT_SHAPES,
    KIND_KEPT_WHERE_IT_NAMES_A_MINUTE,
    KINDS_A_STEP_RUN_AGAIN_KEEPS,
    ActionTaken,
    IncidentEvent,
    RecordedEvent,
    UnreadableEvent,
    parse_stored_event,
    stored_kind_of,
)
from psycopg.types.json import Jsonb

from incident_record.repository.rows import reading_what_was_stored
from incident_record.walk_step import the_current_step

# `RecordedEvent` and `UnreadableEvent` are `incident_events`', named here as well
# because this is the table they are read from and every caller of `get_since`
# already has this module open. The relay that follows the log names them from
# there instead - it has no business holding a repository to hold a row.
__all__ = [
    "RecordedEvent", "UnreadableEvent", "count_by_step", "delete_by_step",
    "get_by_incident", "get_first_seq_of", "get_readable_by_incident", "get_since",
    "is_an_action_told_of", "record"
]

# What the line saying Argus made a change is stored under.
_ACTION_TAKEN: Final = stored_kind_of(ActionTaken)


def record(conn: psycopg.Connection, event: IncidentEvent) -> None:
    """Writes one published event down, and writes nothing else.

    The subscriber's whole job. It appends here and touches no incident,
    hypothesis, action or timeline row, which is what leaves spec §7.1's
    single-writer rule intact as this table arrives: the incident's own state
    keeps the one writer it already had, and the account gets one of its own.

    The event is stored whole in `payload`; `kind`, `at` and `incident_id` are
    lifted out beside it because they are what the table is read by. Nothing
    reconstructs an event from those columns - `payload` is the record, and
    they are its index. Beside it too, the shape its kind is written in now,
    which is what a later release reads it as.

    Committing is the caller's, not this function's. An event is written either
    beside the decision it narrates - on that decision's own connection, so the
    two are one write - or on a connection opened for it alone, which commits
    when the block that opened it ends. Committing here would make the first of
    those impossible.

    Stamped with the walk's step it was published in (`the_current_step`), or
    none outside one - so a step run again finds the lines it said
    when it was interrupted (`delete_by_step`).
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO incident_event "
            "       (id, incident_id, kind, at, shape, payload, walk_step) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (
                event.id,
                event.incident_id,
                event.kind,
                event.at,
                EVENT_SHAPES.current(event.kind),
                Jsonb(event.model_dump(mode="json")),
                the_current_step()
            )
        )


def count_by_step(conn: psycopg.Connection, incident_id: str, step: int) -> int:
    """How many lines one step of an incident's walk has said."""
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM incident_event WHERE incident_id = %s AND walk_step = %s",
            (incident_id, step)
        )
        row = cursor.fetchone()

    return int(row[0]) if row is not None else 0


def delete_by_step(conn: psycopg.Connection, incident_id: str, step: int) -> int:
    """Takes back the lines one step of an incident's walk will say again, and
    answers how many there were.

    Everything after the last of `KINDS_A_STEP_RUN_AGAIN_KEEPS`, or of a look
    that went unanswered (`KIND_KEPT_WHERE_IT_NAMES_A_MINUTE`), and everything
    where the step said none of them. An attempt is picked up from its claim, so
    the change it made, the looks it took, answered or not, and the verdict it
    reached are never said again: taken back, they would be on no record at all.

    The one exception to an account that is only ever appended to, and it is
    not an amendment: what goes is the first telling of what the step run again
    from its checkpoint tells again. Kept, it would leave the account saying one
    step twice - two agents invoked, two sets of findings - where the walk took
    it once.

    Committing is the caller's, as `record`'s is.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "DELETE FROM incident_event "
            " WHERE incident_id = %(incident_id)s AND walk_step = %(step)s "
            "   AND seq > COALESCE("
            "       (SELECT max(seq) FROM incident_event "
            "         WHERE incident_id = %(incident_id)s AND walk_step = %(step)s "
            "           AND (kind = ANY(%(kept)s) "
            "                OR kind = %(kept_with_a_minute)s "
            "                   AND payload ->> 'minute' IS NOT NULL)), 0)",
            {"incident_id": incident_id, "step": step,
             "kept": list(KINDS_A_STEP_RUN_AGAIN_KEEPS),
             "kept_with_a_minute": KIND_KEPT_WHERE_IT_NAMES_A_MINUTE}
        )

        return cursor.rowcount


def get_since(conn: psycopg.Connection,
              seq: int,
              limit: int,
              shapes: Shapes = EVENT_SHAPES) -> list[RecordedEvent | UnreadableEvent]:
    """What has been published since a reader last looked, oldest first.

    Across every incident rather than within one, because what reads this is
    following the log itself: a relay delivering an incident's account
    somewhere else has no incident in hand to ask about, only the place it got
    to last time.

    Oldest first and capped at `limit`, which is the same decision twice: a
    reader that has fallen an hour behind catches up a batch at a time, and it
    catches up in the order things happened, so that stopping halfway leaves it
    behind rather than leaves a hole. `seq` is exclusive - a reader hands back
    the place of the last event it dealt with, and gets what follows it.

    An event whose transaction has not landed holds back everything behind it,
    and that is the whole reason for the second condition. A place is handed
    out when a row is inserted and the row becomes visible when its transaction
    commits: a walk publishing inside its decision's transaction can hold place
    10 while the intake endpoint commits place 11 on its own connection. A
    reader that delivered 11 would move its cursor past a line nobody would
    ever see - and a line silently missed is the one failure a relay exists to
    prevent, where a line delivered late costs nothing.

    So a row is only old enough to read once no transaction older than it can
    still commit. The reader should not be holding a write transaction of its
    own while it asks: its own place would be the oldest in flight, and it
    would hold back everything published after it started.

    An event that cannot be read comes back as what stopped it, in its place,
    rather than failing the batch - one bad row would otherwise hold back
    every event behind it for good. Whether to move past it is the reader's:
    one a newer release wrote is newer, and is not lost by waiting for it.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            # `xmin` is the transaction that wrote the row; `pg_snapshot_xmin`
            # is the oldest transaction still in flight. Compared as numbers
            # because they are not the same type - a row's `xid` carries no
            # epoch and the snapshot's `xid8` does, which is a difference that
            # matters once the counter has wrapped around and never here.
            "SELECT seq, incident_id, kind, shape, payload "
            "  FROM incident_event "
            " WHERE seq > %s "
            "   AND xmin::text::bigint "
            "       < pg_snapshot_xmin(pg_current_snapshot())::text::bigint "
            "ORDER BY seq "
            " LIMIT %s",
            (seq, limit)
        )
        rows = cursor.fetchall()

    return [_recorded(seq_of_row, str(incident_id), kind, shape, payload, shapes)
            for seq_of_row, incident_id, kind, shape, payload in rows]


def get_by_incident(conn: psycopg.Connection,
                    incident_id: str,
                    shapes: Shapes = EVENT_SHAPES) -> list[IncidentEvent]:
    """One incident's account, in the order it was published.

    Ordered by `seq` rather than by `at`: two events can share a moment to the
    microsecond, and the order the narration is read in has to be the order
    things happened in rather than whichever of two identical timestamps a sort
    happened to put first.

    Each row comes back as the type it was published as, so a reader holds a
    `LogsRetrieved` rather than a dictionary it has to match on strings to
    interpret - brought up to the shape its kind is at now.

    Raises `RowUnreadable` where a row cannot be read - `NewerShape` where a
    newer release wrote it: one incident's account read in part would be told
    wrong.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT kind, shape, payload "
            "  FROM incident_event "
            " WHERE incident_id = %s "
            "ORDER BY seq",
            (incident_id,)
        )
        rows = cursor.fetchall()

    with reading_what_was_stored():
        return [parse_stored_event(kind, shape, payload, shapes)
                for kind, shape, payload in rows]


def get_readable_by_incident(conn: psycopg.Connection,
                             incident_id: str,
                             shapes: Shapes = EVENT_SHAPES) -> list[IncidentEvent]:
    """What of one incident's account can be read, in the order it was
    published: a row nobody can read, or a newer release wrote, is left out.

    Never for telling the account, which is told wrong with a line missing
    (`get_by_incident`). For a reader looking something up in it, which is no
    worse off for a line it does not find.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT seq, kind, shape, payload "
            "  FROM incident_event "
            " WHERE incident_id = %s "
            "ORDER BY seq",
            (incident_id,)
        )
        rows = cursor.fetchall()

    read = (_recorded(seq, incident_id, kind, shape, payload, shapes)
            for seq, kind, shape, payload in rows)

    return [recorded.event for recorded in read if isinstance(recorded, RecordedEvent)]


def is_an_action_told_of(conn: psycopg.Connection,
                         incident_id: str,
                         hypothesis_id: str) -> bool:
    """Whether one incident's account holds the line saying an action was taken
    for this candidate.

    Asked of the row as it is stored, with no line brought up or read as an
    event: whether a change was announced does not turn on another line, nor on
    the rest of its own. So nothing here raises over a row nobody can read, and
    an announcement damaged anywhere but in the candidate it names is found.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT EXISTS ("
            "    SELECT 1 FROM incident_event "
            "     WHERE incident_id = %s AND kind = %s AND payload ->> 'hypothesis_id' = %s)",
            (incident_id, _ACTION_TAKEN, hypothesis_id)
        )
        row = cursor.fetchone()

    return row is not None and bool(row[0])


def get_first_seq_of(conn: psycopg.Connection, incident_id: str) -> int | None:
    """Where one incident's account begins in the log, or `None` where it has
    published nothing.

    What a reader of the log is asked whether it has reached: this incident's
    own first line - not the log's first, nor another incident's. Incidents
    overlap in the log: an alert taken in while another incident is walked puts
    its first line between that incident's lines.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT min(seq) FROM incident_event WHERE incident_id = %s",
            (incident_id,)
        )
        row = cursor.fetchone()

    return int(row[0]) if row is not None and row[0] is not None else None


def _recorded(seq: int,
              incident_id: str,
              kind: str,
              shape: int,
              payload: dict[str, Any],
              shapes: Shapes) -> RecordedEvent | UnreadableEvent:
    """The event at `seq`, or what stopped it being read.

    Any failure, not a list of them, for the reason `core.stored.up_to_date` gives.
    """
    try:
        return RecordedEvent(seq=seq, event=parse_stored_event(kind, shape, payload, shapes))
    except Exception as failure:
        return UnreadableEvent(seq=seq, incident_id=incident_id,
                               unreadable=Unreadable.of(failure))
