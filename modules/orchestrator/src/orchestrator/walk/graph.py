from __future__ import annotations

from collections.abc import Callable
from copy import copy
from functools import partial
from typing import Any, Final

from core.models import IncidentStatus
from incident_events import Actor
from incident_record import wanted_until_a_person_ends_it
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from orchestrator.walk.choosing import (
    next_candidate_node,
    route_after_next_candidate,
)
from orchestrator.walk.closing import postmortem_node, synopsis_node
from orchestrator.walk.collaborators import Collaborators
from orchestrator.walk.discarding import (
    Discard,
    discarding_first,
    discarding_the_interrupted_step,
)
from orchestrator.walk.ending import stopping_when_a_person_ended_it
from orchestrator.walk.fixing import codefix_node, route_after_codefix
from orchestrator.walk.gating import route_after_gate, tier_gate_node
from orchestrator.walk.investigating import (
    investigator_node,
    route_after_investigation,
)
from orchestrator.walk.mitigating import mitigation_node, route_after_mitigation
from orchestrator.walk.narrating import waits_for_nobody, with_status
from orchestrator.walk.proposing import mitigation_proposal_node
from orchestrator.walk.remembering import remembering_node
from orchestrator.walk.routes import (
    ESCALATED_ROUTE,
    FIXING_ROUTE,
    INVESTIGATING_ROUTE,
    MITIGATING_ROUTE,
    NEXT_CANDIDATE_ROUTE,
    POSTMORTEM_ROUTE,
    RESOLVED_ROUTE,
    WITHDRAWN_ROUTE,
)
from orchestrator.walk.serializing import the_walks_serializer
from orchestrator.walk.state import IncidentState
from orchestrator.walk.stepping import stepped
from orchestrator.walk.tracing import traced

# The names LangGraph knows each node by. Every one is stated twice - once
# where the node is registered, and once as the destination a router's map
# resolves to - so a typo in either is a `KeyError` at walk time, in
# whichever run first takes that edge.
INVESTIGATOR_NODE: Final = "investigator"
MITIGATION_PROPOSAL_NODE: Final = "mitigation_proposal"
TIER_GATE_NODE: Final = "tier_gate"
MITIGATION_NODE: Final = "mitigation"
NEXT_CANDIDATE_NODE: Final = "next_candidate"
CODEFIX_NODE: Final = "codefix"
REMEMBERING_NODE: Final = "remembering"
POSTMORTEM_NODE: Final = "postmortem"
SYNOPSIS_NODE: Final = "synopsis"


# One attempt is four traversals - proposal, gate, mitigation, next_candidate -
# and an incident nobody could fix ends in four more: codefix, remembering,
# postmortem, synopsis. Named constants rather than a number in the arithmetic
# below, because they are facts about the graph a few lines further down, and
# the day one of them changes is the day this stops being right silently.
_NODES_PER_ATTEMPT = 4
_NODES_ENDING_A_WALK = 4


def recursion_limit(max_rounds: int, max_candidates: int) -> int:
    """How many traversals the longest walk these settings allow will take.

    LangGraph stops a graph after a fixed number of super-steps, defaulting to
    25 - a number chosen to catch a runaway loop, and one this graph's walk
    passes legitimately: three rounds of four candidates is fifty-five. Hitting
    it raises mid-incident, with production already changed and no postmortem
    written, which is the one failure a limit meant to protect the system would
    cause by itself.

    Derived from the two settings that actually bound the walk rather than set
    to a generous constant, so that widening the iteration budget or the
    candidate budget cannot leave the graph unable to spend it.
    """
    a_full_round = 1 + _NODES_PER_ATTEMPT * max_candidates

    return max_rounds * a_full_round + _NODES_ENDING_A_WALK


def build_graph(checkpointer: BaseCheckpointSaver[Any],
                collaborators: Collaborators) -> CompiledStateGraph[IncidentState]:
    """Assembles spec §10's incident FSM as a LangGraph `StateGraph` (§7.1) -
    every sub-agent and the tier-gate node are present, and every edge from
    §10's diagram is wired.

    Nothing here knows where a collaborator came from. A node names what it
    needs, `Collaborators` says what a deployment supplied, and this hands the
    two together - so a walk in a different process, against a different pool,
    is the same graph built with a different record.

    Where a walk is saved is the caller's to say, and how its state is written
    there and read back is the walk's (`_reading_the_walk_back`), so no process
    that builds a checkpointer has the serializer to remember.

    The graph is its steps (`_the_steps`) and the routes between them
    (`_the_routes`), registered in that order."""
    graph: StateGraph[IncidentState] = StateGraph(IncidentState)

    _the_steps(graph, collaborators)
    _the_routes(graph)

    return graph.compile(checkpointer=_reading_the_walk_back(checkpointer))


def _reading_the_walk_back(checkpointer: BaseCheckpointSaver[Any]) -> BaseCheckpointSaver[Any]:
    """`checkpointer` over the same store, writing and reading with the walk's
    own serializer.

    A copy, as LangGraph's own `with_allowlist` makes one, so the caller's is
    left as it was handed over. Not `with_allowlist` itself: that adds to the
    list a serializer already has, and hands back a saver on the default one
    unchanged."""
    over_the_walk = copy(checkpointer)
    over_the_walk.serde = the_walks_serializer()

    return over_the_walk


def _the_steps(graph: StateGraph[IncidentState], collaborators: Collaborators) -> None:
    """Registers every node of the walk on `graph`, each bound to the
    collaborators it names.

    The records are taken apart here, so a node is handed the collaborators it
    names and never the record they came in: the gate judges an action, and
    holds nothing it could perform one with. By a lambda rather than a
    `partial`: mypy checks the call a lambda makes, and says nothing of a
    `partial` handed on without all the node needs.

    Every node but remembering and the synopsis is wrapped so the status its
    work implies is derived, written and published in one place. The actor is
    supplied here because which agent a node belongs to is a fact about the
    graph, not about the node.

    And every node is a step of the walk's trace, registered through `step` so
    that none can be added without one - the agent named beside it is what the
    step's span, and every model call made inside it, say they were. A
    numbered step of the walk as well (`stepped`), inside the span, so every
    row the node writes says which step wrote it.

    And every node takes back what its interrupted step will write again
    before it runs (`discarding`): inside `with_status`, after the ending is
    asked, for the nodes it wraps, and around the node for the two it does
    not. Code-Fix included: the fix it claimed before writing anything is no
    line of its step, and survives to be pushed again."""
    investigation = collaborators.investigation
    mitigation = collaborators.mitigation
    fix = collaborators.fix
    closing = collaborators.closing
    walk = collaborators.walk

    def step(name: str, actor: Actor, node: Callable[[IncidentState], Any]) -> None:
        """Registers a node, traced as a step of the walk that `actor` took."""
        graph.add_node(name, traced(name, actor, stepped(node)))

    def discarding(name: str) -> Discard:
        """The discard of the node registered as `name`."""
        return discarding_the_interrupted_step(
            name, walk.discard_the_interrupted_step)

    # A `partial`, unlike the nodes: called here, it is checked where it is called.
    deciding_status = partial(
        with_status,
        max_rounds=walk.max_rounds,
        transition_incident=walk.transition_incident,
        ended_by_a_person=walk.ended_by_a_person,
        wait_for_people=walk.wait_for_people
    )
    # The yes-or-no the nodes that change the world hand their agents. Either
    # ending is a reason not to take their next step; where the walk goes after
    # stopping is the routers'.
    # A run taken back is no answer at all, and stops the walk where it is asked.
    still_wanted = wanted_until_a_person_ends_it(walk.ended_by_a_person,
                                                 walk.still_held)
    # The investigation's own: stopped only by a withdrawal. It changes nothing,
    # and what it finds is the cause the write-up a resolution is owed names -
    # so a person resolving the incident mid-investigation lets it reach its
    # answer, and the walk goes on to remember and write up from there.
    wanted_until_withdrawn = wanted_until_a_person_ends_it(
        walk.ended_by_a_person,
        walk.still_held,
        stops_for=frozenset({IncidentStatus.WITHDRAWN})
    )

    step(
        INVESTIGATOR_NODE, Actor.INVESTIGATOR,
        deciding_status(
            lambda state: investigator_node(
                state,
                investigate=investigation.investigate,
                recall_similar=investigation.recall_similar,
                record_hypothesis=investigation.record_hypothesis,
                fetch_flag_changes=investigation.fetch_flag_changes,
                fetch_dependencies=investigation.fetch_dependencies,
                fetch_deployments=investigation.fetch_deployments,
                publisher=walk.publisher,
                still_wanted=wanted_until_withdrawn,
                leads_of=walk.leads_of,
                record_weighing=investigation.record_weighing
            ),
            discard=discarding(INVESTIGATOR_NODE)
        )
    )
    step(
        MITIGATION_PROPOSAL_NODE, Actor.ORCHESTRATOR,
        deciding_status(mitigation_proposal_node,
                        discard=discarding(MITIGATION_PROPOSAL_NODE))
    )
    step(
        TIER_GATE_NODE, Actor.ORCHESTRATOR,
        deciding_status(
            lambda state: tier_gate_node(
                state,
                record_outcome=mitigation.record_outcome,
                admit=mitigation.admit,
                attempts_per_subject=mitigation.attempts_per_subject,
                has_come_back=mitigation.has_come_back,
                publisher=walk.publisher
            ),
            discard=discarding(TIER_GATE_NODE)
        )
    )
    step(
        MITIGATION_NODE, Actor.MITIGATION,
        deciding_status(
            lambda state: mitigation_node(
                state,
                attempts=mitigation.attempts,
                still_wanted=still_wanted
            ),
            discard=discarding(MITIGATION_NODE)
        )
    )
    step(
        NEXT_CANDIDATE_NODE, Actor.ORCHESTRATOR,
        deciding_status(
            lambda state: next_candidate_node(
                state,
                publisher=walk.publisher,
                max_rounds=walk.max_rounds
            ),
            discard=discarding(NEXT_CANDIDATE_NODE)
        )
    )
    step(
        CODEFIX_NODE, Actor.CODEFIX,
        deciding_status(
            lambda state: codefix_node(
                state,
                propose_fix=fix.propose_fix,
                publisher=walk.publisher,
                still_wanted=still_wanted,
                leads_of=walk.leads_of,
                what_argus_did=fix.what_argus_did,
                claimed_fix=fix.claimed_fix,
                claim_fix=fix.claim_fix,
                last_try=walk.last_try
            ),
            discard=discarding(CODEFIX_NODE)
        )
    )
    # Not wrapped in `deciding_status`, unlike every node above it. Filing what
    # was tried changes nothing about where the incident stands - it is already
    # over - and a status derived again here would be the same status published
    # twice.
    step(
        REMEMBERING_NODE, Actor.ORCHESTRATOR,
        discarding_first(
            discarding(REMEMBERING_NODE),
            lambda state: remembering_node(
                state,
                actions_taken=closing.actions_taken,
                remember=closing.remember_incident,
                publisher=walk.publisher,
                last_try=walk.last_try
            )
        )
    )
    # Stopped only by a withdrawal. A person who reported the incident resolved
    # is owed the write-up; the person who withdrew it is not waiting to be
    # told what Argus made of it.
    step(
        POSTMORTEM_NODE, Actor.POSTMORTEM,
        deciding_status(
            lambda state: postmortem_node(
                state,
                write=closing.write_postmortem,
                record=closing.record_postmortem
            ),
            stops_for=frozenset({IncidentStatus.WITHDRAWN}),
            # Nothing after it is the incident's: the synopsis is said only to
            # the people it is for.
            wait_for_people=waits_for_nobody,
            discard=discarding(POSTMORTEM_NODE)
        )
    )
    # Not wrapped in `deciding_status`, for the remembering node's reason: the
    # incident is over, and writing to the people who lead about it changes
    # nothing about where it stands.
    step(
        SYNOPSIS_NODE, Actor.POSTMORTEM,
        discarding_first(
            discarding(SYNOPSIS_NODE),
            lambda state: synopsis_node(
                state,
                write=closing.write_synopsis,
                record=closing.record_synopsis
            )
        )
    )


def _the_routes(graph: StateGraph[IncidentState]) -> None:
    """Wires every edge from §10's diagram between the steps on `graph`.

    Every router is wrapped so an incident a person ended goes where that
    ending sends it from wherever the walk happens to be, and every mapping
    carries both destinations. A withdrawn incident leaves the graph - the walk
    is over, and nothing is written up for it. A resolved one goes on to be
    remembered and written up, past anything still to try.
    """
    graph.add_edge(START, INVESTIGATOR_NODE)
    graph.add_conditional_edges(
        INVESTIGATOR_NODE,
        stopping_when_a_person_ended_it(route_after_investigation),
        {
            MITIGATING_ROUTE: MITIGATION_PROPOSAL_NODE,
            # A round that named only what the walk had already tried has spent
            # the list, and a spent list goes to Code-Fix from here as it does
            # from the node that runs out of candidates.
            FIXING_ROUTE: CODEFIX_NODE,
            ESCALATED_ROUTE: REMEMBERING_NODE,
            RESOLVED_ROUTE: REMEMBERING_NODE,
            WITHDRAWN_ROUTE: END
        }
    )
    # The gate stands between the proposal and the call that performs it
    # (spec §13) - not at the start of the graph, where it would guard nothing
    # because no action exists yet to be judged.
    graph.add_edge(MITIGATION_PROPOSAL_NODE, TIER_GATE_NODE)
    graph.add_conditional_edges(
        TIER_GATE_NODE,
        stopping_when_a_person_ended_it(route_after_gate),
        {
            MITIGATING_ROUTE: MITIGATION_NODE,
            NEXT_CANDIDATE_ROUTE: NEXT_CANDIDATE_NODE,
            # An action the gate declined because nothing could confirm it, or
            # because the metrics could not be read to say whether anything could.
            # The mitigation phase is over - no candidate after this one would be
            # any more confirmable - and what is left is the fault in the code,
            # which is where a mitigation that worked goes too.
            FIXING_ROUTE: CODEFIX_NODE,
            RESOLVED_ROUTE: REMEMBERING_NODE,
            WITHDRAWN_ROUTE: END
        }
    )
    graph.add_conditional_edges(
        MITIGATION_NODE,
        stopping_when_a_person_ended_it(route_after_mitigation),
        {
            # A mitigation that worked goes on to Code-Fix rather than to the
            # postmortem. The symptom is gone; the fault it exposed is still in
            # the code, and a flag holding a bug off is a thing somebody has to
            # come back to unless the bug gets fixed.
            FIXING_ROUTE: CODEFIX_NODE,
            NEXT_CANDIDATE_ROUTE: NEXT_CANDIDATE_NODE,
            ESCALATED_ROUTE: REMEMBERING_NODE,
            RESOLVED_ROUTE: REMEMBERING_NODE,
            WITHDRAWN_ROUTE: END
        }
    )
    # The loop. An attempt that settled nothing goes back to the proposal node
    # for the next explanation, or back to the Investigator for a wider look -
    # and Code-Fix is reached only once neither is left, which is what "Argus is
    # out of moves" actually means.
    graph.add_conditional_edges(
        NEXT_CANDIDATE_NODE,
        stopping_when_a_person_ended_it(route_after_next_candidate),
        {
            MITIGATING_ROUTE: MITIGATION_PROPOSAL_NODE,
            INVESTIGATING_ROUTE: INVESTIGATOR_NODE,
            FIXING_ROUTE: CODEFIX_NODE,
            # The list spent on a platform that did not answer, or on a record
            # nobody could read. Nothing is left Argus can act on, and the person
            # it goes to is owed the write-up.
            ESCALATED_ROUTE: REMEMBERING_NODE,
            RESOLVED_ROUTE: REMEMBERING_NODE,
            WITHDRAWN_ROUTE: END
        }
    )
    graph.add_conditional_edges(
        CODEFIX_NODE,
        stopping_when_a_person_ended_it(route_after_codefix),
        {
            POSTMORTEM_ROUTE: REMEMBERING_NODE,
            RESOLVED_ROUTE: REMEMBERING_NODE,
            WITHDRAWN_ROUTE: END
        }
    )
    # Remembering comes before the write-up rather than after it, so that
    # neither failure can take the other down. This node swallows its own,
    # leaving the postmortem to be written regardless; and a postmortem that
    # raises cannot then cost the next incident what this one learned.
    graph.add_edge(REMEMBERING_NODE, POSTMORTEM_NODE)
    # The synopsis is written from the stored postmortem, so after it.
    graph.add_edge(POSTMORTEM_NODE, SYNOPSIS_NODE)
    graph.add_edge(SYNOPSIS_NODE, END)
