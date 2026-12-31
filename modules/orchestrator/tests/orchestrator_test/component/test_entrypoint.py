from __future__ import annotations

import logging
from typing import Any, override
from unittest.mock import create_autospec

import psycopg
import pytest
from argus_testkit import (
    a_clock_reading,
    an_error_was_raised,
    one_record_was_logged,
    the_same_error_reached_the_caller,
)
from argus_testkit.assertions import Assertion, all_of
from argus_testkit.scenario import Scenario, attempting, calling
from core import RunLost, utc_now
from core.models import Alert, IncidentStatus
from core.stored import FIRST_SHAPE, NewerShape
from core.telemetry import (
    ARGUS_INCIDENT_ID,
    ARGUS_INCIDENT_OUTCOME,
    ARGUS_INCIDENT_WALK_DURATION,
    ARGUS_INCIDENT_WALKS,
)
from incident_events import StatusChanged
from incident_record.repository import events, incidents
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import StateSnapshot
from opentelemetry import trace
from opentelemetry.semconv.attributes.error_attributes import ERROR_TYPE
from opentelemetry.trace import StatusCode
from orchestrator import entrypoint
from orchestrator.walk.state import WALK_STATE_SHAPE, IncidentState
from postgres import StoreUnavailable, connect_from_env

from orchestrator_test.framework.observing import Observed, attributes_of, observing

# The bounds a walk's traversal budget is derived from, where the case is about
# something else: the deployment's own defaults, stated - every walk here ends
# well inside the budget they give.
DONT_CARE_ROUNDS = 3
DONT_CARE_CANDIDATES = 4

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
    a_graph = _a_two_step_graph_stopping_in_its_second(ran)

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
def test_a_step_that_could_not_be_saved_is_followed_by_no_other(a_clean_database: None) -> None:
    # A step may change production, and what a later claim resumes from is the
    # last step saved. Against LangGraph itself, whose own default starts the
    # next step while the last is still being saved: the change would then be
    # made with nothing behind it to say the walk had come that far.
    dont_care_alert = Alert(service="buki-service", alert_name="HighErrorRate")
    ran: list[str] = []
    a_graph = _a_two_step_graph_stopping_in_its_second(
        ran, times=0, over=_ACheckpointerGoneOnceAStepRan(ran)
    )

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                incident_id
            ) \
            .when(attempting(
                lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )
            )) \
            .then(all_of(
                an_error_was_raised(StoreUnavailable),
                _the_steps_that_ran_were(ran, ["first"])
            ))


@pytest.mark.component
def test_a_walk_a_newer_argus_saved_is_left_where_that_one_took_it(
    a_clean_database: None
) -> None:
    # During an upgrade workers of both releases claim runs. A field the newer
    # one added to the state is one LangGraph drops in silence, so a worker
    # that went on from here would save the walk back without it.
    dont_care_alert = Alert(service="buki-service", alert_name="HighErrorRate")
    ran: list[str] = []
    a_graph = _a_two_step_graph_stopping_in_its_second(ran)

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
def test_a_walk_a_newer_argus_took_on_and_saved_nothing_of_is_left_to_it(
    a_clean_database: None
) -> None:
    # The newer worker stopped inside a step: what the step wrote is in the
    # record, and the last state saved is still the older release's. Read by
    # that state alone, the walk is one an older worker would go on with, over
    # writes it has no knowledge of.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    ran: list[str] = []
    a_graph = _a_two_step_graph_stopping_in_its_second(ran, times=2)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                calling(attempting(lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                ))),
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
                _the_steps_that_ran_were(ran, ["first", "second", "second"])
            ))


@pytest.mark.component
def test_a_newer_walk_is_said_to_be_newer_where_its_state_cannot_be_read(
    a_clean_database: None
) -> None:
    # A word this release does not know fails the state as one nobody can read,
    # which is never tried again. So the shape is asked before the state is.
    dont_care_alert = Alert(service="muki-service", alert_name="HighErrorRate")
    a_graph = _a_graph_whose_state_cannot_be_read()

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        incidents.walk_in_shape(conn, incident_id, A_NEWER_RELEASES_SHAPE)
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
    # from there it is a newer release's to walk.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    ran: list[str] = []
    a_graph = _a_two_step_graph_stopping_in_its_second(ran)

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
                _the_incident_is_now_walked_in(conn, incident_id, A_NEWER_RELEASES_SHAPE)
            ))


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
def test_a_walk_that_had_ended_is_neither_walked_again_nor_counted(
    a_clean_database: None
) -> None:
    # Against LangGraph itself, for the reason above. Its run was put back in line once
    # the walk was over, for what comes after it, and a second walk of no length would
    # make every such incident's walks look half as long as they were.
    dont_care_alert = Alert(service="buki-service", alert_name="HighErrorRate")
    ran: list[str] = []
    a_graph = _a_two_step_graph_stopping_in_its_second(ran, times=0)
    observed = observing()

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        conn.commit()  # the walk reads it back on a connection of its own

        Scenario() \
            .given(
                calling(lambda: entrypoint.run_incident(
                    incident_id, connect_from_env, graph_of=lambda: a_graph,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                ))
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
                _the_steps_that_ran_were(ran, ["first", "second"]),
                _no_walk_was_counted_or_timed(observed)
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
    a_graph = _a_two_step_graph_stopping_in_its_second(ran)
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
                    clock=a_clock_reading(0.0, some_seconds_walked),
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                )
            ) \
            .then(all_of(
                _one_walk_counted(observed, ended="escalated"),
                _one_walk_timed(observed, ended="escalated", seconds=some_seconds_walked)
            ))


@pytest.mark.component
@pytest.mark.parametrize("stopped", [
    pytest.param(RunLost("a newer claim holds this run"), id="its-run-taken-back"),
    pytest.param(KeyboardInterrupt(), id="its-process-stopped")
])
def test_a_walk_stopped_by_no_failure_says_what_stopped_it_and_is_counted_nowhere(
    stopped: BaseException, a_clean_database: None
) -> None:
    # Neither ended the incident and neither failed: another claim walks it on.
    # Counted as failed, every worker paused past its lease would read as a walk
    # gone wrong, and a walk that took the time to be taken back would be timed.
    dont_care_alert = Alert(service="kuki-service", alert_name="HighErrorRate")
    a_graph = _a_graph_holding(NOTHING)
    a_graph.invoke.side_effect = stopped
    observed = observing()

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
                    tracer=observed.tracer, meter=observed.meter,
                    max_rounds=DONT_CARE_ROUNDS,
                    max_candidates=DONT_CARE_CANDIDATES
                ), even=type(stopped))
            ) \
            .then(all_of(
                the_same_error_reached_the_caller(stopped),
                _the_walk_span_says_it_was_stopped_by(observed, type(stopped).__name__),
                _no_walk_was_counted_or_timed(observed)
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
                    clock=a_clock_reading(0.0, some_seconds_walked),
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


class _ACheckpointerGoneOnceAStepRan(InMemorySaver):
    """LangGraph's own checkpointer in memory, out of reach from the moment a
    step is noted in `ran`: the walk's start is saved, and no step of it."""

    def __init__(self, ran: list[str]) -> None:
        super().__init__()
        self._ran = ran

    @override
    def put(self, *saved: Any) -> RunnableConfig:
        if self._ran:
            raise StoreUnavailable("the database went away", sqlstate=None)

        return super().put(*saved)


def _a_two_step_graph_stopping_in_its_second(
    ran: list[str],
    *,
    times: int = 1,
    over: InMemorySaver | None = None
) -> CompiledStateGraph[IncidentState]:
    """A real graph of two steps over the walk's own state, checkpointed in
    memory - in `over`, where a case says what in - whose second step raises the
    first `times` times it runs, each step noting in `ran` that it did."""

    # `state` for LangGraph's node protocol, which calls a node's parameter so.
    def first(state: IncidentState) -> dict[str, Any]:
        ran.append("first")

        return {}

    def second(state: IncidentState) -> dict[str, Any]:
        ran.append("second")

        if ran.count("second") <= times:
            raise RuntimeError("the model could not be reached for now")

        return {"status": IncidentStatus.MITIGATED}

    graph = StateGraph(IncidentState)
    graph.add_node("first", first)
    graph.add_node("second", second)
    graph.add_edge(START, "first")
    graph.add_edge("first", "second")
    graph.add_edge("second", END)

    return graph.compile(checkpointer=InMemorySaver() if over is None else over)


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
    nothing at all for an incident never walked, and otherwise a walk with a step
    still to run - and which walks to an ending."""
    a_graph = create_autospec(CompiledStateGraph, instance=True)
    a_graph.invoke.return_value = {"status": IncidentStatus.MITIGATED}
    a_graph.get_state.return_value = StateSnapshot(
        values=values, next=("some_step",) if values else (), config={}, metadata=None,
        created_at=None,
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


def _a_graph_whose_state_cannot_be_read() -> Any:
    """A compiled graph holding, on every thread, a walk whose state fails to
    load - as one holding a word the release reading it does not know does."""
    a_graph = create_autospec(CompiledStateGraph, instance=True)
    a_graph.get_state.side_effect = ValueError("[handed-over] is not a valid IncidentStatus")

    return a_graph


def _the_incident_is_now_walked_in(conn: psycopg.Connection,
                                   incident_id: str,
                                   expected: int) -> Assertion[None]:
    """Asked by marking it again in the first shape of all, which every other
    outranks, so the answer is the mark it already held."""
    def assertion(_result: None) -> bool:
        newest = incidents.walk_in_shape(conn, incident_id, FIRST_SHAPE)

        if newest != expected:
            raise AssertionError(
                f"Expected incident [{incident_id}] marked as walked in shape [{expected}] "
                f"once the newer release had taken it on, got [{newest}]."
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


def _the_walk_span_says_it_was_stopped_by(observed: Observed, expected: str) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        span = observed.only_span()
        said = (span.status.status_code, (span.attributes or {}).get(ERROR_TYPE))

        if said != (StatusCode.ERROR, expected):
            raise AssertionError(
                f"Expected the walk's span to end in an error of type [{expected}], and it "
                f"was (status, type) {said}."
            )

        return True

    return assertion


def _no_walk_was_counted_or_timed(observed: Observed) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        counted = [attributes_of(point)
                   for point in observed.counter_points_of(ARGUS_INCIDENT_WALKS)]
        timed = [attributes_of(point)
                 for point in observed.histogram_points_of(ARGUS_INCIDENT_WALK_DURATION)]

        if counted or timed:
            raise AssertionError(
                f"Expected the walk to be neither counted nor timed, and it "
                f"was counted as {counted} and timed as {timed}."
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
