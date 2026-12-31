"""The steps of a mitigation attempt that the live attempt and a resumed one both
take: taking the action, saying the change was made and owed back, and
recording what came of it on its claim and its candidate."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from functools import partial
from typing import Any, Final

from core import Now
from core.models import AlarmClaim, Alert
from core.still_wanted import StillWanted
from incident_events import (
    ActionTaken,
    PlatformUnavailable,
    Publisher,
    VerdictReached,
    publish,
)
from investigation_contract import EstablishedOnset, Hypothesis
from mitigation_contract import (
    Action,
    ActionProgress,
    CandidateResult,
    Outcome,
    Planned,
    Platform,
    UndoDescriptor,
    Undone,
    Verdict,
    the_actions_through,
    the_kind,
)

from mitigation.attempt_ledger import AttemptLedger
from mitigation.autonomy import Admitted
from mitigation.ports import ActingFor, Resuming, TakeAction
from mitigation.trying import IncidentWaitedOn

logger = logging.getLogger(__name__)

# What a person reading the incident is told of an action asked for whose
# answer never came back.
_A_CHANGE_LOST_AFTER_IT_WAS_ASKED_FOR: Final = (
    "this action was asked for and its answer never came back, so nothing can "
    "say whether it was carried out"
)


@dataclass(frozen=True)
class AttemptFor:
    """What the walk knows of the attempt it hands over: the incident, the alert
    that opened it, the candidate under test and the action proposed for it -
    and the minute the investigation dated the incident from and how it is
    known, where it dated one."""

    incident_id: str
    alert: Alert
    hypothesis: Hypothesis
    action: Action
    incident_began: EstablishedOnset | None


class Course(StrEnum):
    """Which course the attempt took to its answer, which the walk says it by.

    `attempted` is an attempt that took the action, or tried to; `resumed` one
    that picked up a claim an earlier worker left; `refused` one that was
    refused before anything was claimed, or as it was."""

    ATTEMPTED = "attempted"
    RESUMED = "resumed"
    REFUSED = "refused"


@dataclass(frozen=True)
class Reached:
    """A verdict the attempt came to, or the one an earlier attempt filed.

    `because` is how a verdict that did not help failed to - for the round that
    reads this attempt, which is told that and nothing else about it - and
    `acted_at` when the change was made, `None` where none was. Both are told
    outright, `None` included: left unsaid, the walk would keep an earlier
    round's and hand it on as this one's. `unreachable` is the platform this
    attempt learnt does not answer, where it learnt one. `detail` is what a
    person reading the incident is told of the attempt.

    `put_back` is the change that was refuted and put back, `None` where nothing was.
    It is what `Attempts` waits on before it answers, and nothing the walk reads.
    """

    verdict: Verdict
    because: str | None
    acted_at: datetime | None
    unreachable: Platform | None
    course: Course
    detail: str
    put_back: UndoDescriptor | None = None


@dataclass(frozen=True)
class Announced:
    """The line saying the change was made, and whether the account has it:
    `told` where it was kept with the row, and not where neither was."""

    line: ActionTaken
    told: bool

    @property
    def untold(self) -> ActionTaken | None:
        """The line where it is still to be told, for the settlement to tell."""
        return None if self.told else self.line


@dataclass
class Announcement:
    """The line of the one change an attempt makes, left here once it is made - and
    nothing for an attempt that ended before its write."""

    left: Announced | None = None

    @property
    def made_at(self) -> datetime | None:
        """When the line says the change was made."""
        return self.left.line.at if self.left is not None else None

    @property
    def untold(self) -> ActionTaken | None:
        """The line where it is still to be told, for the settlement to tell."""
        return self.left.untold if self.left is not None else None


@dataclass(frozen=True)
class HandedOver:
    """An attempt that ends with the incident handed to a person, carrying no
    verdict - nothing was measured, or nothing can be from here on - and saying why
    in `detail`."""

    course: Course
    detail: str


type AttemptAnswer = Reached | HandedOver


def taken(attempt: AttemptFor,
          collaborators: AttemptCollaborators,
          admitted: Admitted[Action],
          planned: Planned[Any] | None,
          *,
          acted_from: datetime,
          announcement: Announcement) -> Outcome:
    """Takes the admitted action on its plan, for whichever claim its caller
    acts for, and answers with what came of it - leaving in `announcement` the line
    of the change, where one was made."""
    hypothesis = attempt.hypothesis

    return collaborators.take(
        admitted,
        # The plan the claim carries - this attempt's, or on a resume the
        # earlier claim's - and not one worked out again: the write
        # compares the estate with what the claim recorded.
        plan=planned,
        acted_from=acted_from,
        waiting_on=what_the_wait_is_handed(attempt, collaborators.still_wanted),
        change_made=partial(
            the_change_was_made,
            collaborators.ledger,
            announcement,
            collaborators.now,
            incident_id=attempt.incident_id,
            hypothesis_id=hypothesis.id,
            candidate_number=hypothesis.number,
            action=admitted.action,
            alerting_service=attempt.alert.service
        ),
        put_back_owed=partial(
            the_put_back_is_owed,
            collaborators.ledger,
            incident_id=attempt.incident_id,
            hypothesis_id=hypothesis.id
        )
    )


def what_the_wait_is_handed(attempt: AttemptFor,
                            still_wanted: StillWanted) -> IncidentWaitedOn:
    """What the verification wait is handed of the incident, whoever made the
    change it waits on.

    The incident travels with the action, so the verification wait - the
    longest silence in an incident - is narrated from inside Mitigation, where
    the looking actually happens. So does the question of whether anybody still
    wants it: that wait is the one stretch long enough for somebody to give up
    on it, and the only place in the walk where a withdrawal is noticed anywhere
    but a step's boundary. The minute the alert dated the incident to travels
    with them, because the wait has one more question to answer than a level:
    whether any of this incident's own minutes were ever published. Read off the
    alert rather than derived here, since the alert is the only thing that ever
    states one.
    """
    return IncidentWaitedOn(
        incident_id=attempt.incident_id,
        service=attempt.alert.service,
        still_wanted=still_wanted,
        onset=attempt.alert.stated_onset,
        # The minute the investigation dated the incident from, so the recovery is
        # measured from the calm before it and never dated before it.
        incident_began=attempt.incident_began,
        # The rule that paged, where the alert is about a series - the action
        # is judged by whether it stops firing. A finding's check runs on its
        # own schedule, so it keeps the confirmation it has.
        rule=(
            attempt.alert.rule
            if attempt.alert.claim is AlarmClaim.A_SERIES_CONDITION
            else None
        )
    )


def nobody_can_say_whether_it_was_carried_out(attempt: AttemptFor,
                                              ledger: AttemptLedger,
                                              *,
                                              left_behind: UndoDescriptor | None
                                              ) -> HandedOver:
    """The incident handed to a person, its claim kept as nobody can say, after
    the action was asked for and its answer never came back.

    The claim's answer is the one a resumed attempt gives a claim it cannot
    account for, so an attempt resumed after this one reads it and asks nothing
    again. No verdict is written - there is no outcome, and a settled row
    would say the attempt ended in one - and nothing is announced, since
    nothing is known to have been done. A claim that cannot be moved on is
    logged and the incident handed over all the same
    (`the_claim_is_told_nobody_can_say`).

    `left_behind` is what a read before the write said is out there of the
    claim's, and `None` where nothing said so. Never the plan, which the claim
    holds as its plan: that is what the estate is asked with before anything is
    put back, and kept as what was left it would be put back unasked.
    """
    the_claim_is_told_nobody_can_say(attempt, ledger, undo_descriptor=left_behind)

    return HandedOver(course=Course.ATTEMPTED, detail=_A_CHANGE_LOST_AFTER_IT_WAS_ASKED_FOR)


def the_attempt_recorded(attempt: AttemptFor,
                         result: Outcome,
                         acted_at: datetime | None,
                         ledger: AttemptLedger,
                         publisher: Publisher,
                         *,
                         untold: ActionTaken | None) -> Reached:
    """Records what came of the attempt on its claim and its candidate, and
    answers with the verdict the walk carries on with - whether the action was
    taken or its plan refused.

    `untold` is the line of a change the account was not told of, which the
    settlement tells before its verdict - `None` where it was told, or none was
    made."""
    hypothesis = attempt.hypothesis

    outcome = result.verdict

    # The verdict, what the candidate learnt and the line reporting it, in that
    # order and in one write. Announced first, as it was, a walk that stopped in
    # between left a verdict every reader could see and no action recording it.
    ledger.settle(
        attempt.incident_id,
        # The candidate this attempt is about, named while it is still in hand.
        # Recovering it later means matching the flag the action and the
        # hypothesis happen to share, which the walk makes unambiguous only by
        # refusing to act on one subject twice - a rule about not retrying a
        # move, not about identity.
        hypothesis_id=hypothesis.id,
        outcome=outcome,
        undo_descriptor=result.undo_descriptor,
        performed=result.performed,
        # What tells a refusal that asked for no change from one nobody can
        # account for, which the write-up says differently.
        left_behind_known=result.left_behind_known,
        # What putting a refuted change back did, so the cleanup after the
        # incident does not put it back a second time.
        undone=result.undone,
        # And which half of it came back, which the outcome alone cannot say
        # where it is not established. On the row and not the line: the line's
        # words already say which half remains.
        reconciliation_put_back=result.reconciliation_put_back,
        learnt=_what_the_candidate_learnt(result),
        untold=untold,
        narrating=VerdictReached(
            incident_id=attempt.incident_id,
            hypothesis_id=hypothesis.id,
            candidate_number=hypothesis.number,
            outcome=result.verdict,
            # What was reached for, and whether it was done: for an attempt
            # that ended before its write, this is the only line saying so.
            action_type=attempt.action.action_type,
            subject=attempt.action.subject,
            performed=result.performed,
            not_performed_because=result.not_performed_because,
            undone=result.undone,
            undone_detail=result.undone_detail,
            judged=result.judged
        )
    )

    return Reached(
        verdict=outcome,
        # Carried for the round that reads this attempt, which is told how it
        # did not help and nothing else about it.
        because=result.because,
        acted_at=acted_at,
        unreachable=the_platform_found_unreachable(attempt, outcome, publisher),
        course=Course.ATTEMPTED,
        detail=result.detail,
        put_back=what_was_put_back(outcome, result.undone, result.undo_descriptor)
    )


def what_was_put_back(verdict: Verdict | None,
                      undone: Undone | None,
                      undo_descriptor: UndoDescriptor | None) -> UndoDescriptor | None:
    """The change the attempt refuted and put back, `None` where it put none back.

    Only one restored: a change left as somebody set it was not written to, and one
    left standing or not established has no next candidate to spoil.
    """
    if verdict is Verdict.REFUTED and undone is Undone.RESTORED:
        return undo_descriptor

    return None


def the_platform_found_unreachable(attempt: AttemptFor,
                                   verdict: Verdict,
                                   publisher: Publisher) -> Platform | None:
    """The platform the attempt's verdict says does not answer, said as it is
    learnt - or `None`, and nothing said, for every other verdict.

    For the attempt that reached the verdict and for one that read it back off a
    settled claim alike: the walk carries the platform on either way, and the
    line is taken back with the rest of what followed the verdict when the step
    is run again.
    """
    if verdict is not Verdict.PLATFORM_UNREACHABLE:
        return None

    # Recorded here because here is the only place that holds both halves:
    # the verdict, and the action it came back from. Which platform an
    # action acts through is a property of its kind, so the platform is
    # derived from the action rather than named - the same verdict off a
    # flag revert means the flag provider is what did not answer, and an
    # attempt that named the deployment platform either way would have the
    # walk pass over three candidates that were never affected.
    unreachable = the_kind(attempt.action.action_type).platform
    # Published here because here is where it was learnt, and before the
    # candidate that follows - the stream is read as a story in the order it
    # happened, and an event explaining why later candidates went untried is
    # only an explanation if it stands before them.
    #
    # By the attempt rather than by the tier whose call failed. The tier
    # reported a failed call, which is not yet the fact that a platform is
    # unavailable to *this incident*, and a tier publishing against an
    # incident would be publishing about work it cannot see the shape of.
    #
    # Once, not once per candidate passed over: the fact is about the
    # platform, and this is the only place it is learnt.
    publish(
        PlatformUnavailable(
            incident_id=attempt.incident_id,
            platform=unreachable,
            actions_unavailable=the_actions_through(unreachable)
        ),
        publisher
    )

    return unreachable


def _what_the_candidate_learnt(result: Outcome) -> CandidateResult | None:
    """What the attempt's candidate keeps on its own row of what came of it, or
    `None` where it learnt nothing."""
    # This candidate was genuinely tested: an action was taken and the service
    # was watched to a verdict afterwards. The verdict is the answer it was
    # tested for, so it belongs on the candidate's own row and not only on the
    # timeline - a list of explanations with no sign of which one the walk was
    # on is a list nobody can read the incident from.
    #
    # Unless nothing was judged, in which case the candidate learns nothing.
    # Marking it tested would leave the incident claiming an explanation was
    # ruled out by an experiment that reached no verdict - an abandoned
    # attempt, or a wait whose every look at the service went unanswered. The
    # action's row still carries the change and its undo, because the flag
    # really was set and something has to put it back.
    #
    # Two clauses, and they answer different questions. A stop judges nothing
    # by definition - a person ended the incident, whatever the outcome says
    # about itself - so the verdict settles it here and an outcome that forgot
    # to say cannot talk the walk out of it. Everything else has to be asked,
    # because the verdict does not tell: `ESCALATED` is the word for a wait that
    # never saw the service *and* for a refutation whose change could not be put
    # back, and the second of those judged it.
    if result.verdict is not Verdict.STOPPED and result.judged:
        return CandidateResult(tested=True, result=result.verdict)

    # Not performed, and a tier said why: the candidate was passed over untested,
    # and its row keeps the reason as the gate's refusals keep theirs - the one
    # thing a reader of the list has for why this explanation was never tried.
    # Untested, so nothing here reads as a verdict on it.
    if not result.performed and result.not_performed_because is not None:
        return CandidateResult(tested=False, result=result.not_performed_because)

    return None


def _whose_dependency_was_acted_on(action: Action,
                                   alerting_service: str) -> str | None:
    """The service this action's subject is a dependency of, where it is one.

    `None` for the ordinary incident, in which the action is addressed to the
    service that alerted and there is nothing to explain. A name where it is
    not: Argus has just acted on something it was never paged about, and the
    reason it was allowed to - that the alerting service calls this one - lives
    in a register that an account of the incident cannot reach.

    Said here because this is the only party holding both halves. The agent
    that takes the action is not told which service alerted, and whatever
    renders the account is given events rather than the incident, so neither of
    them can compare the address against the service the alert named.

    It does not consult the register. What put this action past the gate is
    already the register's answer, and asking a second time would be a second
    answer able to disagree with the one authority rested on - so what is said
    is what is true of the address by construction: it is not the service that
    alerted.

    The address rather than the subject, which is the same distinction the gate
    draws and for the same reason. A flag's name is never the service that
    alerted, so deciding this by subject would announce every revert Argus makes
    as acting on a dependency - the clause meant to mark the unusual incident
    marking the commonest one instead.
    """
    addressed_to = action.service_addressed

    if addressed_to is None or addressed_to == alerting_service:
        return None

    return alerting_service


def the_change_was_made(ledger: AttemptLedger,
                        announcement: Announcement,
                        now: Now,
                        undo_descriptor: UndoDescriptor | None,
                        *,
                        incident_id: str,
                        hypothesis_id: str,
                        candidate_number: int,
                        action: Action,
                        alerting_service: str) -> None:
    """Puts on the claim that its change was made, and what would put it back,
    with the line that says so - and leaves the line in `announcement`, with
    whether the account has it.

    A write that fails is logged and the attempt goes on. The change is made
    by now, and the wait that follows is what judges it: abandoning it over a
    record would leave the world changed and unmeasured, where carrying on
    loses only an early copy - the settlement writes the same facts again once
    the wait has a verdict, the line among them. The early copy only ever
    mattered to a worker that dies during the wait, and this one is alive. All
    but a write refused for a lost run, which is no early copy: the walk no
    longer holds its run, and a wait from here would be nobody's walk watching
    production for minutes.

    Said here and nowhere earlier: before the write, an attempt the platform
    refused was told as done. By the attempt rather than by the agent that takes
    the action: the line names the candidate and the service that alerted, and
    the agent is handed neither - only what its wait needs of the incident
    (`IncidentWaitedOn`).
    """
    # The attempt's own moment for the change, on the clock the attempt dates
    # everything by, so an attempt resumed after this one dies dates the action
    # by it. Read before the line's own moment, as two readings.
    performed_at = now()
    line = _the_line_for(action, incident_id=incident_id, hypothesis_id=hypothesis_id,
                         candidate_number=candidate_number,
                         alerting_service=alerting_service, at=now())
    told = True

    try:
        ledger.mark_performed(incident_id, hypothesis_id=hypothesis_id,
                              undo_descriptor=undo_descriptor, performed_at=performed_at,
                              narrating=line)
    except Exception:
        told = False
        logger.warning("the change could not be recorded as made before the wait",
                       exc_info=True,
                       extra={"hypothesis_id": hypothesis_id})

    announcement.left = Announced(line=line, told=told)


def _the_line_for(action: Action,
                  *,
                  incident_id: str,
                  hypothesis_id: str,
                  candidate_number: int,
                  alerting_service: str,
                  at: datetime) -> ActionTaken:
    """The line saying `action` was taken, `at` when, for the candidate it was
    for."""
    return ActionTaken(
        incident_id=incident_id,
        hypothesis_id=hypothesis_id,
        candidate_number=candidate_number,
        action_type=action.action_type,
        subject=action.subject,
        enabled=action.direction,
        a_dependency_of=_whose_dependency_was_acted_on(action, alerting_service),
        accelerator=action.pinned_to,
        at=at
    )


def the_put_back_is_owed(ledger: AttemptLedger,
                         because: str,
                         *,
                         incident_id: str,
                         hypothesis_id: str) -> None:
    """Puts on the claim that its change was refuted and is owed back, with what
    the wait found - before the put-back is attempted.

    A write that fails is logged and the attempt goes on, for
    `the_change_was_made`'s reason: the put-back is what the refutation is
    owed, and the settlement writes the verdict whatever the early copy did -
    abandoning the attempt over a record would leave a refuted change standing.
    All but a write refused for a lost run: the walk no longer holds its run,
    and a put-back from here would be nobody's walk changing production.
    """
    try:
        ledger.owe_a_put_back(incident_id, hypothesis_id=hypothesis_id, because=because)
    except Exception:
        logger.warning("the put-back could not be recorded as owed before it was attempted",
                       exc_info=True,
                       extra={"hypothesis_id": hypothesis_id})


@dataclass(frozen=True)
class AttemptCollaborators:
    """Every collaborator an attempt was built with or handed that taking the
    action, or picking an earlier attempt up, can reach - gathered once per
    attempt, so the live attempt and a resumed one are handed the same."""

    estate: Resuming
    ledger: AttemptLedger
    take: TakeAction
    # The walk's question, already bound to this incident.
    still_wanted: StillWanted
    acting_for: ActingFor
    publisher: Publisher
    now: Now


def the_claim_is_told_made(attempt: AttemptFor,
                           ledger: AttemptLedger,
                           *,
                           undo_descriptor: UndoDescriptor | None,
                           performed_at: datetime | None,
                           acted_at: datetime) -> Announced:
    """Moves the claim on to its change made, as a resumed attempt found it, with
    the line that says so - and answers with the line and whether the account
    has it. The next walk to find the claim reads the answer rather than asking
    again.

    The row is told when the estate says the change was made, and told outright
    - `None` included - so a change the estate dates nowhere is never dated by
    this attempt's clock. The line is dated `acted_at`, where the attempt places
    the change: a claim still at its claim has no line, and one has to stand
    somewhere. A write that fails is logged and the attempt goes on, for
    `the_change_was_made`'s reason; all but a write refused for a lost run.
    """
    line = _the_line_for(attempt.action, incident_id=attempt.incident_id,
                         hypothesis_id=attempt.hypothesis.id,
                         candidate_number=attempt.hypothesis.number,
                         alerting_service=attempt.alert.service, at=acted_at)

    try:
        ledger.mark_performed(attempt.incident_id, hypothesis_id=attempt.hypothesis.id,
                              undo_descriptor=undo_descriptor, performed_at=performed_at,
                              narrating=line)
    except Exception:
        _the_claim_could_not_be_moved_on(attempt, ActionProgress.PERFORMED)

        return Announced(line=line, told=False)

    return Announced(line=line, told=True)


def the_claim_is_told_nobody_can_say(attempt: AttemptFor,
                                     ledger: AttemptLedger,
                                     *,
                                     undo_descriptor: UndoDescriptor | None) -> None:
    """Moves the claim on to nobody can say whether its change was made, with
    what may have been left behind - `None` where nothing can have been, or
    where nobody said - so the next walk to find it reads the answer rather than
    asking again.

    A write that fails is survived as `the_claim_is_told_made`'s is.
    """
    try:
        ledger.mark_unaccounted(attempt.incident_id, hypothesis_id=attempt.hypothesis.id,
                                undo_descriptor=undo_descriptor)
    except Exception:
        _the_claim_could_not_be_moved_on(attempt, ActionProgress.UNKNOWN)


def _the_claim_could_not_be_moved_on(attempt: AttemptFor, to: ActionProgress) -> None:
    """Logs the failure being handled as a claim that stayed where it was."""
    logger.warning("a resumed claim could not be moved on", exc_info=True,
                   extra={"hypothesis_id": attempt.hypothesis.id,
                          "progress_not_recorded": to})
