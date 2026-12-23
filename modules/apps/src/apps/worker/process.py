"""The worker process: what walks incidents.

How a run is taken, walked and settled is `orchestrator.worker`'s; this opens
what the process holds - its pools, a session to each tier, the store - and
hands the loop the walk and the unwind built over them.
"""

from __future__ import annotations

from functools import partial
from typing import Final

from core import Holding, TelemetrySettings, the_clock
from incident_record import calls_into, ended_by_a_person_via
from langgraph.checkpoint.postgres import PostgresSaver
from mcp_transport import ReadMcpEndpoint, WriteMcpEndpoint
from mitigation import an_undo_over
from orchestrator.entrypoint import graph_for, run_incident
from orchestrator.unwinding import (
    taken_actions_from,
    undone_recorded_through,
    unwind_incident,
)
from orchestrator.walk.serializing import the_walks_serializer
from orchestrator.worker import RunSettings, work_forever
from postgres import DatabaseSettings, open_checkpoint_pool, open_pool
from read_mcp_client import read_mcp
from telemetry import start_telemetry
from telemetry.langfuse import LangfuseSettings, to_langfuse
from write_mcp_client import write_mcp

from apps.worker.assembling import (
    Configuration,
    Vendors,
    against,
    bounds_within_their_windows,
    the_models_for,
    the_store_for,
)

# What this process is called in its telemetry, and the directory its runs are
# written under.
_SERVICE: Final = "argus-worker"


def main() -> None:
    """The process itself: a pool, three sessions, then take runs until killed.

    Where everything this process needs is built, and the only place that knows
    a pool exists, that either MCP server has an address, or that the vector
    store does. A `main` rather than bare module-level code, so that importing
    this module starts nothing and opens nothing.

    The clients are held for the life of the worker, which is the point of them:
    one session per tier, reused by every retrieval of every incident this
    process walks, rather than a connection and an MCP handshake per tool call.
    Neither dials anything until the first call, so a worker that finds an empty
    queue and is killed never opened a socket.

    The store is held on the same terms, and by the same owner: one client for
    searching long-term memory, opened here and closed here, or none at all
    where this deployment searches none. What a walk files for memory goes
    through the pool like its other rows; the deliverer fills the store.

    So are the model clients: two, the agents' and the grounding judge's, each
    at its own address, opened here and closed here, and shared by every agent
    of every incident this process walks rather than one per agent.

    Both pools are fenced by what the process is holding, so every connection
    this process opens writes for the run it is walking or for none - the
    checkpointer's as much as a node's. Nothing here opens one any other way.
    The checkpointer is built here as well, on its own pool: which store a walk
    is saved in is the process's to say, not the graph's. How its state is
    written there and read back is the walk's (`the_walks_serializer`).

    The walk's collaborators are assembled here, once, and handed to the graph,
    which compiles them on the first run: assembling them reaches nothing.
    """

    the_clock()
    settings = Configuration.read()
    vendors = Vendors.read()
    bounds_within_their_windows(settings.investigation, settings.fixes, vendors.model_settings)
    database = DatabaseSettings()
    holding = Holding()

    with (
        # First in and last out, so that closing it - which flushes what is
        # still batched - comes after everything that could have reported.
        start_telemetry(TelemetrySettings(), _SERVICE,
                        also=to_langfuse(LangfuseSettings())),
        the_models_for(vendors.model_settings) as models,
        # Each refuses a database with no schema, which is before anything is
        # claimed: a worker that took a run and then found no table to record
        # it in would have marked an incident as being worked on by a process
        # that is about to die.
        open_pool(database, holding=holding) as pool,
        open_checkpoint_pool(database, holding=holding) as checkpoints,
        read_mcp(ReadMcpEndpoint()) as read,
        # Only the write tier is told what is held: it makes changes, and a
        # change is made only for the claim that holds its run.
        write_mcp(WriteMcpEndpoint(), holding=holding) as write,
        the_store_for(settings.memory) as store
    ):
        connections = pool.connection

        graph_of = graph_for(
            PostgresSaver(checkpoints, serde=the_walks_serializer()),
            against(connections, read, write, store, holding,
                    settings=settings, vendors=vendors, models=models)
        )

        work_forever(
            connections,
            walk=partial(run_incident,
                         connections=connections,
                         graph_of=graph_of,
                         max_rounds=settings.investigation.investigation_max_rounds,
                         max_candidates=settings.investigation.investigation_max_candidates),
            unwind=partial(unwind_incident,
                           # The same binding the walk uses. A withdrawal puts
                           # back every change an incident made, which is every
                           # kind of change it could have made - so an undo
                           # assembled here from a subset of the walk's
                           # collaborators would fail on whichever kind this
                           # copy had not heard about.
                           undo=an_undo_over(write),
                           taken_actions_of=taken_actions_from(connections),
                           record_undone=undone_recorded_through(connections),
                           # The holding the write client reads, so each
                           # put-back is marked with the action it puts back.
                           acting_for=holding.acting_for,
                           # Where each put-back's receipts go, through the
                           # fenced pool as the walk's own do (spec §4
                           # principle 6).
                           recorder=calls_into(connections)),
            ended_by_a_person=ended_by_a_person_via(connections),
            holding=holding,
            settings=RunSettings()
        )
