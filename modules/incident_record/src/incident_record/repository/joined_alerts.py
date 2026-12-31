"""The alerts of other rules that joined an incident, each kept with it until the
incident's run settles.

A rule has one alert kept at a time: one that fires again takes the place of the one
kept, so what is taken up at the end is the rule's latest word. Kept on however the
incident ended, since the run is what settles it: until then a rule firing again belongs
here, and opens nothing.

Nothing here commits. An alert is kept with the line that says it joined, and settled with
the run and with whatever incident takes it up.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import psycopg
from core.models import Alert
from core.stored import Shapes, Unreadable, up_to_date
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from incident_record.incident import JoinedAlert, KeptAlert
from incident_record.repository.shapes import ALERT, RECORD_SHAPES


def keep(conn: psycopg.Connection, incident_id: str, alert: Alert, *, at: datetime) -> None:
    """Keeps `alert`, which names a rule and arrived `at`, with the incident it joined.

    Refused by the database where the incident has an alert of that rule unsettled:
    that one's place is taken (`replace`)."""
    conn.execute(
        "INSERT INTO joined_alert (incident_id, alert_rule, alert_payload, shape, "
        "                          joined_at, received_at) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (incident_id, alert.rule, Jsonb(alert.model_dump(mode="json")),
         RECORD_SHAPES.current(ALERT), at, at)
    )


def replace(conn: psycopg.Connection, kept_id: str, alert: Alert, *, at: datetime) -> None:
    """Has `alert`, which arrived `at`, take the place of the one kept. When its rule
    first joined stands."""
    conn.execute(
        "UPDATE joined_alert SET alert_payload = %s, shape = %s, received_at = %s "
        " WHERE id = %s",
        (Jsonb(alert.model_dump(mode="json")), RECORD_SHAPES.current(ALERT), at, kept_id)
    )


def get_unsettled_by_rule_and_service(conn: psycopg.Connection,
                                      rule: str,
                                      service: str) -> KeptAlert | None:
    """The unsettled alert of `rule` kept with an incident of `service`, if any -
    whether or not that incident has ended.

    There is one at most, since a rule that has one never joins or opens another
    incident on the service. The alert itself is not read."""
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "SELECT kept.id::text AS id, kept.incident_id::text AS incident_id "
            "  FROM joined_alert kept JOIN incident ON incident.id = kept.incident_id "
            " WHERE kept.alert_rule = %s "
            "   AND incident.alert_service = %s "
            "   AND kept.settled_at IS NULL",
            (rule, service)
        )
        row = cursor.fetchone()

    return KeptAlert(**row) if row is not None else None


def get_unsettled_by_incident(conn: psycopg.Connection,
                              incident_id: str,
                              shapes: Shapes = RECORD_SHAPES) -> list[JoinedAlert]:
    """The alerts that joined the incident and are not settled, in the order their
    rules joined, each brought up to the shapes `shapes` are at.

    One that cannot be read is there with what stopped it in its place: its rule is known
    all the same, and somebody has to be told that it was not followed up."""
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "SELECT id::text AS id, alert_rule, received_at, alert_payload, shape "
            "  FROM joined_alert "
            " WHERE incident_id = %s AND settled_at IS NULL "
            "ORDER BY joined_at, alert_rule",
            (incident_id,)
        )
        rows = cursor.fetchall()

    return [JoinedAlert(id=row["id"], rule=row["alert_rule"], received_at=row["received_at"],
                        alert=_the_alert_of(row, shapes))
            for row in rows]


def settle(conn: psycopg.Connection,
           kept_id: str,
           *,
           at: datetime,
           taken_up_by: str | None = None) -> None:
    """Writes down that what became of the alert was decided `at` that moment, and which
    incident goes on with it, where one does."""
    conn.execute(
        "UPDATE joined_alert SET settled_at = %s, taken_up_by = %s WHERE id = %s",
        (at, taken_up_by, kept_id)
    )


def _the_alert_of(row: dict[str, Any], shapes: Shapes) -> Alert | Unreadable:
    """The alert a row holds, or what stopped it being read.

    Any failure, not a list of them, for the reason `core.stored.up_to_date` gives."""
    try:
        return Alert.model_validate(up_to_date(ALERT, row["shape"], row["alert_payload"], shapes))
    except Exception as failure:
        return Unreadable.of(failure)
