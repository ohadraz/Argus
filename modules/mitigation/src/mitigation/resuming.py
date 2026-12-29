"""Picking up the attempt of a worker that died inside the mitigation step, at
the step its claim records (spec §11.1)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import Any, Final, Protocol

from core import parse_iso, said_in_its_words
from incident_events import (
    ActionTaken,
    Actor,
    AgentInvoked,
    MitigationResumed,
    publish,
)
from mitigation_contract import (
    Action,
    ActionProgress,
    ChangeFound,
    ClaimedAction,
    Made,
    NotMade,
    Outcome,
    OutcomeUnknown,
    Planned,
    Refusal,
    UndoDescriptor,
    UnreadVerdict,
    Verdict,
    why_it_was_refused,
)

from mitigation.attempt_steps import (
    AttemptAnswer,
    AttemptCollaborators,
    AttemptFor,
    Course,
    HandedOver,
    Reached,
    nobody_can_say_whether_it_was_carried_out,
    taken,
    the_attempt_recorded,
    the_claim_is_told_made,
    the_claim_is_told_nobody_can_say,
    the_platform_found_unreachable,
    the_put_back_is_owed,
    what_the_wait_is_handed,
    what_was_put_back,
    whose_dependency_was_acted_on,
)
from mitigation.autonomy import Admitted
from mitigation.kinds import performed_as_recorded
from mitigation.trying import NobodyCanSay, stopped_before_it_was_taken

logger = logging.getLogger(__name__)

# How a resumed attempt hands an incident over, in the words a person reads. A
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


class ResumeTheAttempt(Protocol):
    """Picks up the attempt a worker that died inside the mitigation step left
    on its claim (`the_earlier_attempt_resumed`).

    An attempt hands every claim an earlier walk holds to it and answers with
    what it answers, so it is a seam `Attempts` is built with, defaulting to the
    real resume."""

    def __call__(self,
                 attempt: AttemptFor,
                 claimed: ClaimedAction | None,
                 collaborators: AttemptCollaborators,
                 /,
                 *,
                 admission: Admitted[Action] | Refusal,
                 planned: Planned[Any] | None,
                 refused: Outcome | None) -> AttemptAnswer: ...


@dataclass(frozen=True)
class Resumption(AttemptCollaborators):
    """What an attempt refused the claim carries into picking the earlier
    attempt up: the policy's answer for the action, this attempt's own plan or
    the refusal of it, and every collaborator it was built with or handed that a
    resumed attempt can reach.

    The answer is an admission or a refusal, and it is asked for only where the
    action would be taken anew (`_the_claim_taken`). Everything else a resumed
    attempt does - reading whether the change was made, watching one that was,
    putting back one owed back - is about a change already made, and goes on
    whichever it is. An attempt the policy refused has no plan of its own: a
    plan is the first step of a new write, and none follows."""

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
        """`collaborators`, with what this attempt carries into picking the
        earlier attempt up."""
        return cls(
            admission=admission, planned=planned, refused=refused,
            estate=collaborators.estate, ledger=collaborators.ledger,
            take=collaborators.take, still_wanted=collaborators.still_wanted,
            acting_for=collaborators.acting_for,
            publisher=collaborators.publisher, now=collaborators.now,
            replay=collaborators.replay
        )


def the_earlier_attempt_resumed(attempt: AttemptFor,
                                claimed: ClaimedAction | None,
                                collaborators: AttemptCollaborators,
                                /,
                                *,
                                admission: Admitted[Action] | Refusal,
                                planned: Planned[Any] | None,
                                refused: Outcome | None) -> AttemptAnswer:
    """What an attempt resumed inside the mitigation step answers with, picking
    the earlier attempt up at the step its row records (spec §11.1).

    `collaborators` are the attempt's, and `admission`, `planned` and `refused`
    what this attempt carries in: the policy's answer for the action, and this
    attempt's own plan or the refusal of it (`Resumption`).

    An outcome on file means the earlier attempt finished: this attempt reports
    the verdict it reached, and the walk carries on as though it had reached it
    - the verdict the attempt that recorded it reported, rather than a reading
    of its own. An outcome nobody here can read hands the incident over without
    asking anything: a verdict was reached, and every answer available would be
    wrong.

    No outcome means the worker died mid-action, and the claim's progress says
    how far it got - each step asked of the estate rather than taken on either
    attempt's memory, since the estate is the only record of what a process
    that no longer exists managed to do. Only claimed, the change is asked after
    (`_the_claim_resumed`); told as made, it is asked whether it still stands
    and watched (`_the_change_made_resumed`); owed back, it is put back
    (`_the_put_back_resumed`). Told as unknown, an earlier resume already failed
    to find out, and the incident is handed over on that - asking again could
    only be read as licence to act a second time on a change somebody may
    already have made.
    """
    resumption = Resumption.of(collaborators, admission=admission, planned=planned,
                               refused=refused)
    hypothesis = attempt.hypothesis

    outcome = claimed.outcome if claimed is not None else None

    if isinstance(outcome, UnreadVerdict):
        return _the_resumed_attempt_stops(
            f"an earlier attempt already acted on this explanation, and recorded an "
            f"outcome this version cannot read: {outcome}"
        )

    if claimed is not None and outcome is not None:
        # The account of the gap, and not of the verdict: that was published by
        # the attempt that reached it, in the transaction that recorded it, and
        # its line stands when the step is run again. This says a second walk
        # picked the incident up and read the answer back, which is the
        # difference between Argus having tried once and twice.
        #
        # Published rather than narrated because this branch moves the incident
        # only for two of its three outcomes - a refuted attempt leaves it
        # mitigating - and an account that appeared for some verdicts and not
        # others is worse than none.
        publish(
            MitigationResumed(
                incident_id=attempt.incident_id,
                hypothesis_id=hypothesis.id,
                outcome=outcome
            ),
            resumption.publisher
        )

        return Reached(
            verdict=outcome,
            # Why the change was owed back, which is how it did not help. Told
            # outright, `None` included, where the change left nothing to put
            # back and the claim keeps no reason: left unset, the walk would keep
            # an earlier round's and hand it on as this action's.
            because=claimed.put_back_because,
            acted_at=_when_it_was_made(claimed),
            unreachable=the_platform_found_unreachable(attempt, outcome,
                                                       resumption.publisher),
            course=Course.RESUMED,
            detail=f"an earlier attempt already acted on this explanation: {outcome}",
            put_back=what_was_put_back(outcome, claimed.undone, claimed.undo_descriptor)
        )

    if claimed is None or claimed.progress is ActionProgress.UNKNOWN:
        return _the_resumed_attempt_stops(_A_CHANGE_NOBODY_CAN_ACCOUNT_FOR)

    match claimed.progress:
        case ActionProgress.CLAIMED:
            return _the_claim_resumed(attempt, claimed, resumption)
        case ActionProgress.PERFORMED:
            return _the_change_made_resumed(attempt, claimed, resumption)
        case ActionProgress.PUTTING_BACK:
            return _the_put_back_resumed(attempt, claimed, resumption)
        case _:
            # Not performed with no outcome recorded against it: a row no attempt
            # writes, so one nothing here can account for.
            return _the_resumed_attempt_stops(_A_CHANGE_NOBODY_CAN_ACCOUNT_FOR)


def _the_claim_resumed(attempt: AttemptFor,
                       claimed: ClaimedAction,
                       resumption: Resumption) -> AttemptAnswer:
    """A claim and nothing more: the dead worker may or may not have made its
    change, and the estate is asked first - before anybody is asked whether it
    is still wanted, so a change found made is never recorded as one not taken.

    Asked on the plan the claim was written with, the write's own rule without
    the write. A claim written with none - its plan was refused and the worker
    died before recording it - has this attempt's own plan, there being no
    other. A restart or a discard has no plan and no record of whether it ran,
    and is never done twice on a guess: it is handed over as nobody can say.

    Made, the row is moved on to made with what the estate says puts it back
    and when, and carried on as a change told as made. Not made, the action is
    taken on the plan as the live attempt takes it, its compare guarding the gap
    - and what the read said of the claim's is out there all the same, a
    suspension standing, is recorded as left behind wherever taking it ends
    before its own change. Somebody's change since is the live write's refusal,
    recorded as the live attempt records it - where this claim's change had
    landed first, the row is moved on to made at no moment the estate gave, and
    dated by the claim, the nearest it has. Nobody can say is kept on the claim,
    with whatever the refusal carried of the claim's, which is final, and handed
    over with nothing settled.

    A claim written with no plan is taken on this attempt's, written onto the
    claim first: the plan lives on the claim, and the write compares with it. An
    attempt the autonomy policy refused made no plan, so a claim written with
    none is handed over as nobody can say, as a restart's is - nothing can be
    asked of the estate without a plan, and nothing will be taken.
    """
    action = attempt.action
    planned = claimed.planned if claimed.planned is not None else resumption.planned

    if planned is None:
        if resumption.refused is not None:
            # The plan was refused, by the dead worker's attempt and by this
            # one: nothing was written, and the refusal is the attempt.
            result = (resumption.refused if resumption.still_wanted()
                      else stopped_before_it_was_taken())

            return the_attempt_recorded(attempt, result, None, resumption.ledger,
                                        resumption.publisher)

        the_claim_is_told_nobody_can_say(attempt, resumption.ledger, undo_descriptor=None)

        return _the_resumed_attempt_stops(_A_CHANGE_NOBODY_CAN_ACCOUNT_FOR)

    if claimed.planned is None:
        _the_plan_is_put_on_the_claim(attempt, planned, resumption)

    with resumption.acting_for(claimed.action_id):
        answer = resumption.estate.whether_it_was_made(
            action, planned,
            change_made=partial(_the_change_was_found_made, resumption, claimed,
                                attempt=attempt),
            replay=resumption.replay
        )

        if isinstance(answer, NobodyCanSay):
            the_claim_is_told_nobody_can_say(attempt, resumption.ledger,
                                             undo_descriptor=answer.left_behind)

            return _the_resumed_attempt_stops(_A_CHANGE_NOBODY_CAN_ACCOUNT_FOR)

        if isinstance(answer, Outcome):
            # Rule 6: a change made - this claim's, landed before somebody
            # overtook it - is dated by the claim, the estate giving no moment.
            return the_attempt_recorded(attempt, answer,
                                        claimed.claimed_at if answer.performed else None,
                                        resumption.ledger, resumption.publisher)

        if isinstance(answer, Made):
            return _the_found_made_carried_on(attempt, claimed, answer, resumption)

        return _the_claim_taken(attempt, claimed, planned, answer, resumption)


def _the_found_made_carried_on(attempt: AttemptFor,
                               claimed: ClaimedAction,
                               made: Made[Any],
                               resumption: Resumption) -> AttemptAnswer:
    """A claimed change found made: moved on to made, dated by when the estate
    says it was - the only record of when it happened, and no moment at all
    where the estate has none, never this attempt's clock - then announced where
    nothing is on file, and watched as a change told as made is, from its
    claim: when the estate says it was made is when it was said, and can be a
    minute after the service acted."""
    the_claim_is_told_made(attempt, resumption.ledger,
                           undo_descriptor=made.descriptor, performed_at=made.made_at)
    acted_at = made.made_at if made.made_at is not None else claimed.claimed_at
    _announced_where_none_is_on_file(attempt, acted_at, resumption)

    return _the_change_watched(attempt, made.descriptor, acted_at, claimed.claimed_at,
                               resumption)


def _the_claim_taken(attempt: AttemptFor,
                     claimed: ClaimedAction,
                     planned: Planned[Any],
                     not_made: NotMade[Any],
                     resumption: Resumption) -> AttemptAnswer:
    """A claimed change found not made, taken on its plan as the live attempt
    takes it, and dated from its claim as the live attempt dates it - unless the
    autonomy policy now refuses it, when it is a new write nobody admitted
    (`_the_retake_refused`), or the metrics can no longer judge it, when a
    change nobody can judge is not made. Either way, what the read said of the
    claim's is out there all the same is recorded as left behind where the
    attempt ends before its own change, and known: nothing else of the claim's
    was made."""
    left_behind = not_made.left_behind

    if isinstance(resumption.admission, Refusal):
        return _the_retake_refused(attempt, resumption.admission, left_behind, resumption)

    if not _the_metrics_reach_back(attempt, resumption):
        the_attempt_recorded(
            attempt,
            Outcome(verdict=Verdict.ESCALATED, detail=_THE_METRICS_NO_LONGER_REACH_BACK,
                    undo_descriptor=left_behind, left_behind_known=True, judged=False,
                    performed=False),
            None, resumption.ledger, resumption.publisher
        )

        return _the_resumed_attempt_stops(_THE_METRICS_NO_LONGER_REACH_BACK)

    publish(AgentInvoked(incident_id=attempt.incident_id, agent=Actor.MITIGATION),
            resumption.publisher)
    announced: list[ActionTaken] = []

    try:
        # Dated from the claim, as the live attempt dates it: it was written
        # before this write as it was before the one that was lost.
        result = taken(attempt, resumption, resumption.admission, planned,
                       acted_from=claimed.claimed_at, announced=announced)
    except OutcomeUnknown:
        # As the live attempt handles it: nobody can say whether it was carried
        # out. What the read before it said still stands of the claim's is kept,
        # since that much is known.
        logger.warning("the action was asked for and its answer was lost",
                       exc_info=True)

        return nobody_can_say_whether_it_was_carried_out(attempt, resumption.ledger,
                                                         left_behind=left_behind)

    if not result.performed and result.undo_descriptor is None and left_behind is not None:
        result = result.model_copy(update={"undo_descriptor": left_behind})

    return the_attempt_recorded(attempt, result, announced[0].at if announced else None,
                                resumption.ledger, resumption.publisher)


def _the_retake_refused(attempt: AttemptFor,
                        refusal: Refusal,
                        left_behind: UndoDescriptor | None,
                        resumption: Resumption) -> AttemptAnswer:
    """A claimed change found not made, on an attempt the autonomy policy now
    refuses: not taken, and the incident handed to a person.

    Taking it now would be a new write, and nothing admitted it - the declared
    set or the register narrowed while the walk was down. The claim is settled
    rather than left open, as a tier's refusal of the write settles it: not
    performed, with the refusal's sentence as the reason, and what the read said
    of the claim's is out there all the same as left behind - known, since
    nothing else of it was made. An open claim would keep its subject closed to
    every incident after this one for a change nobody made.
    """
    action = attempt.action

    because = why_it_was_refused(refusal)
    logger.warning("a claimed action not admitted when it came to be taken again",
                   extra={"refusal": refusal,
                          "action_type": action.action_type,
                          "subject": action.subject})
    the_attempt_recorded(
        attempt,
        Outcome(verdict=Verdict.ESCALATED, detail=because, undo_descriptor=left_behind,
                left_behind_known=True, judged=False, performed=False,
                not_performed_because=because),
        None, resumption.ledger, resumption.publisher
    )

    return _the_resumed_attempt_stops(because)


def _the_change_made_resumed(attempt: AttemptFor,
                             claimed: ClaimedAction,
                             resumption: Resumption) -> AttemptAnswer:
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
    acted_at = _when_it_was_made(claimed)
    _announced_where_none_is_on_file(attempt, acted_at, resumption)

    if descriptor is None:
        return _the_resumed_attempt_stops(_A_CHANGE_MADE_AND_NEVER_RECORDED)

    with resumption.acting_for(claimed.action_id):
        found = _whether_it_still_stands(attempt, claimed.planned, descriptor, resumption)

        if found.still_argus_s is not True:
            return _the_resumed_attempt_stops(_said_with_what_was_found(
                _CHANGED_SINCE_IT_WAS_MADE if found.still_argus_s is False
                else _NOBODY_CAN_SAY_IT_STILL_STANDS,
                found.found
            ))

        return _the_change_watched(attempt, descriptor, acted_at, claimed.claimed_at,
                                   resumption)


def _whether_it_still_stands(attempt: AttemptFor,
                             planned: Planned[Any] | None,
                             descriptor: UndoDescriptor,
                             resumption: Resumption) -> ChangeFound:
    """The estate's answer to whether a change made is still as Argus left it -
    or, where the read itself failed, nobody can say, in its own words. A lost
    run raises: the incident is another claim's walk."""
    try:
        return resumption.estate.still_argus_s(planned, descriptor, replay=resumption.replay)
    except Exception as error:
        logger.warning("whether a resumed change still stands could not be read",
                       exc_info=True, extra={"hypothesis_id": attempt.hypothesis.id})

        return ChangeFound(still_argus_s=None, found=said_in_its_words(error))


def _the_change_watched(attempt: AttemptFor,
                        descriptor: UndoDescriptor,
                        acted_at: datetime | None,
                        acted_from: datetime,
                        resumption: Resumption) -> AttemptAnswer:
    """A change an earlier worker made, watched as the live attempt watches it
    and recorded as the live attempt records it - unless the metrics no longer
    reach back to when the incident began, when whether it helped cannot be
    judged and it is handed over, still standing, rather than watched.

    `acted_at` is when it was made, for the record; `acted_from` is what the
    watch dates the action from - the claim, written before the write was sent,
    as the live attempt dates it.

    Acted for the claim's own row by whoever calls it, so a refutation the
    watch puts back is a write marked as that action's.
    """
    if not _the_metrics_reach_back(attempt, resumption):
        return _the_resumed_attempt_stops(_THE_METRICS_NO_LONGER_REACH_BACK)

    publish(AgentInvoked(incident_id=attempt.incident_id, agent=Actor.MITIGATION),
            resumption.publisher)
    result = resumption.estate.watch(
        attempt.action,
        performed_as_recorded(attempt.action, descriptor),
        acted_from=acted_from,
        waiting_on=what_the_wait_is_handed(attempt, resumption.still_wanted),
        put_back_owed=partial(
            the_put_back_is_owed,
            resumption.ledger,
            incident_id=attempt.incident_id,
            hypothesis_id=attempt.hypothesis.id
        ),
        replay=resumption.replay
    )

    return the_attempt_recorded(attempt, result, acted_at, resumption.ledger,
                                resumption.publisher)


def _the_put_back_resumed(attempt: AttemptFor,
                          claimed: ClaimedAction,
                          resumption: Resumption) -> AttemptAnswer:
    """A change owed back: the watch refuted it and the worker died before
    putting it back. Put back for what the watch found - not watched again, not
    made again - said in the words the attempt that made it used, and recorded
    as the live attempt records its put-back. The row already says it is owed
    back, so it is neither owed again nor moved on."""
    action = attempt.action
    descriptor, because = claimed.undo_descriptor, claimed.put_back_because

    if descriptor is None or because is None:
        return _the_resumed_attempt_stops(_A_CHANGE_MADE_AND_NEVER_RECORDED)

    publish(AgentInvoked(incident_id=attempt.incident_id, agent=Actor.MITIGATION),
            resumption.publisher)

    with resumption.acting_for(claimed.action_id):
        result = resumption.estate.settle(
            action.action_type,
            performed_as_recorded(action, descriptor),
            because,
            still_wanted=resumption.still_wanted,
            replay=resumption.replay
        )

    return the_attempt_recorded(attempt, result, _when_it_was_made(claimed),
                                resumption.ledger, resumption.publisher)


def _the_change_was_found_made(resumption: Resumption,
                               claimed: ClaimedAction,
                               undo_descriptor: UndoDescriptor | None,
                               *,
                               attempt: AttemptFor) -> None:
    """What a resumed read's refusal says of a change that landed before
    somebody overtook it: put on the claim as made, with what puts it back - at
    no moment, since the refusal gives none and this attempt's clock would date
    it minutes after it happened - and announced where no line for the claim is
    on file, dated by the claim, the nearest moment the row has."""
    the_claim_is_told_made(attempt, resumption.ledger,
                           undo_descriptor=undo_descriptor, performed_at=None)
    _announced_where_none_is_on_file(attempt, claimed.claimed_at, resumption)


def _the_plan_is_put_on_the_claim(attempt: AttemptFor,
                                  planned: Planned[Any],
                                  resumption: Resumption) -> None:
    """Writes the plan this attempt takes a claim's action on onto a claim
    written with none, before the write - so an attempt resumed after this one
    dies asks after the change on the plan it was taken on.

    A write that fails raises, and the change is not made: a write made with
    the plan nowhere on the claim leaves an attempt resumed after this one to
    plan again - a flag's plan then refused as spent, and a change that landed
    read as never attempted. The live attempt never writes without its claim
    carrying the plan, and nothing is made yet, so the run's failure costs only
    its escalation.
    """
    resumption.ledger.plan(attempt.incident_id, hypothesis_id=attempt.hypothesis.id,
                           planned=planned)


def _announced_where_none_is_on_file(attempt: AttemptFor,
                                     at: datetime | None,
                                     resumption: Resumption) -> None:
    """The line saying the action was taken, dated when the change was made -
    where the dead worker died before announcing it. It announced whether or
    not its own advance landed, so a line can be on file for a claim with
    nothing after it; two would read as Argus acting twice."""
    if at is None or resumption.ledger.action_announced(attempt.incident_id,
                                                        attempt.hypothesis.id):
        return

    action = attempt.action
    publish(
        ActionTaken(
            incident_id=attempt.incident_id,
            hypothesis_id=attempt.hypothesis.id,
            candidate_number=attempt.hypothesis.number,
            action_type=action.action_type,
            subject=action.subject,
            enabled=action.direction,
            a_dependency_of=whose_dependency_was_acted_on(action, attempt.alert.service),
            accelerator=action.pinned_to,
            at=at
        ),
        resumption.publisher
    )


def _when_it_was_made(claimed: ClaimedAction) -> datetime | None:
    """When the row says its change was made, for the round that remembers the
    attempt: the moment it was made where the row keeps one, the claim's -
    written just before the change - for a change made at no recorded moment,
    and nothing for a change never made, as the live attempt tells it."""
    if claimed.progress.its_change_was_made() is not True:
        return None

    return claimed.performed_at if claimed.performed_at is not None else claimed.claimed_at


def _when_the_incident_began(attempt: AttemptFor) -> datetime | None:
    """The instant the incident began: the investigation's minute, else the
    one the alert stated, else when the alert fired - `None` where nothing
    states one."""
    if attempt.incident_began is not None:
        return parse_iso(attempt.incident_began.minute)

    return attempt.alert.stated_onset if attempt.alert.stated_onset is not None \
        else attempt.alert.started_at


def _the_metrics_reach_back(attempt: AttemptFor, resumption: Resumption) -> bool:
    """Whether the metrics kept still reach back to when the incident began -
    the oldest minute kept included - so a change watched now can be judged
    against the service as it was before. An incident nothing dates is watched,
    as the live attempt watches it: no window can be said to have passed it."""
    began = _when_the_incident_began(attempt)

    return began is None or resumption.now() - began <= resumption.estate.metrics_window


def _said_with_what_was_found(said: str, found: str | None) -> str:
    """`said`, and what the estate's read found where it said anything."""
    return said if found is None else f"{said}: {found}"


def _the_resumed_attempt_stops(why: str) -> HandedOver:
    """The incident handed to a person by a resumed attempt that cannot carry the
    earlier attempt on, saying `why` in the words a person reads.

    Said as an attempt handed over, and not as a status: the status is the
    walk's to draw from it, with the sentence that accounts for it."""
    return HandedOver(course=Course.RESUMED, detail=why)
