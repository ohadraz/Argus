"""Picking up the attempt of a worker that died inside the mitigation node, at
the step its claim records (spec §11.1)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import Any, Final

from core import parse_iso, said_in_its_words, was_lost
from core.models import Actor
from incident_events import (
    ActionTaken,
    AgentInvoked,
    MitigationResumed,
    publish,
)
from mitigation import (
    NobodyCanSay,
    Outcome,
    Verdict,
    performed_as_recorded,
    stopped_before_it_was_taken,
)
from mitigation.autonomy import Admitted
from mitigation_contract import (
    Action,
    ActionProgress,
    ChangeFound,
    Made,
    NotMade,
    OutcomeUnknown,
    Planned,
    Refusal,
    UndoDescriptor,
    UnreadVerdict,
    why_it_was_refused,
)

from orchestrator.walk.attempting import (
    AttemptCollaborators,
    nobody_can_say_whether_it_was_carried_out,
    taken,
    the_attempt_recorded,
    the_claim_is_told,
    the_ending_reached,
    the_put_back_is_owed,
    what_the_wait_is_handed,
    whose_dependency_was_acted_on,
)
from orchestrator.walk.deltas import Narration, StateDelta
from orchestrator.walk.ports import ClaimedAction
from orchestrator.walk.state import Escalated, IncidentState, the_action_in_hand

logger = logging.getLogger(__name__)

# How a resumed walk hands an incident over, in the words a person reads. A
# change made and a change nobody can account for are the same decision and
# different situations: the first needs somebody to look at the service, the
# second somebody to establish what the earlier attempt managed. Named for the
# action rather than a flag, since a change told as made can be any kind.
_A_CHANGE_MADE_AND_NEVER_RECORDED: Final = (
    "an earlier attempt carried out this action and stopped before recording what came "
    "of it"
)
_A_CHANGE_NOBODY_CAN_ACCOUNT_FOR: Final = (
    "an earlier attempt claimed this action and nothing can say whether it was carried out"
)
_CHANGED_SINCE_IT_WAS_MADE: Final = (
    "an earlier attempt carried out this action, and it has been changed since"
)
_NOBODY_CAN_SAY_IT_STILL_STANDS: Final = (
    "an earlier attempt carried out this action, and nothing can say whether it still "
    "stands as it was left"
)
_THE_METRICS_NO_LONGER_REACH_BACK: Final = (
    "the metrics kept no longer reach back to when the incident began, so whether the "
    "change helped cannot be judged"
)


@dataclass(frozen=True)
class Resumption(AttemptCollaborators):
    """What a walk refused the claim carries into picking the earlier attempt
    up: the policy's answer for the action, this walk's own plan or the
    refusal of it, and every collaborator the node was handed that a resumed
    attempt can reach.

    The answer is an admission or a refusal, and it is asked for only where the
    action would be taken anew (`_the_claim_taken`). Everything else a resumed
    walk does - reading whether the change was made, watching one that was,
    putting back one owed back - is about a change already made, and goes on
    whichever it is. A walk the policy refused has no plan of its own: a plan
    is the first step of a new write, and none follows."""

    admission: Admitted[Action] | Refusal
    planned: Planned[Any] | None
    refused: Outcome | None

    @classmethod
    def of(cls,
           collaborators: AttemptCollaborators,
           *,
           admission: Admitted[Action] | Refusal,
           planned: Planned[Any] | None,
           refused: Outcome | None) -> Resumption:
        """`collaborators`, with what this walk carries into picking the
        earlier attempt up."""
        return cls(
            admission=admission, planned=planned, refused=refused,
            resuming=collaborators.resuming, take=collaborators.take,
            complete_action=collaborators.complete_action,
            advance_action=collaborators.advance_action,
            owe_a_put_back=collaborators.owe_a_put_back,
            record_outcome=collaborators.record_outcome,
            still_wanted=collaborators.still_wanted, acting_for=collaborators.acting_for,
            publisher=collaborators.publisher, now=collaborators.now,
            replay=collaborators.replay
        )


def the_earlier_attempt_resumed(state: IncidentState,
                                claimed: ClaimedAction | None,
                                collaborators: AttemptCollaborators,
                                *,
                                admission: Admitted[Action] | Refusal,
                                planned: Planned[Any] | None,
                                refused: Outcome | None) -> StateDelta:
    """What a walk resumed inside the mitigation node answers with, picking the
    earlier attempt up at the step its row records (spec §11.1).

    `collaborators` are the node's, and `admission`, `planned` and `refused`
    what this walk carries in: the policy's answer for the action, and this
    walk's own plan or the refusal of it (`Resumption`).

    An outcome on file means the earlier attempt finished: this walk reports
    the ending it brought the walk to, if any, and lets the routing continue as
    though it had reached it - the ending the walk that recorded it reported,
    from the same verdict, rather than a reading of its own. An outcome nobody
    here can read escalates without asking anything: a verdict was reached, and
    every answer available would be wrong.

    No outcome means the worker died mid-action, and the claim's progress says
    how far it got - each step asked of the estate rather than taken on either
    walk's memory, since the estate is the only record of what a process that
    no longer exists managed to do. Only claimed, the change is asked after
    (`_the_claim_resumed`); told as made, it is asked whether it still stands
    and watched (`_the_change_made_resumed`); owed back, it is put back
    (`_the_put_back_resumed`). Told as unknown, an earlier resume already failed
    to find out, and the incident escalates on that - asking again could only
    be read as licence to act a second time on a change somebody may already
    have made.
    """
    resumption = Resumption.of(collaborators, admission=admission, planned=planned,
                               refused=refused)
    hypothesis = the_action_in_hand(state).hypothesis

    outcome = claimed.outcome if claimed is not None else None

    if isinstance(outcome, UnreadVerdict):
        return _the_resumed_walk_stops(
            f"an earlier attempt already acted on this explanation, and recorded an "
            f"outcome this version cannot read: {outcome}"
        )

    if claimed is not None and outcome is not None:
        # The account of the gap, and not of the verdict: that was published by
        # the walk that reached it, in the transaction that recorded it. This
        # says a second walk picked the incident up and read the answer back,
        # which is the difference between Argus having tried once and twice.
        #
        # Published rather than narrated because this branch moves the incident
        # only for two of its three outcomes - a refuted attempt leaves it
        # mitigating - and an account that appeared for some verdicts and not
        # others is worse than none.
        publish(
            MitigationResumed(
                incident_id=state.incident_id,
                hypothesis_id=hypothesis.id,
                outcome=outcome
            ),
            resumption.publisher
        )

        return StateDelta(
            ending=the_ending_reached(outcome),
            # Told outright: the claim records the verdict and not the reason,
            # and left unset the walk would keep an earlier round's reason and
            # hand it on as this action's.
            action_because=None,
            acted_at=_when_it_was_made(claimed),
            narration=Narration(
                action="mitigation resumed",
                detail=f"an earlier attempt already acted on this explanation: "
                       f"{outcome}"
            )
        )

    if claimed is None or claimed.progress is ActionProgress.UNKNOWN:
        return _the_resumed_walk_stops(_A_CHANGE_NOBODY_CAN_ACCOUNT_FOR)

    match claimed.progress:
        case ActionProgress.CLAIMED:
            return _the_claim_resumed(state, claimed, resumption)
        case ActionProgress.PERFORMED:
            return _the_change_made_resumed(state, claimed, resumption)
        case ActionProgress.PUTTING_BACK:
            return _the_put_back_resumed(state, claimed, resumption)
        case _:
            # Not performed with no outcome recorded against it: a row no walk
            # writes, so one nothing here can account for.
            return _the_resumed_walk_stops(_A_CHANGE_NOBODY_CAN_ACCOUNT_FOR)


def _the_claim_resumed(state: IncidentState,
                       claimed: ClaimedAction,
                       resumption: Resumption) -> StateDelta:
    """A claim and nothing more: the dead worker may or may not have made its
    change, and the estate is asked first - before anybody is asked whether it
    is still wanted, so a change found made is never recorded as one not taken.

    Asked on the plan the claim was written with, the write's own rule without
    the write. A claim written with none - its plan was refused and the worker
    died before recording it - has this walk's own plan, there being no other.
    A restart or a discard has no plan and no record of whether it ran, and is
    never done twice on a guess: it is handed over as nobody can say.

    Made, the row is moved on to made with what the estate says puts it back
    and when, and carried on as a change told as made. Not made, the action is
    taken on the plan as the live walk takes it, its compare guarding the gap -
    and what the read said of the claim's is out there all the same, a
    suspension standing, is recorded as left behind wherever taking it ends
    before its own change. Somebody's change since is the live write's refusal,
    recorded as the live walk records it - where this claim's change had landed
    first, the row is moved on to made at no moment the estate gave, and dated
    by the claim, the nearest it has. Nobody can say is kept on the claim, with
    whatever the refusal carried of the claim's, which is final, and handed
    over with nothing completed.

    A claim written with no plan is taken on this walk's, written onto the claim
    first: the plan lives on the claim, and the write compares with it. A walk
    the autonomy policy refused made no plan, so a claim written with none is
    handed over as nobody can say, as a restart's is - nothing can be asked of
    the estate without a plan, and nothing will be taken.
    """
    action = the_action_in_hand(state).action.proposed_action
    planned = claimed.planned if claimed.planned is not None else resumption.planned

    if planned is None:
        if resumption.refused is not None:
            # The plan was refused, by the dead worker's walk and by this one:
            # nothing was written, and the refusal is the attempt.
            result = (resumption.refused if resumption.still_wanted(state.incident_id)
                      else stopped_before_it_was_taken())

            return the_attempt_recorded(state, result, None, resumption.complete_action,
                                        resumption.record_outcome, resumption.publisher)

        the_claim_is_told(state, resumption.advance_action, ActionProgress.UNKNOWN)

        return _the_resumed_walk_stops(_A_CHANGE_NOBODY_CAN_ACCOUNT_FOR)

    if claimed.planned is None:
        _the_plan_is_put_on_the_claim(state, planned, resumption)

    with resumption.acting_for(claimed.action_id):
        answer = resumption.resuming.whether_it_was_made(
            action, planned,
            change_made=partial(_the_change_was_found_made, resumption, claimed, state=state),
            replay=resumption.replay
        )

        if isinstance(answer, NobodyCanSay):
            the_claim_is_told(state, resumption.advance_action, ActionProgress.UNKNOWN,
                              undo_descriptor=answer.left_behind)

            return _the_resumed_walk_stops(_A_CHANGE_NOBODY_CAN_ACCOUNT_FOR)

        if isinstance(answer, Outcome):
            # Rule 6: a change made - this claim's, landed before somebody
            # overtook it - is dated by the claim, the estate giving no moment.
            return the_attempt_recorded(state, answer,
                                        claimed.claimed_at if answer.performed else None,
                                        resumption.complete_action,
                                        resumption.record_outcome, resumption.publisher)

        if isinstance(answer, Made):
            return _the_found_made_carried_on(state, claimed, answer, resumption)

        return _the_claim_taken(state, claimed, planned, answer, resumption)


def _the_found_made_carried_on(state: IncidentState,
                               claimed: ClaimedAction,
                               made: Made[Any],
                               resumption: Resumption) -> StateDelta:
    """A claimed change found made: moved on to made, dated by when the estate
    says it was - the only record of when it happened, and no moment at all
    where the estate has none, never this walk's clock - then announced where
    nothing is on file, and watched as a change told as made is, from its
    claim: when the estate says it was made is when it was said, and can be a
    minute after the service acted."""
    the_claim_is_told(state, resumption.advance_action, ActionProgress.PERFORMED,
                      undo_descriptor=made.descriptor, performed_at=made.made_at)
    acted_at = made.made_at if made.made_at is not None else claimed.claimed_at
    _announced_where_none_is_on_file(state, acted_at, resumption)

    return _the_change_watched(state, made.descriptor, acted_at, claimed.claimed_at,
                               resumption)


def _the_claim_taken(state: IncidentState,
                     claimed: ClaimedAction,
                     planned: Planned[Any],
                     not_made: NotMade[Any],
                     resumption: Resumption) -> StateDelta:
    """A claimed change found not made, taken on its plan as the live walk takes
    it, and dated from its claim as the live walk dates it - unless the autonomy
    policy now refuses it, when it is a new write nobody admitted
    (`_the_retake_refused`), or the metrics can no longer judge it, when a
    change nobody can judge is not made. Either way, what the read said of the
    claim's is out there all the same is recorded as left behind where the
    attempt ends before its own change, and known: nothing else of the claim's
    was made."""
    left_behind = not_made.left_behind

    if isinstance(resumption.admission, Refusal):
        return _the_retake_refused(state, resumption.admission, left_behind, resumption)

    if not _the_metrics_reach_back(state, resumption):
        the_attempt_recorded(
            state,
            Outcome(verdict=Verdict.ESCALATED, detail=_THE_METRICS_NO_LONGER_REACH_BACK,
                    undo_descriptor=left_behind, left_behind_known=True, judged=False,
                    performed=False),
            None, resumption.complete_action, resumption.record_outcome,
            resumption.publisher
        )

        return _the_resumed_walk_stops(_THE_METRICS_NO_LONGER_REACH_BACK)

    publish(AgentInvoked(incident_id=state.incident_id, agent=Actor.MITIGATION),
            resumption.publisher)
    announced: list[ActionTaken] = []

    try:
        # Dated from the claim, as the live walk dates it: it was written before
        # this write as it was before the one that was lost.
        result = taken(state, resumption, resumption.admission, planned,
                       acted_from=claimed.claimed_at, announced=announced)
    except OutcomeUnknown:
        # As the live walk handles it: nobody can say whether it was carried out.
        logger.warning("the action was asked for and its answer was lost",
                       exc_info=True, extra={"incident_id": state.incident_id})

        return nobody_can_say_whether_it_was_carried_out(state, resumption.advance_action,
                                                         planned)

    if not result.performed and result.undo_descriptor is None and left_behind is not None:
        result = result.model_copy(update={"undo_descriptor": left_behind})

    return the_attempt_recorded(state, result, announced[0].at if announced else None,
                                resumption.complete_action, resumption.record_outcome,
                                resumption.publisher)


def _the_retake_refused(state: IncidentState,
                        refusal: Refusal,
                        left_behind: UndoDescriptor | None,
                        resumption: Resumption) -> StateDelta:
    """A claimed change found not made, on a walk the autonomy policy now
    refuses: not taken, and the incident handed to a person.

    Taking it now would be a new write, and nothing admitted it - the declared
    set or the register narrowed while the walk was down. The claim is
    completed rather than left open, as a tier's refusal of the write completes
    it: not performed, with the refusal's sentence as the reason, and what the
    read said of the claim's is out there all the same as left behind - known,
    since nothing else of it was made. An open claim would keep its subject
    closed to every incident after this one for a change nobody made.
    """
    action = the_action_in_hand(state).action.proposed_action

    because = why_it_was_refused(refusal)
    logger.warning("a claimed action not admitted when it came to be taken again",
                   extra={"refusal": refusal,
                          "action_type": action.action_type,
                          "subject": action.subject})
    the_attempt_recorded(
        state,
        Outcome(verdict=Verdict.ESCALATED, detail=because, undo_descriptor=left_behind,
                left_behind_known=True, judged=False, performed=False,
                not_performed_because=because),
        None, resumption.complete_action, resumption.record_outcome, resumption.publisher
    )

    return _the_resumed_walk_stops(because)


def _the_change_made_resumed(state: IncidentState,
                             claimed: ClaimedAction,
                             resumption: Resumption) -> StateDelta:
    """A change told as made: the worker died in the wait. Asked whether it is
    still as it was left, and watched afresh where it is - in the words it was
    made with, and not made again.

    Somebody's change since is handed over saying what was found, the row
    keeping the way back it already holds so a withdrawal can put back
    whatever of it is Argus's; and so is a change nobody can say still stands,
    since a reading of a service whose state nobody can describe would judge a
    change nobody can say is there - a read that failed among it. A row that
    says the change was made and keeps nothing that puts it back has nothing to
    ask after, and is handed over as a change made and never recorded.

    Whichever the answer, the change was made, so it is announced where the
    dead worker died before announcing it, dated when it was made.
    """
    descriptor = claimed.undo_descriptor

    if descriptor is None:
        return _the_resumed_walk_stops(_A_CHANGE_MADE_AND_NEVER_RECORDED)

    with resumption.acting_for(claimed.action_id):
        found = _whether_it_still_stands(state, claimed.planned, descriptor, resumption)
        acted_at = _when_it_was_made(claimed)
        _announced_where_none_is_on_file(state, acted_at, resumption)

        if found.still_argus_s is not True:
            return _the_resumed_walk_stops(_said_with_what_was_found(
                _CHANGED_SINCE_IT_WAS_MADE if found.still_argus_s is False
                else _NOBODY_CAN_SAY_IT_STILL_STANDS,
                found.found
            ))

        return _the_change_watched(state, descriptor, acted_at, claimed.claimed_at,
                                   resumption)


def _whether_it_still_stands(state: IncidentState,
                             planned: Planned[Any] | None,
                             descriptor: UndoDescriptor,
                             resumption: Resumption) -> ChangeFound:
    """The estate's answer to whether a change made is still as Argus left it -
    or, where the read itself failed, nobody can say, in its own words. A lost
    run raises: the incident is another claim's walk."""
    try:
        return resumption.resuming.still_argus_s(planned, descriptor, replay=resumption.replay)
    except Exception as error:
        if was_lost(error):
            raise

        logger.warning("whether a resumed change still stands could not be read",
                       exc_info=True, extra={"incident_id": state.incident_id})

        return ChangeFound(still_argus_s=None, found=said_in_its_words(error))


def _the_change_watched(state: IncidentState,
                        descriptor: UndoDescriptor,
                        acted_at: datetime | None,
                        acted_from: datetime,
                        resumption: Resumption) -> StateDelta:
    """A change an earlier worker made, watched as the live walk watches it and
    recorded as the live walk records it - unless the metrics no longer reach
    back to when the incident began, when whether it helped cannot be judged
    and it is handed over, still standing, rather than watched.

    `acted_at` is when it was made, for the record; `acted_from` is what the
    watch dates the action from - the claim, written before the write was sent,
    as the live walk dates it.

    Acted for the claim's own row by whoever calls it, so a refutation the
    watch puts back is a write marked as that action's.
    """
    in_hand = the_action_in_hand(state)

    if not _the_metrics_reach_back(state, resumption):
        return _the_resumed_walk_stops(_THE_METRICS_NO_LONGER_REACH_BACK)

    publish(AgentInvoked(incident_id=state.incident_id, agent=Actor.MITIGATION),
            resumption.publisher)
    result = resumption.resuming.watch(
        in_hand.action.proposed_action,
        performed_as_recorded(in_hand.action.proposed_action, descriptor),
        acted_from=acted_from,
        **what_the_wait_is_handed(state, resumption.still_wanted, resumption.publisher),
        put_back_owed=partial(
            the_put_back_is_owed,
            resumption.owe_a_put_back,
            incident_id=state.incident_id,
            hypothesis_id=in_hand.hypothesis.id
        ),
        replay=resumption.replay
    )

    return the_attempt_recorded(state, result, acted_at, resumption.complete_action,
                                resumption.record_outcome, resumption.publisher)


def _the_put_back_resumed(state: IncidentState,
                          claimed: ClaimedAction,
                          resumption: Resumption) -> StateDelta:
    """A change owed back: the watch refuted it and the worker died before
    putting it back. Put back for what the watch found - not watched again, not
    made again - said in the words the walk that made it used, and recorded as
    the live walk records its put-back. The row already says it is owed back,
    so it is neither owed again nor moved on."""
    action = the_action_in_hand(state).action.proposed_action
    descriptor, because = claimed.undo_descriptor, claimed.put_back_because

    if descriptor is None or because is None:
        return _the_resumed_walk_stops(_A_CHANGE_MADE_AND_NEVER_RECORDED)

    publish(AgentInvoked(incident_id=state.incident_id, agent=Actor.MITIGATION),
            resumption.publisher)

    with resumption.acting_for(claimed.action_id):
        result = resumption.resuming.settle(
            action.action_type,
            performed_as_recorded(action, descriptor),
            because,
            still_wanted=partial(resumption.still_wanted, state.incident_id),
            replay=resumption.replay
        )

    return the_attempt_recorded(state, result, _when_it_was_made(claimed),
                                resumption.complete_action, resumption.record_outcome,
                                resumption.publisher)


def _the_change_was_found_made(resumption: Resumption,
                               claimed: ClaimedAction,
                               undo_descriptor: UndoDescriptor | None,
                               *,
                               state: IncidentState) -> None:
    """What a resumed read's refusal says of a change that landed before
    somebody overtook it: put on the claim as made, with what puts it back - at
    no moment, since the refusal gives none and this walk's clock would date it
    minutes after it happened - and announced where no line for the claim is
    on file, dated by the claim, the nearest moment the row has."""
    the_claim_is_told(state, resumption.advance_action, ActionProgress.PERFORMED,
                      undo_descriptor=undo_descriptor, performed_at=None)
    _announced_where_none_is_on_file(state, claimed.claimed_at, resumption)


def _the_plan_is_put_on_the_claim(state: IncidentState,
                                  planned: Planned[Any],
                                  resumption: Resumption) -> None:
    """Writes the plan this walk takes a claim's action on onto a claim written
    with none, before the write - so a walk resumed after this one dies asks
    after the change on the plan it was taken on.

    A write that fails raises, and the change is not made: a write made with
    the plan nowhere on the claim leaves a walk resumed after this one to plan
    again - a flag's plan then refused as spent, and a change that landed read
    as never attempted. The live walk never writes without its claim carrying
    the plan, and nothing is made yet, so the run's failure costs only its
    escalation.
    """
    resumption.resuming.plan_the_claim(state.incident_id,
                                       hypothesis_id=the_action_in_hand(state).hypothesis.id,
                                       planned=planned)


def _announced_where_none_is_on_file(state: IncidentState,
                                     at: datetime | None,
                                     resumption: Resumption) -> None:
    """The line saying the action was taken, dated when the change was made -
    where the dead worker died before announcing it. It announced whether or
    not its own advance landed, so a line can be on file for a claim with
    nothing after it; two would read as Argus acting twice."""
    in_hand = the_action_in_hand(state)

    if at is None or resumption.resuming.announced(state.incident_id, in_hand.hypothesis.id):
        return

    action = in_hand.action.proposed_action
    publish(
        ActionTaken(
            incident_id=state.incident_id,
            hypothesis_id=in_hand.hypothesis.id,
            candidate_number=in_hand.hypothesis.number,
            action_type=action.action_type,
            subject=action.subject,
            enabled=action.direction,
            a_dependency_of=whose_dependency_was_acted_on(action, state.alert.service),
            accelerator=action.pinned_to,
            at=at
        ),
        resumption.publisher
    )


def _when_it_was_made(claimed: ClaimedAction) -> datetime | None:
    """When the row says its change was made, for the round that remembers the
    attempt: the moment it was made where the row keeps one, the claim's -
    written just before the change - for a change made at no recorded moment,
    and nothing for a change never made, as the live walk tells it."""
    if claimed.progress.its_change_was_made() is not True:
        return None

    return claimed.performed_at if claimed.performed_at is not None else claimed.claimed_at


def _when_the_incident_began(state: IncidentState) -> datetime | None:
    """The instant the incident began: the investigation's minute, else the
    one the alert stated, else when the alert fired - `None` where nothing
    states one."""
    if state.history.onset is not None:
        return parse_iso(state.history.onset.minute)

    return state.alert.stated_onset if state.alert.stated_onset is not None \
        else state.alert.started_at


def _the_metrics_reach_back(state: IncidentState, resumption: Resumption) -> bool:
    """Whether the metrics kept still reach back to when the incident began -
    the oldest minute kept included - so a change watched now can be judged
    against the service as it was before. An incident nothing dates is watched,
    as the live walk watches it: no window can be said to have passed it."""
    began = _when_the_incident_began(state)

    return began is None or resumption.now() - began <= resumption.resuming.metrics_window


def _said_with_what_was_found(said: str, found: str | None) -> str:
    """`said`, and what the estate's read found where it said anything."""
    return said if found is None else f"{said}: {found}"


def _the_resumed_walk_stops(why: str) -> StateDelta:
    """The incident handed to a person by a resumed walk that cannot carry the
    earlier attempt on, saying `why` in the words a person reads.

    Said as the walk's ending, escalated, and not as a status: the status is
    `status_after`'s to draw from the ending, and the wrapper's to write with
    the sentence that accounts for it."""
    return StateDelta(
        ending=Escalated(),
        narration=Narration(action="mitigation resumed", detail=why)
    )


