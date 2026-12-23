"""The Orchestrator: an incident walked from its alert to its end (spec §7.1).

Offered here is what the worker's root starts and what it supplies. The loop that
takes runs (`work_forever`, by its `RunSettings`), the walk each run is given
(`run_incident`, over `graph_for`), and the way back for an incident a person
withdrew (`unwind_incident`, with the changes it reads and the answers it
records). What a walk is supplied with is `Collaborators`: five records, one for
each part of it. Three of the things in them are built here too - the rows a node
writes (`Records`), what a postmortem asks of the world (`the_real_sources`, by
`CostSettings`), and the wait for people to have been told
(`waiting_to_have_told`). The search of earlier incidents is the root's to build,
to its port (`RecallSimilar`).

The walk's own insides - its state, its nodes and its routes - are not offered:
what a walk saves is nobody else's to read.
"""

from __future__ import annotations

from orchestrator.entrypoint import graph_for, run_incident
from orchestrator.first_told import waiting_to_have_told
from orchestrator.records import Records
from orchestrator.sources import CostSettings, the_real_sources
from orchestrator.unwinding import taken_actions_from, undone_recorded_through, unwind_incident
from orchestrator.walk.collaborators import (
    ClosingPorts,
    Collaborators,
    FixPorts,
    InvestigationPorts,
    MitigationPorts,
    WalkPorts,
)
from orchestrator.walk.ports import RecallSimilar
from orchestrator.worker import RunSettings, work_forever

__all__ = [
    "ClosingPorts",
    "Collaborators",
    "CostSettings",
    "FixPorts",
    "InvestigationPorts",
    "MitigationPorts",
    "RecallSimilar",
    "Records",
    "RunSettings",
    "WalkPorts",
    "graph_for",
    "run_incident",
    "taken_actions_from",
    "the_real_sources",
    "undone_recorded_through",
    "unwind_incident",
    "waiting_to_have_told",
    "work_forever"
]
