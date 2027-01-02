"""Where a node's account of itself becomes a row, and a status with it.

A node does its work and says what it did. Deriving where that leaves the
incident, writing it down and publishing it happen here, once, for every node
the graph runs - which is what makes "a status is written only when the incident
enters it" a property of the graph rather than a rule every node must remember.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Final

from conversation_contract import Meaning
from core.models import IncidentStatus
from incident_events import StatusChanged
from incident_record import EndedByAPerson, WaitForPeople, accepts_what_was_asked

from orchestrator.walk.deltas import StateDelta
from orchestrator.walk.discarding import Discard
from orchestrator.walk.ports import TransitionIncident
from orchestrator.walk.state import IncidentState, status_after

logger = logging.getLogger(__name__)

# Every ending a person writes from outside the walk. What every node but the
# postmortem stops for: a withdrawal and a resolution are equally reasons not
# to take the next step.
EVERY_PERSONS_ENDING: Final = frozenset(
    status for status in IncidentStatus if status.is_a_persons_ending()
)


def waits_for_nobody(_incident_id: str, /) -> bool:
    """The wait a node with no next step is handed: the postmortem's."""
    return False


def with_status(
    node: Callable[[IncidentState], StateDelta],
    max_rounds: int,
    transition_incident: TransitionIncident,
    ended_by_a_person: EndedByAPerson,
    discard: Discard,
    wait_for_people: WaitForPeople,
    stops_for: frozenset[IncidentStatus] = EVERY_PERSONS_ENDING
) -> Callable[..., dict[str, Any]]:
    """Wraps a node so that the status it implies is derived, written and published in one
    place (spec §7.1, §10), and a person's ending is found out in one too.

    The status is `status_after`'s and the words are the node's. Its `narration` goes with a
    move and with nothing else, and never into the state. Only here does a `StateDelta`
    become the mapping LangGraph merges, where a misspelt key would be dropped in silence.

    - An ending in `stops_for` stops the node before it runs, and is answered as the status:
      left out, the routers would choose the same route again. The postmortem's leaves out a
      resolution, which is owed its write-up.
    - `discard` takes back what this step, interrupted, will write again.
    - The node runs, and the ending is asked again.
    - `wait_for_people` waits for anybody asked to confirm an ending, before the status is
      written. A move to an ending of Argus's own is written first, since it takes the offer
      away.

    `Callable[...]` is what LangGraph's `add_node` overloads accept.
    """
    def run(state: IncidentState) -> dict[str, Any]:
        ending = ended_by_a_person(state.incident_id)

        if ending in stops_for:
            return {"status": ending}

        discard(state)
        delta = node(state)
        updates = delta.as_updates(state)

        # Asked again now the node has returned. A step that stopped because a
        # person ended the incident hands back nothing, so it implies no move
        # for the row to refuse below - and without this the routers would read
        # an unchanged status and carry on. Nothing is written: the row already
        # says why the walk is over.
        ending = ended_by_a_person(state.incident_id)

        if ending in stops_for:
            logger.info("ended by a person while a step ran",
                        extra={"from_status": state.status, "ending": ending})
            return {**updates, "status": ending}

        # A node this ending does not stop, running on an incident a person
        # has already ended. The status is theirs, and stays.
        if ending is not None:
            return updates

        # Applied as LangGraph applies it, key by key. That holds for a group
        # only because the delta hands each one over whole.
        next_status = status_after(state.model_copy(update=updates), max_rounds)

        if not _takes_an_ending_away(state.status, next_status):
            ending = ended_while_waiting(state.incident_id)

            if ending is not None:
                return {**updates, "status": ending}

            return moved(state, next_status, delta, updates)

        # Written before the wait, because the wait reads the row to decide
        # whether an offer still stands: left at the status before, it would
        # hold open an ending this move takes away.
        updates = moved(state, next_status, delta, updates)

        # A refused move already carries the person's ending.
        if updates["status"] in stops_for:
            return updates

        ending = ended_while_waiting(state.incident_id)

        return updates if ending is None else {**updates, "status": ending}

    def ended_while_waiting(incident_id: str) -> IncidentStatus | None:
        """The ending a person gave while the walk waited for them, or `None`
        where nobody was waited for or nobody ended it."""
        if not wait_for_people(incident_id):
            return None

        ending = ended_by_a_person(incident_id)

        if ending not in stops_for:
            return None

        logger.info("ended by a person while the walk waited", extra={"ending": ending})

        return ending

    def moved(state: IncidentState, next_status: IncidentStatus, delta: StateDelta,
              updates: dict[str, Any]) -> dict[str, Any]:
        """The status the step implies, written with the line saying why -
        or the updates as they were where it implies none."""
        narration = delta.narration

        if next_status == state.status:
            return updates

        # A node that can move the incident has to say why: a transition with no
        # account of itself is a row a human cannot read the incident from.
        if narration is None:
            raise ValueError(
                f"node moved incident [{state.incident_id}] to [{next_status}] "
                f"without narrating it"
            )

        # The row and the line about it go together - one call, one write. Said
        # separately they could disagree: a walk that stopped between them would
        # leave a status nothing accounts for, and the incident is read from the
        # account.
        the_row_moved = transition_incident(
            state.incident_id,
            next_status,
            narrating=StatusChanged(
                incident_id=state.incident_id,
                to_status=next_status,
                detail=narration.said(),
                reported=None
            )
        )

        # Ended while the node ran, after the question asked after it - the row
        # refused the move, so the walk asks which ending it was and goes
        # where that sends it, as it would have had the answer come in time.
        # A refusal with no ending behind it is a row that has gone, which the
        # question itself reads as withdrawn; the fallback says the same.
        if not the_row_moved:
            ending = ended_by_a_person(state.incident_id) or IncidentStatus.WITHDRAWN
            logger.info("ended by a person while a step ran",
                        extra={"from_status": state.status, "to_status": next_status,
                               "ending": ending})
            return {**updates, "status": ending}

        logger.info("status changed", extra={"from_status": state.status,
                                             "to_status": next_status,
                                             "reason": narration.said()})

        return {**updates, "status": next_status}

    return run


def _takes_an_ending_away(before: IncidentStatus, after: IncidentStatus) -> bool:
    """Whether moving from `before` to `after` refuses an ending a person could
    have been offered at `before` - a withdrawal once a mitigation held, a
    resolution once the alarm was disproven."""
    return any(accepts_what_was_asked(before, meaning)
               and not accepts_what_was_asked(after, meaning)
               for meaning in Meaning)
