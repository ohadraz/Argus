"""Choosing the mitigation that answers the hypothesis, and only that."""

from __future__ import annotations

from mitigation import propose_action
from mitigation_contract import Refusal

from orchestrator.walk.deltas import StateDelta
from orchestrator.walk.state import IncidentState, the_circumstances_of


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

    A provider that could not be read stops only a candidate whose action needs what
    it would have said.

    Where nothing is proposed, the reason is not kept: the gate asks the same question
    of the same state and says it (`gating`).
    """
    # Built the way the node that chose this candidate built them, so the two
    # cannot reason about different accounts of the same round.
    answered = propose_action(state.cursor.hypothesis, the_circumstances_of(state))

    return StateDelta(proposed_action=None if isinstance(answered, Refusal) else answered)
