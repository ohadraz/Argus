"""That an investigation's calls to the model actually reach the replay log.

The unit tests either side of this one hold the halves: `core` proves an
entry is built and written, `investigation_agent` proves a conversation is bound
to the right incident and recorder. Neither can prove they were joined - the
seam between them is the recorder an agent is built with, which is exactly
the kind of wiring that is written once, never exercised, and discovered empty
on the day somebody wants to re-score a benchmark run.

So this drives a real investigation: the real adapter, the real recorder, a
real database. Only two things are stood in for, and neither is on the path
under test - the model answers from a committed recording, and retrieval
answers from memory, because what is being checked is that a call was written
down rather than what the model made of it. What the tier's calls leave in the
log is filed by the client that makes them, and is joined to the database in
`test_a_change_nobody_can_account_for`.
"""

from __future__ import annotations

from collections.abc import Iterator

import httpx2
import psycopg
import pytest
from anthropic_double.server import DEFAULT_BASE_URL
from argus_testkit import Assertion, Scenario, all_of, calling
from core import utc_now
from core.models import Alert
from core.replay import CallType, ReplayEntry
from incident_record import calls_into
from incident_record.repository import incidents, replay
from postgres import DatabaseSettings, connect_from_env

from tests.framework.investigating import an_investigator, asked_with
from tests.framework.recordings import RECORDED_TOOL_USE_TURN, the_double_is_answering

DATABASE_URL = DatabaseSettings().database_url


@pytest.fixture
def double() -> Iterator[httpx2.Client]:
    with httpx2.Client(base_url=DEFAULT_BASE_URL, timeout=30.0) as control:
        control.post("/double-control/reset").raise_for_status()
        control.post(
            "/double-control/seed",
            json={"recording": RECORDED_TOOL_USE_TURN, "repeat": None}
        ).raise_for_status()
        yield control
        control.post("/double-control/reset").raise_for_status()


@pytest.mark.component
def test_an_investigations_calls_reach_the_replay_log(
    double: httpx2.Client
) -> None:
    # One row at least, for this incident, naming a model call - and carrying
    # both payloads, because an entry that reached the table with an empty
    # request is a row that satisfies a count and replays nothing.
    with psycopg.connect(DATABASE_URL) as conn:
        incident_id = incidents.create(conn, _an_alert(), at=utc_now())
        conn.commit()  # the recorder writes on a connection of its own
        the_replay_log_holds = _the_replay_log_holds

        Scenario() \
            .given(
                the_investigator := an_investigator(recorder=calls_into(connect_from_env)),
                calling(lambda: the_double_is_answering(double))
            ) \
            .when(
                lambda: the_investigator.investigate(_an_alert(), incident_id, **asked_with())
            ) \
            .then(
                all_of(
                    the_replay_log_holds(conn, incident_id, at_least=1),
                    _the_log_holds_model_calls_alone(conn, incident_id),
                    _every_entry_carries_both_payloads(conn, incident_id)
                )
            )


def _an_alert() -> Alert:
    return Alert(service="io-shop", alert_name="HighErrorRate")


def _recorded_calls(conn: psycopg.Connection, incident_id: str) -> list[ReplayEntry]:
    return replay.get_by_incident(conn, incident_id)


def _the_replay_log_holds(conn: psycopg.Connection,
                          incident_id: str,
                          at_least: int) -> Assertion[object]:
    def assertion(_result: object) -> bool:
        held = len(_recorded_calls(conn, incident_id))

        if held < at_least:
            raise AssertionError(
                f"Expected at least [{at_least}] calls recorded, got [{held}]."
            )

        return True

    return assertion


def _the_log_holds_model_calls_alone(conn: psycopg.Connection,
                                     incident_id: str) -> Assertion[object]:
    """That the agent files what it asked the model and nothing it read: a read
    is filed by the client that asks the tier, and one the agent filed too would
    be in the log twice."""
    def assertion(_result: object) -> bool:
        kinds = {entry.call_type for entry in _recorded_calls(conn, incident_id)}

        if kinds != {CallType.LLM}:
            raise AssertionError(f"Expected model calls alone recorded, got {kinds}.")

        return True

    return assertion


def _every_entry_carries_both_payloads(conn: psycopg.Connection,
                                       incident_id: str) -> Assertion[object]:
    """That what was written down could stand in for the call.

    An entry with an empty request or response satisfies a row count and
    replays nothing, which is the failure this whole table exists to prevent.
    """
    def assertion(_result: object) -> bool:
        empty = [
            entry.id
            for entry in _recorded_calls(conn, incident_id)
            if not entry.request or not entry.response
        ]

        if empty:
            raise AssertionError(f"Expected every entry to carry both payloads, {empty} did not.")

        return True

    return assertion
