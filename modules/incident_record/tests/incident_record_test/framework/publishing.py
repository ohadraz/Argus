"""Events put on the log as a publisher puts them there."""

from __future__ import annotations

import psycopg
from incident_events import IncidentEvent
from incident_record.repository import events


def publish(conn: psycopg.Connection, *published: IncidentEvent) -> None:
    """Publishes events and lets them land, as every real publisher does."""
    for event in published:
        events.record(conn, event)

    conn.commit()
