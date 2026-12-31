"""The worker process: what walks incidents.

How a run is taken, walked and settled is `orchestrator.worker`'s; this opens
what the process holds - its pools, a session to each tier, the store - and
hands the `Worker` it repeats the walk and the unwind built over them.
"""

from __future__ import annotations

import signal
import time
from collections.abc import Callable, Mapping
from typing import Final, NoReturn, Protocol

from background_loop import once_it_answers, pass_forever, run_until_told_to_stop
from core import Holding, Sleep, TelemetrySettings, the_clock
from core.replay import Receipts
from core.stored import NewerShape
from incident_memory import models_filed_under
from incident_record import calls_into, ended_by_a_person_via, incident_reads_over
from langgraph.checkpoint.postgres import PostgresSaver
from mcp_transport import McpUnreachable, ReadMcpEndpoint, WriteMcpEndpoint
from mitigation import undo_change, undo_unaccounted_change
from mitigation_contract import WriteTierUnreachable
from orchestrator import (
    JoinedRules,
    RunSettings,
    Worker,
    graph_for,
    run_incident,
    taken_actions_from,
    undone_recorded_through,
    unwind_incident,
)
from postgres import DatabaseSettings, StoreUnavailable
from read_mcp_client import read_mcp
from telemetry import STOP_SIGNALS, start_telemetry
from write_mcp_client import WriteMcpWait, write_mcp

from apps.adapters.trace_backend import TraceBackendSettings, to_the_trace_backend
from apps.starting.floors import the_floor_is_its_models
from apps.starting.services import each_service_read_alone
from apps.starting.told import (
    told_the_same,
    warn_where_memory_is_filled_with_another_model,
    what_a_process_was_told,
)
from apps.worker.assembling import (
    Configuration,
    Vendors,
    against,
    bounds_within_their_windows,
    the_models_for,
    the_money_for,
    the_pools_for,
    the_store_for,
)

# What this process is called in its telemetry, and the directory its runs are
# written under.
_SERVICE: Final = "argus-worker"


def fit_to_start_on(settings: Configuration, vendors: Vendors) -> tuple[Configuration, Vendors]:
    """Both as they were handed over, once every start-up check has passed them.

    Refused where an agent's token bound reaches past its model's window
    (`bounds_within_their_windows`), where several services are declared whose takings
    are read as one (`each_service_read_alone`), and where memory is searched with
    another embedding model than its floor was measured for (`the_floor_is_its_models`).

    Handed back rather than only looked at, so that `main` has its settings from
    here: a check it did not ask for would leave it with none.
    """
    bounds_within_their_windows(settings.investigation, settings.fixes, vendors.model_settings)
    each_service_read_alone(settings.repository, vendors.revenue.why_it_tells_no_services_apart)

    if settings.memory.incident_memory_enabled:
        the_floor_is_its_models(settings.memory, model="incident_memory_embedding_model",
                                floor="incident_memory_similarity_floor")

    return settings, vendors


class SaysWhatItWasTold(Protocol):
    """A tool server's process, asked what it was told of what the processes share.
    Raises `McpUnreachable` where it is not up."""

    def what_it_was_told(self) -> Mapping[str, str]: ...


def told_as_the_tiers_were(settings: Configuration,
                           read: SaysWhatItWasTold,
                           write: SaysWhatItWasTold,
                           *,
                           pause: float,
                           sleep: Sleep = time.sleep) -> None:
    """Refuses to start where this process and the two tiers were not all told the same
    of what they share (`told_the_same`).

    A tier that is not up is waited for, asked again every `pause` seconds: nothing can
    be investigated or changed without it, and what it was told is not known until then.
    """
    def said_by(tier: SaysWhatItWasTold, called: str) -> Mapping[str, str]:
        return once_it_answers(tier.what_it_was_told, called=f"asking {called} what it was told",
                               pause=pause, transient=(McpUnreachable,), sleep=sleep)

    told_the_same({
        "the worker": what_a_process_was_told(settings.repository, settings.windows),
        "the read tier": said_by(read, "the read tier"),
        "the write tier": said_by(write, "the write tier")
    })


def main() -> None:
    """The process itself: two pools, two sessions, then take runs until told to stop.

    Where everything this process needs is built, and the only place that knows
    a pool exists, that either MCP server has an address, or that the vector
    store does. A `main` rather than bare module-level code, so that importing
    this module starts nothing and opens nothing.

    The clients are held for the life of the worker, which is the point of them:
    one session per tier, reused by every retrieval of every incident this
    process walks, rather than a connection and an MCP handshake per tool call.
    Each is dialled as the worker starts, to ask what its process was told, and a
    worker told otherwise ends before it takes a run (`told_as_the_tiers_were`).

    The store is held on the same terms, and by the same owner: one client for
    searching long-term memory, opened here and closed here, or none at all
    where this deployment searches none. What a walk files for memory goes
    through the pool like its other rows; the deliverer fills the store.

    So are the model clients: two, the agents' and the grounding judge's, each
    at its own address, opened here and closed here, and shared by every agent
    of every incident this process walks rather than one per agent.

    And so are the sources of money a postmortem reads (`the_money_for`).

    Both pools are fenced by what the process is holding (`the_pools_for`), so
    every connection this process opens writes for the run it is walking or for
    none - the checkpointer's as much as a node's. Nothing here opens one any
    other way.
    The checkpointer is built here as well, on its own pool: which store a walk
    is saved in is the process's to say, not the graph's.

    The walk's collaborators are assembled here, once, and handed to the graph,
    which compiles them on the first run: assembling them reaches nothing.
    """

    the_clock()
    settings, vendors = fit_to_start_on(Configuration.read(), Vendors.read())
    runs = RunSettings()
    database = DatabaseSettings()
    holding = Holding()

    with (
        # First in and last out, so that closing it - which flushes what is
        # still batched - comes after everything that could have reported.
        start_telemetry(TelemetrySettings(), _SERVICE,
                        also=to_the_trace_backend(TraceBackendSettings())),
        the_models_for(vendors.model_settings) as models,
        # Before anything is claimed: each refuses a database with no schema, and
        # waits for one that is out of reach.
        the_pools_for(database, holding, pause=runs.run_poll_interval_seconds) as pools
    ):
        connections = pools.record.connection
        # Every call to either tier is kept here, for the incident whose run is
        # held as it is answered (spec §4 principle 6), through the fenced pool
        # as the walk's other writes are.
        receipts = Receipts(holding.current_incident, calls_into(connections))

        with (
            read_mcp(ReadMcpEndpoint(), receipts=receipts) as read,
            # Only the write tier is told what is held: it makes changes, and a
            # change is made only for the claim that holds its run.
            write_mcp(WriteMcpEndpoint(),
                      answered_within=WriteMcpWait().write_mcp_answered_within_seconds,
                      holding=holding, receipts=receipts) as write,
            the_store_for(settings.memory) as store,
            the_money_for(vendors, settings.costs) as money
        ):
            told_as_the_tiers_were(settings, read, write, pause=runs.run_poll_interval_seconds)

            if settings.memory.incident_memory_enabled:
                with connections() as work:
                    warn_where_memory_is_filled_with_another_model(
                        settings.memory.incident_memory_embedding_model, models_filed_under(work)
                    )

            graph_of = graph_for(
                PostgresSaver(pools.checkpoints),
                against(connections, read, write, store, holding,
                        settings=settings, vendors=vendors, models=models, money=money)
            )

            # What the unwind is handed, built once for the process as the graph is
            # and not for each incident it puts back.
            taken_actions_of = taken_actions_from(connections)
            record_undone = undone_recorded_through(connections)

            # Each a lambda rather than a `partial`: mypy checks the call a lambda
            # makes, and says nothing of a `partial` that leaves an argument out.
            worker = Worker(
                connections=connections,
                walk=lambda incident_id: run_incident(
                    incident_id,
                    connections=connections,
                    graph_of=graph_of,
                    max_rounds=settings.investigation.investigation_max_rounds,
                    max_candidates=settings.investigation.investigation_max_candidates
                ),
                unwind=lambda incident_id: unwind_incident(
                    incident_id,
                    # The tier whole, as the walk's own undo has it: a withdrawal puts
                    # back every kind of change an incident could have made.
                    undo=lambda descriptor, /: undo_change(descriptor, putting_back=write),
                    # The same tier twice over: one half asks whether the change was
                    # made, and the other puts back what is found.
                    undo_unaccounted=lambda planned, kept, /: undo_unaccounted_change(
                        planned, kept, writes=write, putting_back=write
                    ),
                    taken_actions_of=taken_actions_of,
                    record_undone=record_undone,
                    # The holding the write client reads, so each put-back is marked
                    # with the action it puts back.
                    acting_for=holding.acting_for
                ),
                ended_by_a_person=ended_by_a_person_via(connections),
                ask_after=JoinedRules(
                    reads=incident_reads_over(connections),
                    read_rule=read.get_alert_rule,
                    reporting_lag_minutes=settings.windows.metrics_reporting_lag_minutes
                ),
                holding=holding,
                settings=runs
            )

            take_runs_until_told_to_stop(worker, pause=runs.run_poll_interval_seconds)


def take_runs_until_told_to_stop(worker: Worker, *, pause: float) -> None:
    """Takes runs until the process is told to stop, gives back the one it is walking,
    and ends the process. Raises what taking runs failed with, where that ends first.

    By the signal and not by returning: a walk still waiting for an answer would find
    its clients closed, and its incident would be escalated for that. Telemetry's own
    handler, back in place by then, writes out what it holds first.

    Ctrl+C is answered the same way. Left to Python it would be raised in the main
    thread, and close those clients all the same.
    """
    run_until_told_to_stop(
        lambda: keep_taking_runs(worker.take_a_run, pause=pause),
        told_by=(signal.SIGINT, *STOP_SIGNALS),
        before_it_ends=worker.stop
    )
    signal.raise_signal(signal.SIGTERM)


def keep_taking_runs(pass_once: Callable[[], bool],
                     *,
                     pause: float,
                     sleep: Sleep = time.sleep) -> NoReturn:
    """Takes runs for as long as the process lives. The database out of reach is
    waited out, and so are a row a newer Argus wrote, whose run is left to a worker of
    that release, and Argus's own write server away as a run's last try puts its
    changes back, which is left to the run's next claim. Nothing else is: whatever a
    walk fails with is its run's, and is settled with it."""
    pass_forever(pass_once, called="taking runs", pause=pause,
                 transient=(StoreUnavailable, NewerShape, WriteTierUnreachable), sleep=sleep)
