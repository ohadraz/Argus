"""What other tools call an incident, written down and found again.

A tool's later word about an incident - a person resolving it in the paging
tool that woke them - arrives carrying that tool's names for it and none of
Argus's. What this owes its readers is that a name, once given to an incident,
finds that incident - and, for the kinds below that are shared, every other
incident holding it - and that a name nobody gave finds nothing.

Names are never moved, only added. Most are one incident's alone, and one
already held is the same name arriving again - a webhook delivered twice - so
the incident that had it keeps it. Three kinds are shared by design (see the
schema), because the tools handing them out cannot tell Argus's incidents
apart, and a name of those kinds finds every incident holding it.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final

import psycopg
from core.models import RecordedReference, Reference
from psycopg.rows import dict_row

from incident_record.incident import IncidentStanding
from incident_record.repository.rows import where_it_stands

_GIVE_A_NAME: Final = (
    "INSERT INTO incident_reference (incident_id, source, kind, value) "
    "VALUES (%s, %s, %s, %s) "
    "ON CONFLICT DO NOTHING"
)


def add(conn: psycopg.Connection,
        incident_id: str,
        references: Iterable[Reference]) -> None:
    """Gives the incident these names, leaving any name already held where it
    is.

    No commit: the caller's transaction is the one the names belong to. An
    alert's names are written with the incident they open, and an incident
    whose names arrived without it would be names for nothing.

    A conflict on any of the table's keys writes nothing, not only on the name
    itself: an incident's second thread in a channel is a name nobody holds,
    and the first thread still stands.
    """
    with conn.cursor() as cursor:
        cursor.executemany(
            _GIVE_A_NAME,
            [
                (incident_id, reference.source, reference.kind, reference.value)
                for reference in references
            ]
        )


def get_values_for(conn: psycopg.Connection, incident_id: str, kind: str) -> list[str]:
    """Every name of this kind the incident is known by.

    The other direction from `get_incidents_by_values`: what Argus asks another
    tool with, where nothing has linked the tool's own incident to this one yet.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT value FROM incident_reference "
            " WHERE incident_id = %s AND kind = %s "
            " ORDER BY recorded_at, value",
            (incident_id, kind)
        )

        return [str(value) for (value,) in cursor.fetchall()]


def get_first_by_kind(conn: psycopg.Connection,
                      incident_id: str,
                      kind: str) -> RecordedReference | None:
    """The first name of this kind the incident was given, and when - `None`
    where it holds none.

    When rather than only what, because for some kinds the giving is the fact:
    a thread is written down once the chat platform accepted the line that
    opened it, and nothing else records that a line was said.
    """
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT source, value, recorded_at FROM incident_reference "
            " WHERE incident_id = %s AND kind = %s "
            " ORDER BY recorded_at, value "
            " LIMIT 1",
            (incident_id, kind)
        )
        row = cursor.fetchone()

    if row is None:
        return None

    source, value, recorded_at = row

    return RecordedReference(reference=Reference(source=source, kind=kind, value=value),
                             recorded_at=recorded_at)


def get_incidents_by_values(conn: psycopg.Connection,
                            kind: str,
                            values: Iterable[str]) -> list[IncidentStanding]:
    """Every incident holding any of these names of this kind, in no order.

    Several values because a tool hands back every name its own incident
    carries, and only one of them need be Argus's. Matched within a kind, never
    across: two tools can hand out the same string, and a name matched without
    its kind reaches whichever incident happens to share a spelling.

    Any source, though. The kind says what the name is for - a key stamped on
    what was sent to a paging tool - and the paging tool cannot know which
    monitor stamped it.

    Every holder rather than one, because some kinds have several: every
    firing of an alert group pages under the group's one key. Which of them a
    tool meant is the caller's to decide - from when each was going on, which
    is why each comes back with its life - and a lookup that picked one would
    decide it by whichever row the database happened to read first.

    Where each stands, not each whole: nothing the caller decides by is in the
    stored alert, and an incident whose alert cannot be read is still the one
    a person's word about it reaches.

    Raises `NewerShape` where one of them stands at a status this reader does
    not know: left out, the caller would decide among the others as though it
    were not there.
    """
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "SELECT id, status, created_at, ended_at "
            "  FROM incident "
            " WHERE id IN (SELECT incident_id FROM incident_reference "
            "               WHERE kind = %s AND value = ANY(%s))",
            (kind, list(values))
        )
        rows = cursor.fetchall()

    return [where_it_stands(row) for row in rows]
