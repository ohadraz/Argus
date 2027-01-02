"""How an incident is walked. Starting one is `incident_record.intake`.

The two live apart because importing this builds the graph and everything
under it: a process that can reach here can run an investigation, and the
process receiving alerts must not be able to. Nothing about a run depends on
the connection the alert arrived on, which is what makes an investigation
survive a gateway timeout - and what makes the checkpointer worth having, since
a run nobody is holding can be picked up by whoever comes next.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any, Final

from core import Stopwatch
from core.models import IncidentStatus
from core.stored import NewerShape
from core.telemetry import (
    ARGUS_INCIDENT_ID,
    ARGUS_INCIDENT_OUTCOME,
    ARGUS_INCIDENT_WALK_DURATION,
    ARGUS_INCIDENT_WALKS,
    ERROR_TYPE,
    UNIT_SECONDS,
    UNIT_WALKS,
)
from incident_events import StatusChanged
from incident_record import (
    events_into_connection,
    incident_reads_on,
    publish_beside,
    the_walks_writes_on,
)
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import StateSnapshot
from opentelemetry import metrics, trace
from opentelemetry.metrics import Counter, Histogram, Meter
from opentelemetry.trace import Status, StatusCode, Tracer
from postgres import Connections

from orchestrator.walk.collaborators import Collaborators
from orchestrator.walk.graph import build_graph, recursion_limit
from orchestrator.walk.state import (
    WALK_STATE_SHAPE,
    CandidateCursor,
    IncidentState,
    RoundEvidence,
    WhatWasLearnt,
)

logger = logging.getLogger(__name__)

# Where the graph a walk runs on comes from. A parameter rather than a global
# reached through: the thread a resumed run continues on is the whole of what
# makes a resume a resume, and it is not assertable through a module-level
# builder that wants a database, a checkpointer and a model behind it.
type GraphOf = Callable[[], CompiledStateGraph[IncidentState]]

# What one walk is called in a trace: the root every step of it hangs from.
WALK_SPAN: Final = "walk"

# How a walk ended when it did not end at all - it raised, and the worker marks
# the run failed. Not an incident status: the incident is wherever the walk left
# it, and what the measurement is about is the walk.
WALK_FAILED_OUTCOME: Final = "failed"

# LangGraph's word for a step saved before the next one starts, which is what a
# resumed walk rests on: it goes on from the last step saved.
_EACH_STEP_SAVED_FIRST: Final = "sync"

# The instrumentation scope a walk's span and measurements are reported under.
_SCOPE: Final = __name__


class WalkStoppedShort(Exception):
    """The graph handed a walk back with its incident at no ending.

    Every way through the graph ends at one, so a walk that did not was never
    walked to its end: LangGraph finds nothing to run, and says nothing of it,
    where a saved walk waits at a step this graph does not have - one another
    release added, renamed or took away.
    """


def graph_for(checkpointer: BaseCheckpointSaver[Any], collaborators: Collaborators) -> GraphOf:
    """The compiled graph, built once for the process that asks and kept.

    Built lazily and held, because compiling it wires every node, and a walk
    should not pay for that on every run. Held by the closure rather than at
    module level, so two processes - or a suite and the application inside it -
    are two graphs against two sets of connections rather than one that
    whichever ran first got to decide.

    The collaborators are handed in already assembled, by the process's root
    (`apps.worker`): what this function owns is when the graph is compiled, not
    what the process it belongs to has opened or which vendor answers it.

    The checkpointer is built by that root too, and never sets up its tables:
    the schema job made them, and a process that walks runs applies no DDL.
    """
    graph: CompiledStateGraph[IncidentState] | None = None

    def compiled() -> CompiledStateGraph[IncidentState]:
        nonlocal graph

        if graph is None:
            graph = build_graph(checkpointer, collaborators)

        return graph

    return compiled


def run_incident(incident_id: str,
                 connections: Connections,
                 graph_of: GraphOf,
                 *,
                 max_rounds: int,
                 max_candidates: int,
                 state_shape: int = WALK_STATE_SHAPE,
                 tracer: Tracer | None = None,
                 meter: Meter | None = None,
                 clock: Stopwatch = time.monotonic) -> None:
    """Walks one incident's graph to whatever end it reaches.

    Called by the worker that claimed the run, never by the alert endpoint.
    The alert is read back from the incident rather than carried alongside the
    run: it is already recorded there, and a second copy travelling with the
    run would be a second version of the same fact to keep in step.

    Invoked on the incident's own id as the thread, and with no input where
    that thread already holds a walk, so a run taken up after its worker
    stopped - or requeued to be tried again - goes on from the node it stopped
    in instead of walking the incident a second time. Both are needed:
    LangGraph resumes a thread only when it is given nothing, and starts any
    input over from the first node, investigating anew and free to act on the
    world again.

    Each step is saved before the next one starts, so a step that cannot be saved
    ends the walk there. No step changes anything with an unsaved one behind it,
    and a later claim goes on from the last one saved.

    `graph_of` is a parameter so that which thread a walk resumes on can be
    asserted without a model, an MCP server or a real checkpointer behind it -
    the one property of this function that a test has any business pinning.

    `max_rounds` and `max_candidates` are the bounds the walk was configured
    with, which its traversal budget is derived from - handed in by the
    process's root, which read them.

    `state_shape` is the shape this release saves a walk's state in, and the
    newest it reads. The incident is marked with it, and the mark committed,
    before the walk's state is read or anything of the walk's is written;
    `NewerShape` is raised instead where the incident was walked in a later one.
    A parameter so a test can be a release that has not shipped.

    The walk is one trace. Its span is the root every step's span hangs from,
    opened around the graph rather than inside it so that what the graph does
    before its first node - and a failure that never reached one - is inside it
    too. Counted and timed by how the incident ended. `tracer` and `meter`
    default to the process's own, no-ops until telemetry is started.

    A walk that had ended when this claim came to it is neither walked nor counted:
    its run was put back in line for what comes after the walk, and LangGraph would
    run nothing, which would be measured as a second walk of no length.

    Raises `WalkStoppedShort` where the graph returns and the incident is at no
    ending: taken for a walk that finished, its run would be settled with the
    incident left mid-walk and nobody on it.
    """
    with connections() as work:
        incident = incident_reads_on(work).incident(incident_id)

    if incident is None:
        raise LookupError(f"no incident [{incident_id}] to run")

    graph = graph_of()
    # Before anything below, all of which reads or writes as this walk: the
    # mark is what keeps an older worker from what is written from here on.
    _marked_as_walked_in(state_shape, incident_id, connections)
    saved = graph.get_state({"configurable": {"thread_id": incident_id}})

    if _had_ended(saved):
        logger.info("walk had ended already, so nothing of it is left to run")
        return

    resumed = bool(saved.values)

    # Before any node runs, the incident stops being one nobody is on. Written
    # here rather than by a node, because a node's status is derived from the
    # work it did (`status_after`) and this one is derived from the fact that
    # work has started at all.
    #
    # Not where the walk is resumed. Its incident was taken up when the walk
    # began, and has been wherever the walk's nodes moved it since - mitigated,
    # it may be, with only the write-up left - so announcing an investigation
    # again would move it back to one, and nothing after the node it resumes in
    # would move it on.
    #
    # Not said where the row refused it. A withdrawal can land between the
    # worker asking and this write, and then the incident stays withdrawn - an
    # account announcing an investigation of it would contradict the row. The
    # walk is still invoked, and its first node hears the withdrawal and stops.
    if not resumed:
        _taken_up(incident_id, connections)

    initial_state = IncidentState(
        incident_id=incident_id,
        alert=incident.alert,
        status=IncidentStatus.INVESTIGATING,
        cursor=CandidateCursor(),
        evidence=RoundEvidence(),
        history=WhatWasLearnt(),
        action=None,
        ending=None
    )
    measured_by = meter if meter is not None else metrics.get_meter(_SCOPE)
    walks = measured_by.create_counter(
        ARGUS_INCIDENT_WALKS, unit=UNIT_WALKS,
        description="Walks that ran to an end, by how the incident ended."
    )
    walk_duration = measured_by.create_histogram(
        ARGUS_INCIDENT_WALK_DURATION, unit=UNIT_SECONDS,
        description="How long a walk took, by how the incident ended."
    )
    walking = tracer if tracer is not None else trace.get_tracer(_SCOPE)

    with walking.start_as_current_span(
        WALK_SPAN,
        attributes={ARGUS_INCIDENT_ID: incident_id},
        set_status_on_exception=False
    ) as span:
        started_at = clock()
        logger.info("walk started")

        try:
            ended = graph.invoke(
                None if resumed else initial_state,
                config={
                    "configurable": {"thread_id": incident_id},
                    # The walk is a real cycle in the graph, so the default
                    # budget of 25 traversals is one an ordinary incident can
                    # exhaust. Derived from the settings that bound the walk,
                    # never guessed.
                    "recursion_limit": recursion_limit(max_rounds, max_candidates)
                },
                # LangGraph's default saves a step while the next one runs, so
                # a change could be made with no saved step behind it.
                durability=_EACH_STEP_SAVED_FIRST
            )
            outcome = _how_it_ended(ended)
        except BaseException as stopped:
            span.set_attribute(ERROR_TYPE, type(stopped).__name__)
            span.set_status(Status(StatusCode.ERROR, str(stopped)))

            # Only a failure is measured as one. A walk whose run was taken back, or
            # whose process was stopped, did not fail: another claim walks it on.
            if isinstance(stopped, Exception):
                _measured(walks, walk_duration, clock() - started_at, WALK_FAILED_OUTCOME)

            raise

        walked = clock() - started_at
        span.set_attribute(ARGUS_INCIDENT_OUTCOME, outcome)
        _measured(walks, walk_duration, walked, outcome)
        logger.info("walk ended", extra={"outcome": outcome, "duration_s": walked})


def _had_ended(saved: StateSnapshot) -> bool:
    """Whether a thread holds a walk with nothing left to run: saved at an ending, with no
    step after it. One saved at none is not that, whatever its graph has next: LangGraph
    says there is nothing next, too, of a walk waiting at a step this graph does not
    have."""
    return (bool(saved.values) and not saved.next
            and IncidentStatus(saved.values["status"]).is_terminal())


def _marked_as_walked_in(state_shape: int,
                         incident_id: str,
                         connections: Connections) -> None:
    """Marks the incident as walked in `state_shape`, raising `NewerShape`
    where it has been walked in a later one.

    Asked of the incident rather than of the graph, because the graph answers
    with the state: a word this release does not know fails there as a state
    nobody can read, and a field it does not know is dropped unsaid. And rather
    than of what was last saved: a newer worker that stopped inside a step has
    written what the step wrote and saved no state since.

    Committed before the walk does anything, so no write of this walk's is ever
    in the record without the mark that keeps an older worker from it.
    """
    with connections() as work:
        newest = the_walks_writes_on(work).walk_in_shape(incident_id, state_shape)

    if newest > state_shape:
        raise NewerShape(f"a walk taken on in shape {newest}, and this worker knows "
                         f"up to {state_shape}")


def _taken_up(incident_id: str, connections: Connections) -> None:
    """Moves the incident to `investigating`, and says so where the row took
    the move."""
    taking_up = StatusChanged(incident_id=incident_id,
                              to_status=IncidentStatus.INVESTIGATING,
                              detail="a worker took the incident up",
                              reported=None)

    with connections() as work:
        taken_up = the_walks_writes_on(work).transition(
            incident_id, IncidentStatus.INVESTIGATING, at=taking_up.at)

        if taken_up:
            # Beside the status, on the same connection, for the reason every
            # other transition publishes beside its own: this is the only
            # account there is, and a walk that started without saying so
            # leaves a reader looking at an incident that was acknowledged and
            # then simply changed.
            publish_beside(work, taking_up, events_into_connection(work))


def _how_it_ended(ended: Any) -> str:
    """The ending the walk left the incident at, as LangGraph hands the state
    back, raising `WalkStoppedShort` where it is none.

    A mapping of the state's fields rather than an `IncidentState` - that is
    what `invoke` returns for a Pydantic state.
    """
    status = IncidentStatus(ended["status"])

    if not status.is_terminal():
        raise WalkStoppedShort(f"the walk stopped with its incident at [{status}], which is "
                               f"no ending: it may be waiting at a step this release does "
                               f"not have")

    return str(status)


def _measured(walks: Counter, duration: Histogram, seconds: float, outcome: str) -> None:
    labelled = {ARGUS_INCIDENT_OUTCOME: outcome}
    walks.add(1, labelled)
    duration.record(seconds, labelled)
