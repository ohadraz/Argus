"""Choosing the mitigation that answers the hypothesis, and only that."""

from __future__ import annotations

from mitigation import propose_action
from mitigation_contract import Refusal

from orchestrator.walk.candidates import the_circumstances
from orchestrator.walk.deltas import StateDelta
from orchestrator.walk.state import IncidentState


def mitigation_proposal_node(state: IncidentState) -> StateDelta:
    """Chooses the mitigation that answers the hypothesis, and stops
    there (spec §7.3).

    Nothing here changes anything, and nothing here reads anything either: it
    asks Mitigation which action follows from the cause the Investigator named
    and the history the round already read, deterministically and without a
    model. Separating this from the node that acts is what leaves somewhere for
    the gate to stand - a gate the acting code could skip is not a gate.

    The history is not fetched here, though it used to be. It is read once at
    the top of the round, because deciding which candidate to try at all needs
    to know what each one would be answered with - and a second read here
    would let the node that proposes an action and the node that chose the
    candidate reason about two different accounts of the same provider.

    A provider that could not be read leaves no circumstances, and proposes nothing:
    `investigating` answers such a history with `None`, and says why it fails no graph.

    Where nothing is proposed, the reason is not kept: the gate asks the same question
    of the same state and says it (`gating`).
    """
    # Built the way the node that chose this candidate built them, so the two
    # cannot reason about different accounts of the same round.
    circumstances = the_circumstances(
        state.alert, state.evidence.flag_changes, state.evidence.deployments,
        state.evidence.placement,
        deployment_changes=state.history.deployment_changes, onset=state.history.onset
    )

    answered = propose_action(state.cursor.hypothesis, circumstances)

    return StateDelta(proposed_action=None if isinstance(answered, Refusal) else answered)
