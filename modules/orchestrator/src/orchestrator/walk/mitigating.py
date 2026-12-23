"""Performing the action the gate admitted, and recording what came of it."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any, Protocol

from core import utc_now
from core.models import Actor, IncidentStatus
from core.replay import Recorder, Replay
from core.replay import nobody as records_nothing
from incident_events import (
    ActionRefused,
    ActionTaken,
    AgentInvoked,
    Publisher,
    nobody,
    publish,
)
from incident_record import IsStillWanted
from mitigation import (
    Outcome,
    stopped_before_it_was_taken,
)
from mitigation.autonomy import Admitted, admit
from mitigation_contract import (
    Action,
    AlreadyClaimed,
    OutcomeUnknown,
    Planned,
    Refusal,
    SubjectOpen,
    whose_open_change,
    why_it_was_refused,
)

from orchestrator.walk.attempting import (
    AttemptCollaborators,
    nobody_can_say_whether_it_was_carried_out,
    taken,
    the_attempt_recorded,
)
from orchestrator.walk.deltas import Narration, StateDelta
from orchestrator.walk.ports import (
    ActingFor,
    ActionAlreadyTaken,
    AdvanceAction,
    ClaimedAction,
    CompleteAction,
    OweAPutBack,
    PlanAction,
    RecordAction,
    RecordOutcome,
    Resuming,
    TakeAction,
)
from orchestrator.walk.resuming import the_earlier_attempt_resumed
from orchestrator.walk.routes import (
    ESCALATED_ROUTE,
    FIXING_ROUTE,
    NEXT_CANDIDATE_ROUTE,
)
from orchestrator.walk.state import (
    Escalated,
    IncidentState,
    the_action_in_hand,
)

logger = logging.getLogger(__name__)


def mitigation_node(
    state: IncidentState,
    record_action: RecordAction,
    complete_action: CompleteAction,
    already_taken: ActionAlreadyTaken,
    advance_action: AdvanceAction,
    owe_a_put_back: OweAPutBack,
    record_outcome: RecordOutcome,
    still_wanted: IsStillWanted,
    take: TakeAction,
    plan_action: PlanAction,
    resuming: Resuming,
    acting_for: ActingFor,
    publisher: Publisher = nobody,
    now: Callable[[], datetime] = utc_now,
    recorder: Recorder = records_nothing,
    resume: ResumeTheAttempt = the_earlier_attempt_resumed
) -> StateDelta:
    """Performs the action the gate admitted, and records what came of it
    (spec §7.3, §11.1).

    Reached only through the gate, so the action is known to exist and to carry
    a way back. The verdict it returns is the strongest evidence anything in
    this graph has - it was measured against re-queried metrics - and it is
    reported here rather than turned into a status, because turning it into one
    was how `refuted` came to mean two different things in two places.

    The row records the descriptor the *write tier returned* rather than the
    one proposed, since that is the account of what actually changed.

    `now` is the clock the action is dated by, and the walk carries that date
    on to the attempt it remembers.

    `advance_action` writes on the claim what is learnt before the verdict:
    that the change was made, the moment the agent says so, with what would
    put it back and when it was made - so a worker that dies during the wait
    leaves a row a withdrawal can undo and a write-up can call tried.

    `resuming` is what a walk refused the claim reads of the estate and
    carries on with: the claim was written by a worker that is gone, and the
    walk picks its attempt up at the step the row records (spec §11.1).
    `resume` is what picks it up (`ResumeTheAttempt`), handed the claim and
    every collaborator the live walk takes the action with.

    `owe_a_put_back` writes on the claim that the wait refuted a change that
    left something to put back, with what it found, before the put-back is
    attempted - so a worker that dies putting it back leaves the change owed
    back on record.

    `acting_for` makes the claim's action the one the write tier marks every
    change of this attempt with (`Holding.acting_for`).

    `plan_action` works out, before the claim, the change the action will
    make: the claim carries it from the moment it is written, and the action is
    taken on it. A plan the tier refused is the attempt's outcome, recorded on
    the claim as the same refusal from the write was - and nothing is taken.

    The action is admitted here again, by the policy the gate asked
    (`mitigation.autonomy.admit`), before anything is planned or claimed. Not because
    the gate's answer is doubted: `take` accepts only an admission, and an
    admission is never carried in the walk's state - a checkpoint is data, and a
    proof that could be read back from one could be written into one. Asked of
    the same action, alert and register, it answers as the gate did, on the
    live walk and on one resumed after its worker died alike. Where it does not
    - an edge into this node that bypassed the gate, or a declared set or
    register narrowed between the gate and a resume - nothing new is written.
    With no earlier claim on the candidate, nothing is planned, claimed or
    taken, and the incident is handed to a person. With one, the earlier
    attempt is picked up as any resumed walk picks it up - a change it made is
    still watched, and still put back where it is owed back, since neither is a
    new change - and only taking the action again is refused.

    `recorder` is where the incident's receipts go (spec §4 principle 6). Every
    call the Mitigator makes - planning, taking, reading a resumed claim's
    estate, watching and putting back - keeps one under this incident, and the
    agent is bound once for the process, so this node hands each of them the
    incident's receipts rather than leaving the agent to know which incident
    it acts for. The default records nowhere, as the investigator node's does.
    """
    # Both, because an action is taken *for* a candidate: one without the other
    # is not an attempt this node can account for, and recording it would leave
    # a row nothing can attribute. The gate guarantees both are here; this says
    # so in a way the type checker can read.
    if state.action is None or state.cursor.hypothesis is None:
        return _nothing_to_act_on()

    replay = Replay(state.incident_id, recorder)
    collaborators = AttemptCollaborators(
        resuming=resuming, take=take, complete_action=complete_action,
        advance_action=advance_action, owe_a_put_back=owe_a_put_back,
        record_outcome=record_outcome, still_wanted=still_wanted, acting_for=acting_for,
        publisher=publisher, now=now, replay=replay
    )

    admission = admit(state.action.proposed_action,
                      alerting_service=state.alert.service,
                      dependencies=state.evidence.dependencies)

    if isinstance(admission, Refusal):
        # The claim is read before anything is refused, since a refusal is about
        # writing anew and an earlier attempt may have written already: what it
        # made is still watched or put back, refused or not. Read rather than
        # claimed, because a claim is a new attempt and this is not one.
        claimed = already_taken(state.incident_id, hypothesis_id=state.cursor.hypothesis.id)

        if claimed is None:
            return _not_admitted(state, admission, record_outcome, publisher)

        return resume(state, claimed, collaborators, admission=admission, planned=None,
                      refused=None)

    # Before the claim, so the claim carries what the write will compare the
    # estate with from the moment it exists: a plan made after it leaves a claim
    # a resumed walk has nothing to compare with, for exactly the stretch it is
    # likeliest to be resumed in. A plan changes nothing, so a walk that loses
    # the claim below has changed nothing by planning.
    planning = plan_action(state.action.proposed_action, replay=replay)
    planned = planning if isinstance(planning, Planned) else None
    refused = planning if isinstance(planning, Outcome) else None

    # When the claim was written, which is not when the action was: the agent is
    # called in after it, and the action announced after that. Recorded as the
    # claim's time, the action came before the agent that took it - so what the
    # record says it was taken at is its announcement. Kept here because it is
    # what the action is dated from: after the plan's read and before the write,
    # the latest moment known to come before the write was sent, and on the
    # walk's own clock, as the change's arrival and the deadlines are. Never the
    # write's answer, which can come back a minute after the service acted - and
    # the service restores its rows from its own minute of the change, which,
    # counted as before the action, read as the sight having been there.
    claimed_at = now()

    # The claim goes in before anything happens, so that a walk resumed inside
    # this node is refused by the database rather than by a check it could race
    # with. Losing it means an earlier attempt already acted on this candidate -
    # or that another change to the same subject may still stand, beside which
    # Argus does not act. Its id is what every write the action makes is marked
    # with.
    answered = record_action(
        state.incident_id,
        hypothesis_id=state.cursor.hypothesis.id,
        action_type=state.action.proposed_action.action_type,
        # What the action acts on, not what the candidate calls the fault. The
        # row is the only account of what this attempt changed, and every
        # reader of it afterwards - the write-up, and the memory the next
        # incident is ordered by - has nowhere else to ask. A candidate's
        # subject is never an address, and is often prose a model wrote about
        # the symptom, so a row carrying it quotes something nobody did, and the
        # cap on attempts per subject counts a phrase that comes out different
        # every round.
        subject=state.action.proposed_action.subject,
        at=claimed_at,
        # Absent for an action with nothing to plan, and for a plan the tier
        # refused, since none was made.
        planned=planned
    )

    if isinstance(answered, SubjectOpen):
        return _the_subject_is_open(state, answered.open_in, record_outcome, publisher)

    if isinstance(answered, AlreadyClaimed):
        return resume(
            state,
            already_taken(state.incident_id, hypothesis_id=state.cursor.hypothesis.id),
            collaborators,
            admission=admission, planned=planned, refused=refused
        )

    action_id = answered.action_id
    publish(AgentInvoked(incident_id=state.incident_id, agent=Actor.MITIGATION), publisher)
    # The announcement, once the agent says the change was made - and none for
    # an attempt that ended before its write, which its verdict says instead.
    announced: list[ActionTaken] = []

    # A plan the tier refused is the attempt: nothing is taken, and the refusal
    # is recorded on the claim below exactly as the same refusal from the write
    # was - so the cap on attempts per subject, the write-up and the memory of
    # what was tried all read the row they always read. Unless a person ended
    # the incident meanwhile, which `take` asks before it does anything and so
    # is asked here in its place: then the attempt is the stop, as it would
    # have been had the plan been made.
    if refused is not None:
        result = (refused if still_wanted(state.incident_id)
                  else stopped_before_it_was_taken())
    else:
        try:
            result = _take_on_the_claim(state, collaborators, admission, planned,
                                        acted_from=claimed_at, action_id=action_id,
                                        announced=announced)
        except OutcomeUnknown:
            logger.warning("the action was asked for and its answer was lost",
                           exc_info=True, extra={"incident_id": state.incident_id})

            return nobody_can_say_whether_it_was_carried_out(state, advance_action, planned)
    # When the change was made, for the round that remembers the attempt - and
    # nothing where none was: an action never performed is no attempt a later
    # round may be told was refuted.
    acted_at = announced[0].at if announced else None
    logger.info("verdict reached", extra={
        "verdict": result.verdict,
        "action_type": state.action.proposed_action.action_type,
        "subject": state.action.proposed_action.subject
    })

    return the_attempt_recorded(state, result, acted_at, complete_action, record_outcome,
                                publisher)


def _take_on_the_claim(state: IncidentState,
                       collaborators: AttemptCollaborators,
                       admitted: Admitted[Action],
                       planned: Planned[Any] | None,
                       *,
                       acted_from: datetime,
                       action_id: str,
                       announced: list[ActionTaken]) -> Outcome:
    """Takes the claimed action on its plan, inside the claim's action, and
    answers with what came of it."""
    # Inside the claim's action, put-back of a refuted change included, so that
    # every write the tier makes for it carries its mark.
    with collaborators.acting_for(action_id):
        return taken(state, collaborators, admitted, planned, acted_from=acted_from,
                     announced=announced)


def _the_subject_is_open(state: IncidentState,
                         open_in: str | None,
                         record_outcome: RecordOutcome,
                         publisher: Publisher) -> StateDelta:
    """The incident handed to a person, nothing taken, where the claim was
    refused because another change of Argus's to the same subject may still
    stand - another incident's, or this one's own from an earlier candidate.

    Two changes open on one subject undo each other, so Argus does not act
    beside one, as it does not act beside a person's (`CHANGED_SINCE`). No
    action row was written, so nothing is completed: the candidate is kept as
    untested, with the reason, and the refusal is published as the gate's
    are - Slack and the postmortem's declined step read it there. Said as the
    attempt's outcome, escalated, so the status follows from it with that
    sentence.
    """
    in_hand = the_action_in_hand(state)

    because = (why_it_was_refused(Refusal.SUBJECT_ALREADY_OPEN)
               + whose_open_change(open_in, state.incident_id))
    logger.info("action refused, another change to its subject may still stand",
                extra={"subject": in_hand.action.proposed_action.subject,
                       "open_in": open_in})
    record_outcome(in_hand.hypothesis.id, tested=False, result=because)
    publish(
        ActionRefused(
            incident_id=state.incident_id,
            hypothesis_id=in_hand.hypothesis.id,
            candidate_number=in_hand.hypothesis.number,
            refusal=Refusal.SUBJECT_ALREADY_OPEN,
            open_in=open_in
        ),
        publisher
    )

    return StateDelta(
        ending=Escalated(),
        narration=Narration(action="mitigation refused", detail=because)
    )


def _not_admitted(state: IncidentState,
                  refusal: Refusal,
                  record_outcome: RecordOutcome,
                  publisher: Publisher) -> StateDelta:
    """The incident handed to a person, nothing planned, claimed or taken,
    where the autonomy policy refused the action at the moment it came to be
    taken.

    The gate asked the same policy of the same action and was told yes, so this
    is reached only by a walk that came here some other way - an edge into this
    node that bypassed the gate - or by one resumed after the declared set or
    the register was narrowed under it, before it claimed anything. Neither is
    a judgement on this candidate alone, and the walk does not go on to the
    next: it stops, as `_the_subject_is_open` stops, with the refusal published
    as the gate's are and the candidate kept as untested, with the reason.
    Reached only where no earlier attempt holds a claim on the candidate: one
    that does is picked up as any resumed walk picks it up, and only taking the
    action again is refused (`orchestrator.walk.resuming`).
    """
    in_hand = the_action_in_hand(state)

    because = why_it_was_refused(refusal)
    logger.warning("action not admitted when it came to be taken",
                   extra={"refusal": refusal,
                          "action_type": in_hand.action.proposed_action.action_type,
                          "subject": in_hand.action.proposed_action.subject})
    record_outcome(in_hand.hypothesis.id, tested=False, result=because)
    publish(
        ActionRefused(
            incident_id=state.incident_id,
            hypothesis_id=in_hand.hypothesis.id,
            candidate_number=in_hand.hypothesis.number,
            refusal=refusal
        ),
        publisher
    )

    return StateDelta(
        ending=Escalated(),
        narration=Narration(action="mitigation refused", detail=because)
    )


class ResumeTheAttempt(Protocol):
    """Picks up the attempt a worker that died inside the node left on its
    claim (`orchestrator.walk.resuming.the_earlier_attempt_resumed`).

    The node hands every claim an earlier walk holds to it and answers with
    what it answers, so it is a seam the node is handed, defaulting to the
    real resume."""

    def __call__(self,
                 state: IncidentState,
                 claimed: ClaimedAction | None,
                 collaborators: AttemptCollaborators,
                 /,
                 *,
                 admission: Admitted[Action] | Refusal,
                 planned: Planned[Any] | None,
                 refused: Outcome | None) -> StateDelta: ...


def _nothing_to_act_on() -> StateDelta:
    """The unreachable case, handled rather than assumed away.

    The gate escalates an unproposed action, so nothing should arrive here
    without one. A node that indexed into `None` on the day that stopped being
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
