"""Where a call Argus made out of its own process is written down (spec §11.1).

`core.replay` says what an entry is and how it is handed over; this is
the only thing that knows it ends up in Postgres. The same division as the
event stream, and for the same reason: the shared library cannot depend on the
module that owns the tables.

Writes here and touches nothing else, which is what keeps spec §7.1's
single-writer rule: this table has one writer, and it is no other table's.
"""

from __future__ import annotations

from typing import Any

import psycopg
from core.replay import ReplayEntry
from core.stored import Shapes, up_to_date
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from incident_record.repository.rows import reading_what_was_stored, the_row_returned
from incident_record.repository.shapes import RECORD_SHAPES, RECORDED_CALL


def record(conn: psycopg.Connection, entry: ReplayEntry) -> None:
    """Writes one call down, and writes nothing else.

    Every field is a column rather than a payload with an index lifted out of
    it, which is where this parts company with `events.record`. An event is
    read whole by a page and its columns exist to find it by; an entry is read
    by a harness that aggregates over the columns themselves - calls per
    incident, one target against another. Only the two payloads
    stay opaque, because only they differ in shape from call to call.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO replay_log "
            "       (id, incident_id, call_type, target, shape, request, response, "
            "        input_tokens, output_tokens, at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                entry.id,
                entry.incident_id,
                entry.call_type,
                entry.target,
                RECORD_SHAPES.current(RECORDED_CALL),
                Jsonb(entry.request),
                Jsonb(entry.response),
                entry.input_tokens,
                entry.output_tokens,
                entry.at
            )
        )


def get_tokens_spent(conn: psycopg.Connection, incident_id: str) -> int:
    """Every token one incident's model calls read and wrote, summed.

    `input_tokens` and `output_tokens`, and the cache counts not again. A
    turn's input is the whole prompt, of which the cache read and the cache
    write are parts, so adding them on top would report a cached investigation
    at up to twice what it read - and overstate it most where the caching
    worked best. The same arithmetic `Budget` charges, so the figure a human
    is shown is the one the run was stopped by.

    Summed over the counts' own columns and never read out of the stored
    response, whose fields an older row may name otherwise. Only a model call says
    any: a retrieval is a call out of the process and costs no tokens.

    An incident that never reached a model reads as zero, and that is a
    measurement rather than an absence: escalating on retrieval alone is a real
    path, and it really did spend nothing.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT COALESCE(SUM(COALESCE(input_tokens, 0) "
            "                    + COALESCE(output_tokens, 0)), 0) "
            "  FROM replay_log "
            " WHERE incident_id = %s",
            (incident_id,)
        )
        row = the_row_returned(cursor.fetchone())

        return int(row[0])


def get_by_incident(conn: psycopg.Connection,
                    incident_id: str,
                    shapes: Shapes = RECORD_SHAPES) -> list[ReplayEntry]:
    """Every call one incident made, in the order it made them.

    Ordered by `seq` rather than by `at`, as the event stream is: a loop takes
    several turns inside one second, and a conversation read back in whichever
    order two identical timestamps happened to sort is not a conversation.

    An incident that made no calls reads as an empty list rather than as
    nothing found. Escalating on retrieval alone never reaches a model, and
    that is a real path - a run with no calls is a fact about it, not a lookup
    that failed.

    A call stored in an older shape is brought up to today's. Raises
    `RowUnreadable` for one that cannot be read: a conversation short of a turn
    would be replayed as one nobody had.
    """
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "SELECT id, call_type, target, shape, request, response, "
            "       input_tokens, output_tokens, at "
            "  FROM replay_log "
            " WHERE incident_id = %s "
            "ORDER BY seq",
            (incident_id,)
        )

        rows = cursor.fetchall()

    with reading_what_was_stored():
        return [_read_back(incident_id, row, shapes) for row in rows]


def _read_back(incident_id: str, row: dict[str, Any], shapes: Shapes) -> ReplayEntry:
    """One stored call, its two payloads brought up to today's shape together: a
    step may move a field from one to the other."""
    payloads = up_to_date(RECORDED_CALL, row.pop("shape"),
                          {"request": row.pop("request"), "response": row.pop("response")},
                          shapes)

    if not isinstance(payloads, dict):
        raise ValueError(f"a step left the call's payloads as {type(payloads).__name__}")

    return ReplayEntry.model_validate({**row, **payloads, "incident_id": incident_id})

