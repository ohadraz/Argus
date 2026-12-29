"""An attempt at a mitigation: the action the gate admitted, planned, claimed,
taken and watched, and what came of it recorded on its claim and its candidate
(spec §7.3, §11.1)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from core import sleep_on_the_clock, utc_now
from core.replay import Replay
from core.still_wanted import StillWanted
from incident_events import (
    ActionRefused,
    ActionTaken,
    Actor,
    AgentInvoked,
    Publisher,
    publish,
)
from mitigation_contract import (
    Action,
    AlreadyClaimed,
    Outcome,
    OutcomeUnknown,
    Planned,
    Refusal,
    SubjectOpen,
    whose_open_change,
    why_it_was_refused,
)

from mitigation.attempt_ledger import AttemptLedger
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
)
from mitigation.autonomy import Admitted
from mitigation.ports import ActingFor, PlanAction, Resuming, TakeAction
from mitigation.putting_back import why_the_put_back_is_not_in_force
from mitigation.resuming import ResumeTheAttempt, the_earlier_attempt_resumed
from mitigation.tools import PutBackArrivalFor, Sleeper
from mitigation.trying import stopped_before_it_was_taken

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Attempts:
    """Attempts at a mitigation, each for the incident it is handed - built once
    for the process, over the ledger and the tiers the worker's root holds.

    `ledger` is where the attempt is written down as it goes, over the worker's
    fenced connections: the claim, the change made and owed back, the verdict
    with what the candidate learnt and the line that reports it, and a refusal's
    reason with its line. It is the attempt's only writer, and writes nothing but
    an action's row and its candidate's result.

    `take` and `plan` are the `Mitigator`'s own: the change an action will make,
    worked out before the claim so the claim carries what the write compares the
    estate with, and the action taken on it. `estate` is
    what an attempt resumed after its worker died reads of the estate and
    carries on with; `resume_with` is what picks it up
    (`the_earlier_attempt_resumed`).

    `acting_for` makes the claim's action the one the write tier marks every
    change of the attempt with (`Holding.acting_for`).

    `put_back_arrivals` is which arrival a refuted change's put-back waits for, and
    `put_back_waited_for` how long at most.

    `now` is the clock the action is dated by, and the walk carries that date
    on to the attempt it remembers. The put-back's wait is counted on it, and
    `sleep` is the time between that wait's looks, on the same clock: slept through on
    another, a stack running fast would reach the bound after a look or two.
    """

    ledger: AttemptLedger
    take: TakeAction
    plan: PlanAction
    estate: Resuming
    acting_for: ActingFor
    publisher: Publisher
    put_back_arrivals: PutBackArrivalFor
    put_back_waited_for: timedelta
    now: Callable[[], datetime] = utc_now
    sleep: Sleeper = sleep_on_the_clock
    resume_with: ResumeTheAttempt = the_earlier_attempt_resumed

    def attempt(self,
                attempt: AttemptFor,
                admission: Admitted[Action] | Refusal,
                /,
                *,
                still_wanted: StillWanted,
                replay: Replay) -> AttemptAnswer:
        """Performs the action `admission` admitted, and records what came of it
        - or, where the claim on its candidate is an earlier attempt's, picks
        that attempt up where its row says it stopped.

        The admission is the walk's: the autonomy policy's answer for the
        action, asked by the walk as it came to be taken. An admission is never
        carried in the walk's state - a checkpoint is data, and a proof that
        could be read back from one could be written into one - so it is asked
        again on every attempt, and answers as the gate did. Where it does not -
        a declared set or register narrowed between the gate and a resume -
        nothing new is written. With no earlier claim on the candidate, nothing
        is planned, claimed or taken, and the incident is handed to a person.
        With one, the earlier attempt is picked up as any resumed attempt picks
        it up - a change it made is still watched, and still put back where it
        is owed back, since neither is a new change - and only taking the action
        again is refused.

        The verdict it answers with is the strongest evidence anything in the
        walk has - it was measured against re-queried metrics - and it is
        reported rather than turned into a status: the status is the walk's to
        draw.

        The row records the descriptor the *write tier returned* rather than
        the one proposed, since that is the account of what actually changed.

        `still_wanted` is the walk's question, bound to this incident: whether a
        person has ended it, asked before anything is taken and through the
        wait. `replay` is where the incident's receipts go (spec §4 principle
        6): every call the attempt makes - planning, taking, reading a resumed
        claim's estate, watching and putting back - keeps one under this
        incident, and the agent is built once for the process, so the attempt
        hands each of them the incident's receipts rather than leaving the agent
        to know which incident it acts for.

        A refuted change that was put back is waited for before this answers, and
        the last candidate's as any other's: whether another follows is the walk's
        to know. One whose put-back never reached the service hands the incident to a
        person, since the next verdict would be measured on a service in neither
        state. Its row is settled by then - refuted, and put back - so a walk
        resumed inside the wait puts nothing back again, and waits again.
        """
        answer = self._answered(attempt, admission, still_wanted=still_wanted, replay=replay)

        if not isinstance(answer, Reached) or answer.put_back is None:
            return answer

        why_not = why_the_put_back_is_not_in_force(
            self.put_back_arrivals(answer.put_back, replay=replay),
            now=self.now, sleep=self.sleep, still_wanted=still_wanted,
            no_longer_than=self.put_back_waited_for
        )

        return answer if why_not is None else HandedOver(course=answer.course, detail=why_not)

    def _answered(self,
                  attempt: AttemptFor,
                  admission: Admitted[Action] | Refusal,
                  *,
                  still_wanted: StillWanted,
                  replay: Replay) -> AttemptAnswer:
        """What came of the attempt, recorded, or of the earlier one picked up."""
        collaborators = AttemptCollaborators(
            estate=self.estate, ledger=self.ledger, take=self.take,
            still_wanted=still_wanted, acting_for=self.acting_for,
            publisher=self.publisher, now=self.now, replay=replay
        )

        if isinstance(admission, Refusal):
            # The claim is read before anything is refused, since a refusal is
            # about writing anew and an earlier attempt may have written already:
            # what it made is still watched or put back, refused or not. Read
            # rather than claimed, because a claim is a new attempt and this is
            # not one.
            claimed = self.ledger.claimed_action(attempt.incident_id, attempt.hypothesis.id)

            if claimed is None:
                return self._not_admitted(attempt, admission)

            return self.resume_with(attempt, claimed, collaborators, admission=admission,
                                    planned=None, refused=None)

        # Before the claim, so the claim carries what the write will compare the
        # estate with from the moment it exists: a plan made after it leaves a
        # claim a resumed attempt has nothing to compare with, for exactly the
        # stretch it is likeliest to be resumed in. A plan changes nothing, so an
        # attempt that loses the claim below has changed nothing by planning.
        planning = self.plan(attempt.action, replay=replay)
        planned = planning if isinstance(planning, Planned) else None
        refused = planning if isinstance(planning, Outcome) else None

        # When the claim was written, which is not when the action was: the
        # agent is called in after it, and the action announced after that.
        # Recorded as the claim's time, the action came before the agent that
        # took it - so what the record says it was taken at is its announcement.
        # Kept here because it is what the action is dated from: after the
        # plan's read and before the write, the latest moment known to come
        # before the write was sent, and on the attempt's own clock, as the
        # change's arrival and the deadlines are. Never the write's answer, which
        # can come back a minute after the service acted - and the service
        # restores its rows from its own minute of the change, which, counted as
        # before the action, read as the sight having been there.
        claimed_at = self.now()

        # The claim goes in before anything happens, so that an attempt resumed
        # inside the mitigation step is refused by the database rather than by a
        # check it could race with. Losing it means an earlier attempt already
        # acted on this candidate - or that another change to the same subject
        # may still stand, beside which Argus does not act. Its id is what every
        # write the action makes is marked with.
        answered = self.ledger.claim(
            attempt.incident_id,
            hypothesis_id=attempt.hypothesis.id,
            action_type=attempt.action.action_type,
            # What the action acts on, not what the candidate calls the fault.
            # The row is the only account of what this attempt changed, and every
            # reader of it afterwards - the write-up, and the memory the next
            # incident is ordered by - has nowhere else to ask. A candidate's
            # subject is never an address, and is often prose a model wrote about
            # the symptom, so a row carrying it quotes something nobody did, and
            # the cap on attempts per subject counts a phrase that comes out
            # different every round.
            subject=attempt.action.subject,
            at=claimed_at,
            # Absent for an action with nothing to plan, and for a plan the tier
            # refused, since none was made.
            planned=planned
        )

        if isinstance(answered, SubjectOpen):
            return self._the_subject_is_open(attempt, answered.open_in)

        if isinstance(answered, AlreadyClaimed):
            return self.resume_with(
                attempt,
                self.ledger.claimed_action(attempt.incident_id, attempt.hypothesis.id),
                collaborators,
                admission=admission, planned=planned, refused=refused
            )

        action_id = answered.action_id
        publish(AgentInvoked(incident_id=attempt.incident_id, agent=Actor.MITIGATION),
                self.publisher)
        # The announcement, once the agent says the change was made - and none
        # for an attempt that ended before its write, which its verdict says
        # instead.
        announced: list[ActionTaken] = []

        # A plan the tier refused is the attempt: nothing is taken, and the
        # refusal is recorded on the claim below exactly as the same refusal from
        # the write was - so the cap on attempts per subject, the write-up and
        # the memory of what was tried all read the row they always read. Unless
        # a person ended the incident meanwhile, which `take` asks before it does
        # anything and so is asked here in its place: then the attempt is the
        # stop, as it would have been had the plan been made.
        if refused is not None:
            result = refused if still_wanted() else stopped_before_it_was_taken()
        else:
            try:
                # Inside the claim's action, put-back of a refuted change
                # included, so that every write the tier makes for it carries its
                # mark.
                with self.acting_for(action_id):
                    result = taken(attempt, collaborators, admission, planned,
                                   acted_from=claimed_at, announced=announced)
            except OutcomeUnknown:
                logger.warning("the action was asked for and its answer was lost",
                               exc_info=True)

                return nobody_can_say_whether_it_was_carried_out(attempt, self.ledger,
                                                                 left_behind=None)
        # When the change was made, for the round that remembers the attempt -
        # and nothing where none was: an action never performed is no attempt a
        # later round may be told was refuted.
        acted_at = announced[0].at if announced else None
        logger.info("verdict reached", extra={
            "verdict": result.verdict,
            "action_type": attempt.action.action_type,
            "subject": attempt.action.subject
        })

        return the_attempt_recorded(attempt, result, acted_at, self.ledger,
                                    self.publisher)

    def _the_subject_is_open(self, attempt: AttemptFor, open_in: str | None) -> HandedOver:
        """The incident handed to a person, nothing taken, where the claim was
        refused because another change of Argus's to the same subject may still
        stand - another incident's, or this one's own from an earlier candidate.

        Two changes open on one subject undo each other, so Argus does not act
        beside one, as it does not act beside a person's (`CHANGED_SINCE`). No
        action row was written, so nothing is settled: the candidate is kept as
        untested, with the reason, and the refusal is published as the gate's
        are - Slack and the postmortem's declined step read it there. Said as
        the attempt refused and handed over, so the status follows from it with
        that sentence.
        """
        because = (why_it_was_refused(Refusal.SUBJECT_ALREADY_OPEN)
                   + whose_open_change(open_in, attempt.incident_id))
        logger.info("action refused, another change to its subject may still stand",
                    extra={"subject": attempt.action.subject, "open_in": open_in})
        self.ledger.pass_over(
            attempt.hypothesis.id,
            because=because,
            narrating=ActionRefused(
                incident_id=attempt.incident_id,
                hypothesis_id=attempt.hypothesis.id,
                candidate_number=attempt.hypothesis.number,
                refusal=Refusal.SUBJECT_ALREADY_OPEN,
                open_in=open_in
            )
        )

        return HandedOver(course=Course.REFUSED, detail=because)

    def _not_admitted(self, attempt: AttemptFor, refusal: Refusal) -> HandedOver:
        """The incident handed to a person, nothing planned, claimed or taken,
        where the autonomy policy refused the action at the moment it came to be
        taken.

        The gate asked the same policy of the same action and was told yes, so
        this is reached only by a walk that came here some other way - an edge
        into the mitigation step that bypassed the gate - or by one resumed after
        the declared set or the register was narrowed under it, before it claimed
        anything. Neither is a judgement on this candidate alone, and the walk
        does not go on to the next: it stops, as `_the_subject_is_open` stops,
        with the refusal published as the gate's are and the candidate kept as
        untested, with the reason. Reached only where no earlier attempt holds a
        claim on the candidate: one that does is picked up as any resumed
        attempt picks it up, and only taking the action again is refused
        (`mitigation.resuming`).
        """
        because = why_it_was_refused(refusal)
        logger.warning("action not admitted when it came to be taken",
                       extra={"refusal": refusal,
                              "action_type": attempt.action.action_type,
                              "subject": attempt.action.subject})
        self.ledger.pass_over(
            attempt.hypothesis.id,
            because=because,
            narrating=ActionRefused(
                incident_id=attempt.incident_id,
                hypothesis_id=attempt.hypothesis.id,
                candidate_number=attempt.hypothesis.number,
                refusal=refusal
            )
        )

        return HandedOver(course=Course.REFUSED, detail=because)
