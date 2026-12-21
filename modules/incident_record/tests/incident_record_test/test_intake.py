"""How deliveries for one service wait for one another while intake writes an
incident: only until the write commits.

A process keeps its connections between requests, so a wait held until the
connection closed would leave every later delivery for the service waiting on
a connection nobody is using.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
import pytest
from argus_testkit import Assertion, Scenario
from core.models import Alert
from incident_record import events_into_connection, start_incident
from postgres import Connections, connect_from_env


@pytest.mark.integration
def test_deliveries_wait_for_one_another_only_until_the_write_commits() -> None:
    # A process keeps its connections between requests. A wait held until the
    # connection closed would leave every later delivery for the service
    # waiting on a connection nobody is using.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate", rule="some-rule")

    with connect_from_env() as kept:
        Scenario() \
            .given(
                some_alert
            ) \
            .when(
                lambda: start_incident(some_alert, _always(kept), events_into_connection)
            ) \
            .then(
                _it_holds_no_lock(kept)
            )


def _always(conn: psycopg.Connection) -> Connections:
    """Connections that hand out `conn` every time and never close it, as a
    process's pool keeps its own."""
    @contextmanager
    def lending() -> Iterator[psycopg.Connection]:
        yield conn

    return lending


def _it_holds_no_lock(conn: psycopg.Connection) -> Assertion[str]:
    def assertion(_incident_id: str) -> bool:
        with connect_from_env() as looking, looking.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = %s",
                (conn.info.backend_pid,)
            )
            held = cursor.fetchone()

        if held is None or held[0] != 0:
            raise AssertionError(
                f"Expected the connection the incident was opened on to hold no "
                f"advisory lock once its write committed; it holds "
                f"[{held[0] if held is not None else 'unknown'}]."
            )

        return True

    return assertion
