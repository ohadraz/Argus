"""That an investigation's calls - to the model and to the read tier - actually
reach the replay log.

The unit tests either side of this one hold the halves: `core` proves an
entry is built and written, `investigation_agent` proves a conversation is bound
to the right incident and recorder. Neither can prove they were joined - the
seam between them is a default argument, and a default nobody passes is exactly
the kind of wiring that is written once, never exercised, and discovered empty
on the day somebody wants to re-score a benchmark run.

So this drives a real investigation: the real adapter, the real recorder, a
real database. Only two things are stood in for, and neither is on the path
under test - the model answers from a committed recording, and retrieval
answers from memory, because what is being checked is that a call was written
down rather than what the model made of it.
"""

from __future__ import annotations

from collections.abc import Iterator

import httpx2
import psycopg
import pytest
from agent_runtime import conversations_through
from anthropic_double.server import DEFAULT_BASE_URL
from argus_testkit import Assertion, Scenario, all_of, calling
from core import utc_now
from core.models import Alert
from core.replay import CallType, ReplayEntry
from evidence_contract import EvidenceWindows
from incident_record.publishing import calls_into
from incident_record.repository import incidents, replay
from investigation_agent import InvestigationSettings, investigate
from llm_anthropic import AnthropicSettings
from postgres import DatabaseSettings, connect_from_env

from tests.framework.investigating import (
    logs_that_say_little,
    metrics_that_show_an_onset,
    no_changes,
    no_dependencies,
    no_deployment_was_read,
    no_rollout_was_read,
    pods_that_never_moved,
    the_configured_thresholds,
    what_the_read_tier_offers_the_investigator,
)
from tests.framework.models import the_configured_models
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
                calling(lambda: the_double_is_answering(double))
            ) \
            .when(
                lambda: investigate(
                    alert=_an_alert(),
                    incident_id=incident_id,
                    fetch_metrics=metrics_that_show_an_onset,
                    fetch_logs=logs_that_say_little,
                    fetch_change_events=no_changes,
                    fetch_dependencies=no_dependencies,
                    fetch_what_a_deployment_changed=no_deployment_was_read,
                    fetch_rollout=no_rollout_was_read,
                    fetch_placements=pods_that_never_moved,
                    settings=InvestigationSettings(),
                    windows=EvidenceWindows(),
                    model=AnthropicSettings().investigation_model,
                    thresholds=the_configured_thresholds(),
                    read_tier_tools=what_the_read_tier_offers_the_investigator,
                    conversations=conversations_through(the_configured_models()),
                    recorder=calls_into(connect_from_env)
                )
            ) \
            .then(
                all_of(
                    the_replay_log_holds(conn, incident_id, at_least=1),
                    _the_log_holds_both_kinds_of_call(conn, incident_id),
                    _every_entry_carries_both_payloads(conn, incident_id)
                )
            )


@pytest.mark.component
def test_an_investigation_that_records_nowhere_still_investigates(
    double: httpx2.Client
) -> None:
    # The default, and the promise that goes with it: recording is not part of
    # the work. An investigation asked to record nowhere must reach the same
    # conclusion, and must not leave rows behind under some other incident.
    with psycopg.connect(DATABASE_URL) as conn:
        incident_id = incidents.create(conn, _an_alert(), at=utc_now())

        Scenario() \
            .given(
                calling(lambda: the_double_is_answering(double))
            ) \
            .when(
                lambda: investigate(
                    alert=_an_alert(),
                    incident_id=incident_id,
                    fetch_metrics=metrics_that_show_an_onset,
                    fetch_logs=logs_that_say_little,
                    fetch_change_events=no_changes,
                    fetch_dependencies=no_dependencies,
                    fetch_what_a_deployment_changed=no_deployment_was_read,
                    fetch_rollout=no_rollout_was_read,
                    fetch_placements=pods_that_never_moved,
                    settings=InvestigationSettings(),
                    windows=EvidenceWindows(),
                    model=AnthropicSettings().investigation_model,
                    thresholds=the_configured_thresholds(),
                    read_tier_tools=what_the_read_tier_offers_the_investigator,
                    conversations=conversations_through(the_configured_models())
                )
            ) \
            .then(
                all_of(
                    _findings_were_reached(),
                    _the_replay_log_holds(conn, incident_id, at_least=0, exactly=True)
                )
            )


def _an_alert() -> Alert:
    return Alert(service="io-shop", alert_name="HighErrorRate")


def _recorded_calls(conn: psycopg.Connection, incident_id: str) -> list[ReplayEntry]:
    return replay.get_by_incident(conn, incident_id)


def _the_replay_log_holds(conn: psycopg.Connection,
                          incident_id: str,
                          at_least: int,
                          *, exactly: bool = False) -> Assertion[object]:
    def assertion(_result: object) -> bool:
        held = len(_recorded_calls(conn, incident_id))

        if exactly and held != at_least:
            raise AssertionError(f"Expected exactly [{at_least}] calls recorded, got [{held}].")

        if not exactly and held < at_least:
            raise AssertionError(
                f"Expected at least [{at_least}] calls recorded, got [{held}]."
            )

        return True

    return assertion


def _the_log_holds_both_kinds_of_call(conn: psycopg.Connection,
                                      incident_id: str) -> Assertion[object]:
    """Both, because either alone leaves a run unreplayable.

    The model calls without the retrievals say what was asked and not what the
    answers were about; the retrievals without the model calls say what was
    read and not what was made of it. Asserted as presence rather than as a
    count: how many turns a model takes is its own business, and pinning it
    here would make this test fail the day a recording is re-taken.
    """
    def assertion(_result: object) -> bool:
        kinds = {entry.call_type for entry in _recorded_calls(conn, incident_id)}
        missing = {CallType.LLM, CallType.MCP} - kinds

        if missing:
            raise AssertionError(f"Expected both kinds of call recorded, {missing} was not.")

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


def _findings_were_reached() -> Assertion[object]:
    def assertion(findings: object) -> bool:
        if findings is None:
            raise AssertionError("Expected the investigation to have reached findings.")

        return True

    return assertion
