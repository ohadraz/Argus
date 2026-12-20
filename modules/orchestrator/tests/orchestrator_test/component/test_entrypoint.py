from __future__ import annotations

import logging
from typing import Any
from unittest.mock import create_autospec

import psycopg
import psycopg.sql
import pytest
from argus_testkit import an_error_was_raised, one_record_was_logged
from argus_testkit.assertions import Assertion, all_of
from argus_testkit.scenario import Scenario, attempting, calling
from core import get_settings, utc_now
from core.events import StatusChanged
from core.models import Alert, IncidentStatus
from core.stored import NewerShape
from core.telemetry import (
    ARGUS_INCIDENT_ID,
    ARGUS_INCIDENT_OUTCOME,
    ARGUS_INCIDENT_WALK_DURATION,
    ARGUS_INCIDENT_WALKS,
)
from incident_record.repository import events, incidents
from langgraph.checkpoint.base import BaseCheckpointSaver, CheckpointTuple, empty_checkpoint
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import StateSnapshot
from opentelemetry import trace
from orchestrator import entrypoint
from orchestrator.walk.state import (
    WALK_STATE_SHAPE,
    CandidateCursor,
    IncidentState,
    RoundEvidence,
    WhatWasLearnt,
)
from postgres import connect_from_env, reset_schema
from psycopg.rows import DictRow, dict_row

from orchestrator_test.framework.observing import Observed, attributes_of, observing

# The bounds a walk's traversal budget is derived from, where the case is about
# something else: the deployment's own defaults, stated - every walk here ends
# well inside the budget they give.
DONT_CARE_ROUNDS = 3
DONT_CARE_CANDIDATES = 4

# Where the schema job puts every table, LangGraph's among them.
THE_SCHEMA = "public"

# Where LangGraph's own setup is run to be compared against it, and dropped
# after.
A_SCRATCH_SCHEMA = "langgraph_setup"

# What the checkpointer holds on the thread of an incident never walked.
NOTHING: dict[str, Any] = {}

# The shape a release after this one saves a walk's state in.
A_NEWER_RELEASES_SHAPE = WALK_STATE_SHAPE + 1

# What it holds on the thread of a walk that stopped part-way - after the
# incident was mitigated, in the write-up, say.
SOME_WALK_PART_WAY = {"status": IncidentStatus.MITIGATED}


@pytest.mark.component
def test_a_walk_announces_the_investigation_before_the_graph_runs(
    a_clean_database: None
) -> None:
    # The incident stops being one nobody is on at the moment a worker takes
    # it, not at the moment the alert arrived. Asserted against the published
    # account as well as the status, because the gap between the incident's own
    # created_at and that line is what says how long it waited for a worker.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    a_graph = _a_graph_holding(NOTHING)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )
            ) \
            .then(all_of(
                _the_incident_is_investigating(conn, incident_id),
                _the_account_records_the_investigation_starting(conn, incident_id)
            ))


@pytest.mark.component
def test_a_walk_withdrawn_before_it_started_announces_no_investigation(
    a_clean_database: None
) -> None:
    # Withdrawn between the worker asking and the walk starting. The row stays
    # withdrawn, and the account must not say otherwise: a line announcing an
    # investigation of an incident nobody wants is one a reader would act on.
    dont_care_alert = Alert(service="muki-service", alert_name="HighErrorRate")
    a_graph = _a_graph_holding(NOTHING)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.withdraw(conn, incident_id, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )
            ) \
            .then(
                _the_account_never_says_it_was_taken_up(conn, incident_id)
            )


@pytest.mark.component
def test_a_walk_invokes_the_graph_on_the_incidents_own_thread(a_clean_database: None) -> None:
    # Half of what makes a resume a resume rather than a restart: the thread is
    # the incident, so the checkpointer answers with whatever that incident
    # already reached. A walk that invoked the graph on a fresh thread would
    # replay a whole investigation and call it recovery. The other half is the
    # input it is invoked with, below.
    dont_care_alert = Alert(service="buki-service", alert_name="HighErrorRate")
    a_graph = _a_graph_holding(NOTHING)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )
            ) \
            .then(all_of(
                _the_graph_was_invoked(a_graph),
                _the_thread_it_was_invoked_on_was(a_graph, incident_id),
                _the_state_it_started_from_is_the_incidents(a_graph, incident_id)
            ))


@pytest.mark.component
def test_a_walk_its_thread_already_holds_is_resumed_rather_than_started_again(
    a_clean_database: None
) -> None:
    # The run was requeued to try again, or taken from a worker that stopped.
    # Invoked with the incident's state again, the graph starts over from its
    # first node - investigating anew, and free to act on the world a second
    # time. Invoked with nothing, it goes on from the node it stopped in.
    dont_care_alert = Alert(service="buki-service", alert_name="HighErrorRate")
    a_graph = _a_graph_holding(SOME_WALK_PART_WAY)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )
            ) \
            .then(all_of(
                _the_thread_it_was_invoked_on_was(a_graph, incident_id),
                _it_went_on_from_where_it_stopped(a_graph)
            ))


@pytest.mark.component
def test_a_walk_that_stopped_part_way_through_a_real_graph_goes_on_from_where_it_stopped(
    a_clean_database: None
) -> None:
    # Against LangGraph itself, with a checkpointer of its own, because what
    # resumes a thread and what starts it over is LangGraph's to say - it said
    # the opposite of what this module assumed once, and an upgrade could say
    # something else again. Stopped in its second step and walked again, the
    # graph runs that step again and never the first.
    dont_care_alert = Alert(service="buki-service", alert_name="HighErrorRate")
    ran: list[str] = []
    a_graph = _a_two_step_graph_stopping_once_in_its_second(ran)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                calling(attempting(lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )))
            ) \
            .when(
                lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )
            ) \
            .then(
                _the_steps_that_ran_were(ran, ["first", "second", "second"])
            )


@pytest.mark.component
def test_a_walk_a_newer_argus_saved_is_left_where_that_one_took_it(
    a_clean_database: None
) -> None:
    # During an upgrade workers of both releases claim runs. A field the newer
    # one added to the state is one LangGraph drops in silence, so a worker
    # that went on from here would save the walk back without it.
    dont_care_alert = Alert(service="buki-service", alert_name="HighErrorRate")
    ran: list[str] = []
    a_graph = _a_two_step_graph_stopping_once_in_its_second(ran)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                calling(attempting(lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    state_shape=A_NEWER_RELEASES_SHAPE,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )))
            ) \
            .when(
                attempting(lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                ))
            ) \
            .then(all_of(
                an_error_was_raised(NewerShape),
                _the_steps_that_ran_were(ran, ["first", "second"])
            ))


@pytest.mark.component
def test_a_newer_walk_is_said_to_be_newer_where_its_state_cannot_be_read(
    a_clean_database: None
) -> None:
    # A word this release does not know fails the state as one nobody can read,
    # which is never tried again. So the shape is asked before the state is.
    dont_care_alert = Alert(service="muki-service", alert_name="HighErrorRate")
    a_graph = _a_graph_whose_state_cannot_be_read(saved_in=A_NEWER_RELEASES_SHAPE)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                attempting(lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                ))
            ) \
            .then(all_of(
                an_error_was_raised(NewerShape),
                _the_account_never_says_it_was_taken_up(conn, incident_id)
            ))


@pytest.mark.component
def test_a_walk_an_older_argus_saved_is_resumed(a_clean_database: None) -> None:
    # The other half of an upgrade: the newer worker takes the walk on, and
    # what it saves from there is its own to read.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    ran: list[str] = []
    a_graph = _a_two_step_graph_stopping_once_in_its_second(ran)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                calling(attempting(lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )))
            ) \
            .when(
                lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    state_shape=A_NEWER_RELEASES_SHAPE,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )
            ) \
            .then(all_of(
                _the_steps_that_ran_were(ran, ["first", "second", "second"]),
                _the_walk_is_now_saved_in(a_graph, incident_id, A_NEWER_RELEASES_SHAPE)
            ))


@pytest.mark.component
def test_a_walk_saved_before_shapes_were_kept_is_resumed(a_clean_database: None) -> None:
    # Saved by the graph itself, as a release that kept no shape saved it.
    some_alert = Alert(service="buki-service", alert_name="HighErrorRate")
    ran: list[str] = []
    a_graph = _a_two_step_graph_stopping_once_in_its_second(ran)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                calling(attempting(lambda: a_graph.invoke(
                    _a_state_just_begun(incident_id, some_alert),
                    {"configurable": {"thread_id": incident_id}}
                )))
            ) \
            .when(
                lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )
            ) \
            .then(
                _the_steps_that_ran_were(ran, ["first", "second", "second"])
            )


@pytest.mark.component
def test_a_resumed_walk_leaves_its_incident_where_the_walk_had_taken_it(
    a_clean_database: None
) -> None:
    # Mitigated before the write-up stopped. Announcing an investigation again
    # would move the incident back to `investigating`, and a walk that goes on
    # from the write-up never moves it on from there.
    dont_care_alert = Alert(service="buki-service", alert_name="HighErrorRate")
    a_graph = _a_graph_holding(SOME_WALK_PART_WAY)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.transition(conn, incident_id, IncidentStatus.MITIGATED, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )
            ) \
            .then(all_of(
                _the_incident_is(conn, incident_id, IncidentStatus.MITIGATED),
                _the_account_never_says_it_was_taken_up(conn, incident_id)
            ))


@pytest.mark.component
def test_a_walk_waiting_at_a_step_its_graph_does_not_have_fails_rather_than_finishes(
    a_clean_database: None
) -> None:
    # A step one release has and another does not, whichever way round. LangGraph
    # finds nothing to run and returns, and a run settled as finished would
    # leave the incident mid-walk for good, with nobody on it and the same rule
    # firing again joining it. Failed, a person is given it.
    dont_care_alert = Alert(service="buki-service", alert_name="HighErrorRate")
    ran: list[str] = []
    a_graph = _a_two_step_graph_stopping_once_in_its_second(ran)
    without_that_step = _a_graph_of_one_other_step(ran, over=a_graph.checkpointer)
    observed = observing()

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                calling(attempting(lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )))
            ) \
            .when(
                attempting(lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: without_that_step,
                    meter=observed.meter,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                ))
            ) \
            .then(all_of(
                an_error_was_raised(entrypoint.WalkStoppedShort),
                _the_steps_that_ran_were(ran, ["first", "second"]),
                _one_walk_counted(observed, ended=entrypoint.WALK_FAILED_OUTCOME)
            ))


@pytest.mark.component
def test_a_walk_is_one_span_the_graph_runs_inside(a_clean_database: None) -> None:
    # The root of the walk's trace. Every step's span hangs from it, and so
    # every model call and tool call the walk made - which is what lets a
    # reader start from an incident and see the whole of what Argus did.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    a_graph = _a_graph_holding(NOTHING)
    a_walk = _a_walk_ending_at(IncidentStatus.MITIGATED)
    a_graph.invoke.side_effect = a_walk
    observed = observing()

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    tracer=observed.tracer, meter=observed.meter,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )
            ) \
            .then(all_of(
                _the_walk_span_names(observed, incident_id),
                _the_graph_ran_inside_the_walk_span(observed, a_walk)
            ))


@pytest.mark.component
def test_a_walk_is_counted_and_timed_by_how_the_incident_ended(
    a_clean_database: None
) -> None:
    # On an injected clock, so the duration is exact rather than however long
    # a mocked graph took to return.
    dont_care_alert = Alert(service="buki-service", alert_name="HighErrorRate")
    a_graph = _a_graph_holding(NOTHING)
    a_graph.invoke.side_effect = _a_walk_ending_at(IncidentStatus.ESCALATED)
    some_seconds_walked = 42.5
    observed = observing()

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    tracer=observed.tracer, meter=observed.meter,
                    clock=_a_clock_reading(0.0, some_seconds_walked),
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )
            ) \
            .then(all_of(
                _one_walk_counted(observed, ended="escalated"),
                _one_walk_timed(observed, ended="escalated", seconds=some_seconds_walked)
            ))


@pytest.mark.component
def test_a_walk_is_logged_as_it_starts_and_as_it_ends(
    a_clean_database: None, caplog: pytest.LogCaptureFixture
) -> None:
    # How the incident ended and how long it took, on the line that says so -
    # the two things asked of every walk afterwards.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    a_graph = _a_graph_holding(NOTHING)
    a_graph.invoke.side_effect = _a_walk_ending_at(IncidentStatus.ESCALATED)
    some_seconds_walked = 42.5

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                calling(lambda: caplog.set_level(logging.INFO)),
                incident_id
            ) \
            .when(
                lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    clock=_a_clock_reading(0.0, some_seconds_walked),
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )
            ) \
            .then(all_of(
                one_record_was_logged(caplog, "orchestrator.entrypoint", logging.INFO,
                                      "walk started"),
                one_record_was_logged(caplog, "orchestrator.entrypoint", logging.INFO,
                                      "walk ended",
                                      values={"outcome": "escalated",
                                              "duration_s": some_seconds_walked})
            ))


@pytest.mark.component
def test_the_schema_holds_the_checkpointers_tables_as_its_own_setup_would_leave_them(
    postgres: None
) -> None:
    # The graph is compiled against tables the schema job made, and never sets
    # them up itself: a worker applying DDL would be a service doing the job's
    # work, and an unfenced one. So the job's copy has to be what LangGraph's
    # own setup makes - and the day an upgrade adds a step, this says so before
    # a walk finds out.
    with connect_from_env() as conn:
        Scenario() \
            .given(
                calling(lambda: reset_schema(conn))
            ) \
            .when(
                lambda: (_the_checkpoint_tables_in(conn, THE_SCHEMA),
                         _the_checkpoint_tables_as_its_own_setup_leaves_them())
            ) \
            .then(
                _the_same_tables()
            )


def _the_checkpoint_tables_as_its_own_setup_leaves_them() -> dict[str, list[Any]]:
    """LangGraph's own setup, run in a schema of its own and described, and the
    schema dropped after."""
    with psycopg.connect(get_settings().database_url, autocommit=True) as conn:
        conn.execute(f"DROP SCHEMA IF EXISTS {A_SCRATCH_SCHEMA} CASCADE")
        conn.execute(f"CREATE SCHEMA {A_SCRATCH_SCHEMA}")

        try:
            with psycopg.Connection[DictRow].connect(
                get_settings().database_url, autocommit=True, prepare_threshold=0,
                row_factory=dict_row, options=f"-c search_path={A_SCRATCH_SCHEMA}"
            ) as its_own:
                PostgresSaver(its_own).setup()

            return _the_checkpoint_tables_in(conn, A_SCRATCH_SCHEMA)
        finally:
            conn.execute(f"DROP SCHEMA {A_SCRATCH_SCHEMA} CASCADE")


def _the_checkpoint_tables_in(conn: psycopg.Connection, schema: str) -> dict[str, list[Any]]:
    """Every column, key and index of the checkpointer's tables in `schema`, and
    the steps of LangGraph's setup the schema says were applied - each spelt
    without the schema's name, so two schemas can be compared."""
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT table_name, column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name LIKE 'checkpoint%%' "
            "ORDER BY table_name, column_name", (schema,)
        )
        columns = cursor.fetchall()
        cursor.execute(
            "SELECT tablename, indexname, replace(indexdef, %s, '') FROM pg_indexes "
            "WHERE schemaname = %s AND tablename LIKE 'checkpoint%%' "
            "ORDER BY tablename, indexname", (f"{schema}.", schema)
        )
        indexes = cursor.fetchall()
        cursor.execute(
            psycopg.sql.SQL("SELECT v FROM {}.checkpoint_migrations ORDER BY v").format(
                psycopg.sql.Identifier(schema)
            )
        )
        applied = cursor.fetchall()

    return {"columns": columns, "indexes": indexes, "applied": applied}


def _the_same_tables() -> Assertion[Any]:
    def assertion(ours_then_theirs: Any) -> bool:
        ours, theirs = ours_then_theirs
        differing = [part for part in theirs if ours[part] != theirs[part]]

        if differing:
            raise AssertionError(
                f"Expected the schema's checkpoint tables as LangGraph's own setup leaves "
                f"them; they differ in {differing}. Ours: "
                f"{ {part: ours[part] for part in differing} }; LangGraph's: "
                f"{ {part: theirs[part] for part in differing} }."
            )

        return True

    return assertion


def _the_state_it_started_from_is_the_incidents(a_graph: Any,
                                                incident_id: str) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        state = a_graph.invoke.call_args.args[0]

        if state.incident_id != incident_id:
            raise AssertionError(
                f"Expected the walk to start from incident [{incident_id}]'s own "
                f"state, got [{state.incident_id}]."
            )

        return True

    return assertion


def _the_thread_it_was_invoked_on_was(a_graph: Any, incident_id: str) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        thread_id = a_graph.invoke.call_args.kwargs["config"]["configurable"]["thread_id"]

        if thread_id != incident_id:
            raise AssertionError(
                f"Expected the graph to be invoked on the incident's own thread "
                f"[{incident_id}], got [{thread_id}]."
            )

        return True

    return assertion


def _the_graph_was_invoked(a_graph: Any) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        if not a_graph.invoke.called:
            raise AssertionError("Expected the walk to invoke the graph, it did not.")

        return True

    return assertion


def _the_account_records_the_investigation_starting(conn: psycopg.Connection,
                                                    incident_id: str) -> Assertion[None]:
    """The one line this step is responsible for.

    Not the alert arriving: that is published by the intake, and this case
    creates its incident directly to get at the entrypoint on its own. What is
    under test is that taking a run up is accounted for at all - a walk that
    started silently leaves a reader looking at an incident that was
    acknowledged and then simply changed.
    """
    def assertion(_result: None) -> bool:
        moves = [event.to_status
                 for event in events.get_by_incident(conn, incident_id)
                 if isinstance(event, StatusChanged)]

        if moves != [IncidentStatus.INVESTIGATING]:
            raise AssertionError(
                f"Expected the account to record the start of the investigation "
                f"[{IncidentStatus.INVESTIGATING}], got {moves}.")

        return True

    return assertion


def _the_incident_is_investigating(conn: psycopg.Connection,
                                   incident_id: str) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        incident = incidents.get(conn, incident_id)

        if incident is None:
            raise AssertionError(f"No incident found with id [{incident_id}].")

        if incident.status != IncidentStatus.INVESTIGATING:
            raise AssertionError(
                f"Expected a claimed run to leave its incident "
                f"[{IncidentStatus.INVESTIGATING}], got [{incident.status}]."
            )

        return True

    return assertion


def _the_account_never_says_it_was_taken_up(conn: psycopg.Connection,
                                            incident_id: str) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        moves = [event.to_status
                 for event in events.get_by_incident(conn, incident_id)
                 if isinstance(event, StatusChanged)]

        if IncidentStatus.INVESTIGATING in moves:
            raise AssertionError(
                f"Expected the account to announce no investigation, got {moves}.")

        return True

    return assertion


def _the_incident_is(conn: psycopg.Connection,
                     incident_id: str,
                     expected: IncidentStatus) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        incident = incidents.get(conn, incident_id)
        found = None if incident is None else incident.status

        if found != expected:
            raise AssertionError(
                f"Expected incident [{incident_id}] still [{expected}] once its walk was "
                f"resumed, got [{found}]."
            )

        return True

    return assertion


def _it_went_on_from_where_it_stopped(a_graph: Any) -> Assertion[Any]:
    """Invoked with no input, which is what LangGraph resumes a thread on - any
    input starts the graph again from its first node."""
    def assertion(_result: Any) -> bool:
        given = a_graph.invoke.call_args.args[0]

        if given is not None:
            raise AssertionError(
                f"Expected the walk resumed with no input, and it was invoked with "
                f"[{given!r}], which starts it over."
            )

        return True

    return assertion


def _a_two_step_graph_stopping_once_in_its_second(
    ran: list[str]
) -> CompiledStateGraph[IncidentState]:
    """A real graph of two steps over the walk's own state, checkpointed in
    memory, whose second step raises the first time it runs - each step
    noting in `ran` that it did."""
    stopped: list[bool] = []

    # `state` for LangGraph's node protocol, which calls a node's parameter so.
    def first(state: IncidentState) -> dict[str, Any]:
        ran.append("first")

        return {}

    def second(state: IncidentState) -> dict[str, Any]:
        ran.append("second")

        if not stopped:
            stopped.append(True)
            raise RuntimeError("the model could not be reached for now")

        return {"status": IncidentStatus.MITIGATED}

    graph = StateGraph(IncidentState)
    graph.add_node("first", first)
    graph.add_node("second", second)
    graph.add_edge(START, "first")
    graph.add_edge("first", "second")
    graph.add_edge("second", END)

    return graph.compile(checkpointer=InMemorySaver())


def _the_steps_that_ran_were(ran: list[str], expected: list[str]) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        if ran != expected:
            raise AssertionError(
                f"Expected the steps {expected} across the walk and its resumption, and "
                f"{ran} ran."
            )

        return True

    return assertion


def _a_graph_holding(values: dict[str, Any]) -> Any:
    """A compiled graph whose checkpointer holds `values` on every thread -
    nothing at all for an incident never walked - and which walks to an ending."""
    a_graph = create_autospec(CompiledStateGraph, instance=True)
    a_graph.invoke.return_value = {"status": IncidentStatus.MITIGATED}
    a_graph.get_state.return_value = StateSnapshot(
        values=values, next=(), config={}, metadata=None, created_at=None,
        parent_config=None, tasks=(), interrupts=()
    )

    return a_graph


def _a_graph_of_one_other_step(ran: list[str],
                               over: Any) -> CompiledStateGraph[IncidentState]:
    """A real graph over the checkpointer `over`, whose one step is one no walk
    saved there has heard of."""
    # `state` for LangGraph's node protocol, which calls a node's parameter so.
    def renamed(state: IncidentState) -> dict[str, Any]:
        ran.append("renamed")

        return {"status": IncidentStatus.MITIGATED}

    graph = StateGraph(IncidentState)
    graph.add_node("renamed", renamed)
    graph.add_edge(START, "renamed")
    graph.add_edge("renamed", END)

    return graph.compile(checkpointer=over)


def _a_graph_whose_state_cannot_be_read(*, saved_in: int) -> Any:
    """A compiled graph holding, on every thread, a walk saved in the shape
    `saved_in` whose state fails to load - as one holding a word the release
    reading it does not know does."""
    a_checkpointer = create_autospec(BaseCheckpointSaver, instance=True)
    a_checkpointer.get_tuple.return_value = CheckpointTuple(
        config={}, checkpoint=empty_checkpoint(), metadata=_kept_beside(saved_in)
    )
    a_graph = create_autospec(CompiledStateGraph, instance=True)
    a_graph.checkpointer = a_checkpointer
    a_graph.get_state.side_effect = ValueError("[handed-over] is not a valid IncidentStatus")

    return a_graph


def _kept_beside(shape: int) -> Any:
    """What LangGraph keeps beside a state saved in `shape`. Spelt out rather
    than shared with the code: it is in every walk already saved, so renaming
    it there would read each of them as saved before shapes were kept."""
    return {"state_shape": shape}


def _a_state_just_begun(incident_id: str, alert: Alert) -> IncidentState:
    return IncidentState(
        incident_id=incident_id, alert=alert, status=IncidentStatus.INVESTIGATING,
        cursor=CandidateCursor(), evidence=RoundEvidence(), history=WhatWasLearnt(),
        action=None, ending=None
    )


def _the_walk_is_now_saved_in(a_graph: CompiledStateGraph[IncidentState],
                              incident_id: str,
                              expected: int) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        beside = a_graph.get_state({"configurable": {"thread_id": incident_id}}).metadata
        shape = dict(beside or {}).get("state_shape")

        if shape != expected:
            raise AssertionError(
                f"Expected the walk saved in shape [{expected}] once the newer release "
                f"had taken it on, got [{shape}]."
            )

        return True

    return assertion


class _AWalkEndingAt:
    """A graph's `invoke` that ends at `status`, remembering the span it ran inside.

    What LangGraph hands back for a Pydantic state is a mapping of its fields,
    so that is what this returns. An object rather than a function, because
    what it saw has to be read back once the walk is over.
    """

    def __init__(self, status: IncidentStatus) -> None:
        self._status = status
        self.ran_inside: int | None = None

    def __call__(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
        self.ran_inside = trace.get_current_span().get_span_context().span_id

        return {"status": self._status}


def _a_walk_ending_at(status: IncidentStatus) -> _AWalkEndingAt:
    return _AWalkEndingAt(status)


def _a_clock_reading(*seconds: float) -> Any:
    """A clock that reads each of these in turn, so a duration is exact."""
    readings = iter(seconds)

    def clock() -> float:
        return next(readings)

    return clock


def _the_walk_span_names(observed: Observed, incident_id: str) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        span = observed.only_span()
        said = (span.name, (span.attributes or {}).get(ARGUS_INCIDENT_ID))

        if said != ("walk", incident_id):
            raise AssertionError(
                f"Expected one span named [walk] for incident [{incident_id}], "
                f"and it was (name, incident) {said}."
            )

        return True

    return assertion


def _the_graph_ran_inside_the_walk_span(observed: Observed,
                                        the_walk: _AWalkEndingAt) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        walk = observed.only_span().get_span_context()
        ran_inside = the_walk.ran_inside

        if walk is None or ran_inside != walk.span_id:
            raise AssertionError(
                f"Expected the graph to run inside the walk's span "
                f"[{walk.span_id if walk is not None else None}], and it ran inside "
                f"[{ran_inside}]."
            )

        return True

    return assertion


def _one_walk_counted(observed: Observed, ended: str) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        counted = [(attributes_of(point), point.value)
                   for point in observed.counter_points_of(ARGUS_INCIDENT_WALKS)]

        if counted != [({ARGUS_INCIDENT_OUTCOME: ended}, 1)]:
            raise AssertionError(
                f"Expected one walk counted as [{ended}], and the count was {counted}."
            )

        return True

    return assertion


def _one_walk_timed(observed: Observed, ended: str, seconds: float) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        timed = [(attributes_of(point), point.count, point.sum)
                 for point in observed.histogram_points_of(ARGUS_INCIDENT_WALK_DURATION)]

        if timed != [({ARGUS_INCIDENT_OUTCOME: ended}, 1, seconds)]:
            raise AssertionError(
                f"Expected one walk timed at [{seconds}]s as [{ended}], and the "
                f"timings were {timed}."
            )

        return True

    return assertion
