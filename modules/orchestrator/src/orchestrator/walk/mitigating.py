"""Handing the action the gate admitted to the Mitigator's attempt, and carrying
on with what it answers."""

from __future__ import annotations

from functools import partial
from typing import Final

from core.models import IncidentStatus
from core.replay import Recorder, Replay
from core.replay import nobody as records_nothing
from incident_record import IsStillWanted
from mitigation import AttemptAnswer, AttemptFor, Course, HandedOver, Verdict
from mitigation.autonomy import admit

from orchestrator.walk.deltas import Narration, StateDelta
from orchestrator.walk.ports import MitigationAttempts
from orchestrator.walk.routes import (
    ESCALATED_ROUTE,
    FIXING_ROUTE,
    NEXT_CANDIDATE_ROUTE,
)
from orchestrator.walk.state import (
    Confirmed,
    Ending,
    Escalated,
    IncidentState,
)

# What the step says it did, by the course the attempt took to its answer - the
# words the status it moves the incident to is accounted for with.
_SAID_AS: Final = {
    Course.ATTEMPTED: "mitigation attempted",
    Course.RESUMED: "mitigation resumed",
    Course.REFUSED: "mitigation refused"
}


def mitigation_node(
    state: IncidentState,
    attempts: MitigationAttempts,
    still_wanted: IsStillWanted,
    recorder: Recorder = records_nothing
) -> StateDelta:
    """Hands the action the gate admitted to the Mitigator's attempt, and
    reports what it answers (spec §7.3, §11.1).

    Reached only through the gate, so the action is known to exist and to carry
    a way back. The attempt plans it, claims it, takes it and records what came
    of it, or picks up an earlier worker's attempt where its claim says it
    stopped; the walk asks nothing of the estate and writes nothing of the
    action itself. What it carries on with is the attempt's answer: a verdict
    reached - the strongest evidence anything in this graph has, measured
    against re-queried metrics - or the incident handed over. The verdict is
    reported as the walk's ending rather than turned into a status, because
    turning it into one was how `refuted` came to mean two different things in
    two places.

    The action is admitted here again, by the policy the gate asked
    (`mitigation.autonomy.admit`), and the attempt is handed the answer. Not
    because the gate's answer is doubted: the attempt's take accepts only an
    admission, and an admission is never carried in the walk's state - a
    checkpoint is data, and a proof that could be read back from one could be
    written into one. Asked of the same action, alert and register, it answers
    as the gate did, on the live walk and on one resumed after its worker died
    alike. What a refusal does is the attempt's to decide: nothing new is
    written, and an earlier attempt's change is still watched or put back.

    `attempts` is the Mitigator's, built once for the process over the ledger
    the worker's root hands it. `still_wanted` is the walk's question, bound to
    this incident before the attempt is handed it, since the attempt asks it
    without knowing which incident it acts for.

    `recorder` is where the incident's receipts go (spec §4 principle 6). Every
    call the attempt makes - planning, taking, reading a resumed claim's
    estate, watching and putting back - keeps one under this incident, and the
    agent is bound once for the process, so this step hands the attempt the
    incident's receipts rather than leaving the agent to know which incident it
    acts for. The default records nowhere, as the investigator node's does.
    """
    # Both, because an action is taken *for* a candidate: one without the other
    # is not an attempt this step can account for, and recording it would leave
    # a row nothing can attribute. The gate guarantees both are here; this says
    # so in a way the type checker can read.
    if state.action is None or state.cursor.hypothesis is None:
        return _nothing_to_act_on()

    admission = admit(state.action.proposed_action,
                      alerting_service=state.alert.service,
                      dependencies=state.evidence.dependencies)

    answer = attempts.attempt(
        AttemptFor(
            incident_id=state.incident_id,
            alert=state.alert,
            hypothesis=state.cursor.hypothesis,
            action=state.action.proposed_action,
            incident_began=(state.history.onset.minute if state.history.onset is not None
                            else None)
        ),
        admission,
        still_wanted=partial(still_wanted, state.incident_id),
        replay=Replay(state.incident_id, recorder)
    )

    return _what_the_walk_carries_on_with(answer, state)


def _what_the_walk_carries_on_with(answer: AttemptAnswer, state: IncidentState) -> StateDelta:
    """The attempt's answer, as what the walk changes.

    A verdict reached sets the ending it brings the walk to, and tells the walk
    outright - `None` included - why it did not help and when its change was
    made, since a field left unset keeps an earlier round's; a platform it
    learnt does not answer is added to the ones the walk already carries,
    rather than replacing them, so a second platform failing does not forget
    the first. An incident handed over is escalated, and nothing else is said.
    """
    narration = Narration(action=_SAID_AS[answer.course], detail=answer.detail)

    if isinstance(answer, HandedOver):
        return StateDelta(ending=Escalated(), narration=narration)

    if answer.unreachable is not None:
        return StateDelta(
            ending=_the_ending_reached(answer.verdict),
            action_because=answer.because,
            acted_at=answer.acted_at,
            unreachable_platforms=[*state.history.unreachable_platforms, answer.unreachable],
            narration=narration
        )

    return StateDelta(
        ending=_the_ending_reached(answer.verdict),
        # Carried for the round that reads this attempt, which is told how it
        # did not help and nothing else about it.
        action_because=answer.because,
        acted_at=answer.acted_at,
        narration=narration
    )


def _the_ending_reached(verdict: Verdict) -> Ending | None:
    """The ending a verdict brings the search for a mitigation to, where it
    brings it to one.

    Two of them do: a change the service recovered after, and one that settled
    nothing Argus can go on from. Every other verdict leaves the walk to its next
    candidate, or to a person who ended the incident.
    """
    if verdict is Verdict.CONFIRMED:
        return Confirmed()

    if verdict is Verdict.ESCALATED:
        return Escalated()

    return None


def _nothing_to_act_on() -> StateDelta:
    """The unreachable case, handled rather than assumed away.

    The gate escalates an unproposed action, so nothing should arrive here
    without one. A step that indexed into `None` on the day that stopped being
    true would fail inside a state-changing step, which is the worst place to
    discover it.
    """
    return StateDelta(
        ending=Escalated(),
        narration=Narration(
            action="mitigation attempted",
            detail="no action reached the mitigation step"
        )
    )


def route_after_mitigation(state: IncidentState) -> str:
    """A confirmed action goes on to look for a permanent fix; anything else
    that left the world intact hands over to the walk.

    A mitigation that worked does not resolve the incident. The symptom is gone
    and the fault that caused it is still in the code with a flag holding it
    off, so the walk carries on to Code-Fix - with the incident `mitigated`,
    which it stays whatever Code-Fix finds. Another road to Code-Fix is
    `fixing`, Argus running out of mitigations it may take; this one is Argus
    having made one that worked.

    A refuted action stays in `mitigating` and goes to the node that decides
    whether another explanation is left to try.

    An `escalated` outcome still ends things immediately: nothing was measured,
    or nothing can be - a change whose answer was lost may stand, and a resumed
    claim nobody can account for may too - so a further experiment would run
    against a world Argus cannot describe.
    """
    if state.status == IncidentStatus.MITIGATED:
        return FIXING_ROUTE
    if state.status == IncidentStatus.MITIGATING:
        return NEXT_CANDIDATE_ROUTE
    return ESCALATED_ROUTE
