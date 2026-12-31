"""Each kind of action Argus takes, and each kind of change it puts back (spec
§7.3, §13).

One class per kind, holding everything that differs between kinds: the words for
the write that performs it, the words for it where nothing was done, what the
wait has to see before the change is in force, and - for a kind that leaves
something behind - its row (`mitigation_contract.ChangeKind`), what its plan is
asked for with, and the words for putting it back. The calls themselves do not
differ, so they are written once: every kind with a row plans, makes and asks
after its change through that row, and those that change the deployment
platform are put back by one method. The waiting and the judging are not here
either: `watching` asks every kind the same question of the same numbers by the
same rule.

Putting a change back is here rather than beside the walk for the reason it
was once a module of its own. One change, one answer, and nothing about who
asked. A refuted action puts back the change it made; a withdrawn incident puts
back every change it made. Both want the same conditional write and neither
wants the other's sequencing, so the capability lives here on its own and the
coordination lives with whoever holds the records.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from datetime import datetime, timedelta
from functools import partial
from typing import Any, NamedTuple, Protocol, assert_never, override

from core import Now, said_in_its_words, utc_now
from core.stored import known
from evidence_contract import PlatformSync, RolloutProgress, flag_state_name
from mitigation_contract import (
    ACCELERATOR_PINS,
    AUTOSCALER_PINS,
    FLAG_CHANGES,
    ROLLBACKS,
    SCALE_OUTS,
    AcceleratorPinRestored,
    AcceleratorPinUndo,
    AutoscalerUndo,
    AutoscalingRestored,
    CapacityRestored,
    ChangeFound,
    ChangeKind,
    ChangeRefusalKind,
    ChangeRefused,
    DeploymentRestored,
    DeploymentRollbackUndo,
    DiscardCacheEntries,
    FlagUndo,
    Made,
    NotMade,
    OnAFlag,
    OnAService,
    OnAServicesCard,
    PinAutoscaler,
    PinToAccelerator,
    Planned,
    PlatformChangeKind,
    PlatformUndo,
    PutBack,
    ReplicaUndo,
    RestartService,
    RevertFeatureFlag,
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
    WriteTierUnreachable,
    as_the_platform_calls_it,
    said_of_its_sync,
)
from pydantic import BaseModel

from mitigation.actions import Action, UndoAttempt, Undone
from mitigation.arriving import Arrival, HasArrived, an_action_in_force_at_once
from mitigation.tier_ports import PerformingWrites, PuttingBack, RolloutReader

__all__ = [
    "ActionKind",
    "DiscardCacheEntriesKind",
    "KindOf",
    "Performed",
    "PinAutoscalerKind",
    "PinToAcceleratorKind",
    "RestartServiceKind",
    "RevertFeatureFlagKind",
    "RollBackDeploymentKind",
    "ScaleOutKind",
    "UndoableKind",
    "UndoingKindOf",
    "arrival_of",
    "kind_of",
    "kind_of_where_a_flag_takes",
    "kind_planning",
    "kind_undoing",
    "performed_as_recorded",
    "put_back_arrival_of",
    "still_argus_s",
    "undo_change",
    "undoing_kind_where_a_flag_takes"
]

logger = logging.getLogger(__name__)


class Performed(NamedTuple):
    """What performing one action produced, in the two forms everything after
    it needs.

    `said` is the action in words, and it is built where the action's own
    fields are still in hand - every verdict below quotes it, and a detail
    assembled from an action three branches later is one that has to re-derive
    which kind it was.

    `undo_descriptor` is `None` for an action that changed no persistent state.
    Absent rather than empty: a restart leaves nothing behind, and there is no
    honest descriptor for nothing. What tells that apart from a change nobody
    accounted for is the kind, recorded on the row before the action ran.
    """

    said: str
    undo_descriptor: UndoDescriptor | None


class ActionKind[A, P](Protocol):
    """Everything about one kind of action that differs from every other kind.

    `A` is the action, and `P` what it is performed from: `Planned` of the
    change it makes, for a kind that leaves one, and `None` for a restart and a
    discard, which leave the write nothing to compare and have no plan.

    Separate from `UndoableKind` rather than a base of it, because two kinds
    leave nothing behind - a restart and a discard - and a kind made to answer
    how its change is put back would have to invent an answer for nothing.
    """

    def perform(self, action: A, planned: P, writes: PerformingWrites, /) -> Performed:
        """Does the one thing this action is, from its plan, and says what it
        did.

        A kind phrases its own account of its own write, because the two are one
        decision: the words a verdict quotes have to describe the call that was
        actually made.
        """
        ...

    def intent(self, action: A, /) -> str:
        """The action in words, for a failure that happened before it did
        anything.

        Separate from `Performed.said`, which reports what *was* done. The two
        differ in tense and in what they may claim: this one is quoted by an
        escalation, where nothing happened and a sentence saying it did would be
        a record of a change nobody made.
        """
        ...

    def arrival(self, action: A, left_behind: UndoDescriptor | None,
                rollouts: RolloutReader, /) -> HasArrived:
        """What the wait has to see before this action's change is in force.

        `left_behind` is what the write produced, or `None` where it left nothing to
        put back: the one place that says what was asked for, where the action does not.
        """
        ...


class UndoableKind[U](Protocol):
    """How one kind of change is planned, made from its plan, and put back, for
    a kind that leaves one.

    The action is `Any` here because this protocol is named for the change -
    `U`, what puts it back - and a kind is found by its change as often as by
    its action (`kind_undoing`). Each kind's own methods take its own action.
    """

    def plan(self, action: Any, writes: PerformingWrites, /) -> Planned[U]:
        """Asks the write tier to work out this action's change, before it is
        claimed, and answers with what it worked out.

        Through the write tier because that is where the write it is handed back
        to compares the estate with it: one port for the read and the compare.
        Nothing is worked out here, and nothing is written - a change made
        before the claim is one no row records. The tier's refusals - an action
        already spent, a platform not answering - are raised as the tier raised
        them, for whoever planned it to read by their type.
        """
        ...

    def perform(self, action: Any, planned: Planned[U], writes: PerformingWrites, /) -> Performed:
        """Makes the change its plan worked out, and says what it did.

        Handed the plan the claim carries, and no other: the write compares the
        estate with it before it changes anything, so a plan worked out again
        here would be compared against a state nobody wrote down. A change
        somebody else made since the plan is refused by the tier, and the
        refusal raised as it was raised.
        """
        ...

    def said(self, action: Any, descriptor: U, /) -> str:
        """The change made, in words, from the action and what puts it back.

        What `perform` says of its own write, and what a walk holding only the
        action and the row's way back says of the same change - so a change put
        back by a resumed walk is said in the words the walk that made it used.
        From the descriptor rather than the plan, since the write reports what
        it found, which is what the change was made from.
        """
        ...

    def whether_it_was_made(self, planned: Planned[U], writes: PerformingWrites, /
                            ) -> Made[U] | NotMade[U]:
        """Asks the write tier whether the claim's change on `planned` was made -
        the write's own rule on the plan, with the write left out - for a walk
        resumed after the worker that claimed it died.

        What the tier answers is the answer: made, with when, or not made, with
        what of the claim's is out there all the same. Its refusals - somebody's
        change since, an estate nobody can read - are raised as it raised them,
        for whoever asked to read by their type. Writes nothing.
        """
        ...

    def still_argus_s(self,
                      planned: Planned[U] | None,
                      descriptor: U,
                      writes: PerformingWrites, /) -> ChangeFound:
        """Asks the write tier whether the change `descriptor` records, made from
        `planned`, is still as Argus left it - the write's own "made" rule, read
        and not acted on, for a walk resumed after the worker that made it died.

        Both the plan and the change, because a flag's history is read from the
        plan's own read; every other kind asks of the change alone, and so asks
        whether or not the claim kept a plan. What the tier answers is the
        answer, and nothing is written.
        """
        ...

    def undo(self, descriptor: U, putting_back: PuttingBack, /) -> UndoAttempt:
        """Puts one change of this kind back, where it is still Argus's to put
        back, and says what became of it."""
        ...

    def put_back_as(self, descriptor: U, /) -> str:
        """How the sentence ends when a refuted change really was put back.

        Per kind, because the kinds end the sentence differently: a flag was put
        back *on* or *off*, and a deployment was put back *to* a revision. One
        phrasing covering both would have to be vague enough to say neither.
        """
        ...

    def put_back_arrival(self, descriptor: U, rollouts: RolloutReader, /) -> HasArrived:
        """What a wait has to see before this kind's put-back is in force.

        Not always what `arrival` waits for: a scale-out has arrived once there are
        enough replicas, and its put-back once there are no more than enough.
        """
        ...


class KindOf(Protocol):
    """Which kind an action is, for a caller that takes one."""

    def __call__(self, action: Action, /) -> ActionKind[Any, Any]: ...


class UndoingKindOf(Protocol):
    """Which kind puts a recorded change back, for a caller that puts one back."""

    def __call__(self, descriptor: UndoDescriptor, /) -> UndoableKind[Any]: ...


class Restored(NamedTuple):
    """A change put back, in the kind's words.

    `detail` is what the outcome says became of it. `said_as` is the ending a
    kind gives it where `put_back_as` would say what did not happen, and `None`
    where that ending is true.
    """

    detail: str
    said_as: str | None = None


class _LeavesAChange[Act, Asked: BaseModel, Record: UndoDescriptor](ABC):
    """A kind that leaves a change behind: planned, made and asked after through
    its row.

    Generic in the action, in what its plan is asked for with and in the record
    that puts the change back, and the row ties the last two together: a kind
    that handed its row another kind's request, or a plan of another kind's
    record, is a type error. So no kind writes these calls for itself, and none
    can ask for its own change through another's tool.

    `UndoableKind` is what the rest of the package asks of a kind, and says what
    each method owes; this is how those with a row answer alike.
    """

    @property
    @abstractmethod
    def its(self) -> ChangeKind[Asked, Record]:
        """The kind's row: what its plan is asked for with, what its change
        records, and the tools each question is asked through."""

    @abstractmethod
    def asks(self, action: Act, /) -> Asked:
        """What the change is asked for with, read off the action proposing it."""

    @abstractmethod
    def said(self, action: Act, descriptor: Record, /) -> str:
        """The change made, in words. See `UndoableKind.said`."""

    def plan(self, action: Act, writes: PerformingWrites, /) -> Planned[Record]:
        return writes.plan(self.its, self.asks(action))

    def perform(self, action: Act, planned: Planned[Record], writes: PerformingWrites, /
                ) -> Performed:
        made = writes.make(self.its, planned)

        # Said off the write's answer and not the plan: the two can differ, and
        # what was changed is what the write found.
        return Performed(said=self.said(action, made), undo_descriptor=made)

    def whether_it_was_made(self, planned: Planned[Record], writes: PerformingWrites, /
                            ) -> Made[Record] | NotMade[Record]:
        return writes.was_made(self.its, planned)


class _PutBackByOneTool[Act, Asked: BaseModel, Record: PlatformUndo, Answer: PutBack](
    _LeavesAChange[Act, Asked, Record]
):
    """A kind whose change is to the deployment platform, which one tool puts
    back.

    Every such change is two: the kind's own, and the platform's reconciliation
    of the application, suspended so that the first could stand. The put-back is
    of both and is the same for every such kind, so it is written here once. What
    a kind says is the three things that differ - how the sentence begins where
    the put-back failed, how it ends where it worked, and what the kind's own
    half is called where only the other came back.
    """

    @property
    @abstractmethod
    @override
    def its(self) -> PlatformChangeKind[Asked, Record, Answer]:
        """The kind's row, which also names the tool that puts it back and what
        that tool answers with."""

    @property
    @abstractmethod
    def its_own_half(self) -> str:
        """The half that is the kind's own, said as what remains as Argus left
        it."""

    @abstractmethod
    def could_not(self, descriptor: Record, /) -> str:
        """A put-back that failed, in words, up to the failure's own."""

    @abstractmethod
    def restored(self, descriptor: Record, answer: Answer, /) -> Restored:
        """The change put back, both halves of it, in words."""

    def still_argus_s(self, planned: Planned[Record] | None, descriptor: Record,
                      writes: PerformingWrites, /) -> ChangeFound:
        return writes.still_argus_s(self.its, descriptor)

    def undo(self, descriptor: Record, putting_back: PuttingBack, /) -> UndoAttempt:
        """Puts the kind's own change back, and restores the reconciliation that
        had to be suspended for it.

        Both, or it is not undone. The kind's half alone leaves a deployment that
        looks correct and receives nothing, which is worse than the state Argus
        found - so a half-restore is reported as not established, and escalates.

        Only where it is still Argus's, as with a flag - asked of the platform
        rather than of a change log, and by the write tier, which reads it inside
        the same held change that would write. What Argus left is put back;
        already as Argus found it is counted as put back, with nothing written;
        anything else is somebody's change, and nothing is written. See
        `_left_as_somebody_set_it` for what that is reported as.

        Where the tier did not answer, neither half is known to be back, so both
        are said: a deployment that receives nothing anybody ships to it looks
        right to whoever puts only the kind's half back by hand.
        """
        service = descriptor.service

        try:
            answer = putting_back.put_back(self.its, descriptor)
        except WriteTierUnreachable:
            raise
        except Exception as error:
            logger.warning("restore failed", exc_info=True, extra={"subject": service})

            return UndoAttempt(
                subject=service,
                outcome=Undone.NOT_ESTABLISHED,
                detail=f"{self.could_not(descriptor)}{said_of_its_sync(descriptor)}: "
                       f"{said_in_its_words(error)}"
            )

        if answer.left_because is not None:
            return _left_as_somebody_set_it(
                service, answer.left_because,
                its_sync_is_of=as_the_platform_calls_it(descriptor),
                reconciliation_still_suspended=answer.reconciliation_still_suspended
            )

        if answer.its_own_half_put_back and answer.reconciliation_put_back:
            restored = self.restored(descriptor, answer)

            return UndoAttempt(
                subject=service,
                outcome=Undone.RESTORED,
                reconciliation_put_back=answer.reconciliation_put_back,
                detail=restored.detail,
                said_as=restored.said_as
            )

        return _only_partly_put_back(service, self.its_own_half,
                                     its_sync_is_of=as_the_platform_calls_it(descriptor),
                                     its_own_half_put_back=answer.its_own_half_put_back,
                                     reconciliation_put_back=answer.reconciliation_put_back)


class RevertFeatureFlagKind(_LeavesAChange[RevertFeatureFlag, OnAFlag, FlagUndo]):
    """Setting a flag to a state, and setting it back.

    `takes` is how long after its write a flag is in force on the service, and `now`
    the clock that is counted on: nothing, for a service that reads its flags on every
    request, and otherwise as long as the service holds what it read.
    """

    its = FLAG_CHANGES

    def __init__(self, takes: timedelta = timedelta(0), now: Now = utc_now) -> None:
        self._takes = takes
        self._now = now

    @override
    def asks(self, action: RevertFeatureFlag, /) -> OnAFlag:
        return OnAFlag(flag=action.flag, service=action.service, enabled=action.enabled)

    @override
    def said(self, action: RevertFeatureFlag, descriptor: FlagUndo, /) -> str:
        return f"set flag [{action.flag}] {flag_state_name(enabled=action.enabled)}"

    def still_argus_s(self,
                      planned: Planned[FlagUndo] | None,
                      descriptor: FlagUndo,
                      writes: PerformingWrites, /) -> ChangeFound:
        # A flag's history is read from the plan's own read, so a claim that
        # kept no plan leaves nothing to read it from.
        if planned is None:
            return ChangeFound(
                still_argus_s=None,
                found=f"the claim on flag [{descriptor.flag}] keeps no plan to read its "
                      f"history from"
            )

        return writes.flag_still_argus_s(planned, descriptor)

    def intent(self, action: RevertFeatureFlag, /) -> str:
        return f"set flag [{action.flag}] {flag_state_name(enabled=action.enabled)}"

    def arrival(self, action: RevertFeatureFlag, left_behind: UndoDescriptor | None,
                rollouts: RolloutReader, /) -> HasArrived:
        """Nothing to wait for where the service reads its flags fresh on every
        request, and otherwise for as long as it holds them.

        Counted from when the arrival is asked for, which follows the write. So a walk
        resumed on a flag already written waits the whole of it again: later than it
        had to, and never too early.
        """
        return self._in_force_once_the_service_reads_it()

    def put_back_arrival(self, descriptor: FlagUndo, rollouts: RolloutReader, /) -> HasArrived:
        """As long as the change itself took: a flag put back is a flag written."""
        return self._in_force_once_the_service_reads_it()

    def _in_force_once_the_service_reads_it(self) -> HasArrived:
        if not self._takes:
            return an_action_in_force_at_once

        return partial(self._how_the_flag_is_arriving, in_force_at=self._now() + self._takes)

    def _how_the_flag_is_arriving(self, *, in_force_at: datetime) -> Arrival:
        return Arrival.ARRIVED if self._now() >= in_force_at else Arrival.STILL_ARRIVING

    def undo(self, descriptor: FlagUndo, putting_back: PuttingBack, /) -> UndoAttempt:
        """Puts one flag back, where it is still Argus's to put back.

        Whether anybody but Argus changed it since is asked of the provider's
        event log, and nothing else can answer it - current state cannot, since
        a flag somebody switched and switched back reads exactly like one nobody
        touched, and the provider serves current state from a cache that lags
        the change that matters most. A read that failed is nobody can say, as
        the tier's own answer of nobody can say is: neither is "nobody has been
        in here", and the difference is putting a change back or overwriting a
        person.

        Put back as an action sets a flag: planned, and the plan written. The
        tier writes a flag only from a plan, and a put-back has no claim to have
        carried one, so the plan is read here - before the event log is asked,
        and its answer held until the log has answered. In that order no change
        falls between the two reads: one made before the question is one the
        question sees, and one made since the plan's read is one the write
        refuses. The other way about, a flag somebody changed after the question
        and before the plan is planned from as though Argus had left it so.

        What the plan answered is looked at only once nobody but Argus is known
        to have changed the flag, whichever answer it was: a plan that failed
        says nothing of a flag that is somebody else's by then. A flag the plan
        found already in the state asked for is put back, with nothing written:
        nobody but Argus has changed it since Argus set it, so a flag already
        back can only be Argus's own put-back having landed - one whose answer
        was lost, asked again - and refusing it as spent would report a change
        that is back where Argus found it as one nobody can account for.
        """
        flag = descriptor.flag
        was_enabled = descriptor.was_enabled
        written_at = descriptor.written_at

        if written_at is None:
            logger.warning("flag change carries no write time", extra={"subject": flag})

            return UndoAttempt(
                subject=flag,
                outcome=Undone.NOT_ESTABLISHED,
                detail=(
                    "was not written: the change does not record when Argus made it, "
                    "so whether anybody has changed it since cannot be asked"
                )
            )

        planned: Planned[FlagUndo] | Exception | None

        try:
            planned = putting_back.plan(
                self.its, OnAFlag(flag=flag, service=descriptor.service, enabled=was_enabled)
            )
        except ChangeRefused as refused:
            # Spent is already back, which is as asked if nobody else did it.
            planned = None if refused.kind is ChangeRefusalKind.EXHAUSTED else refused
        except WriteTierUnreachable:
            raise
        except Exception as failed:
            planned = failed

        try:
            changed = putting_back.was_flag_changed_by_others_since(
                descriptor.service, flag, written_at
            )
        except WriteTierUnreachable:
            raise
        except Exception:
            logger.warning("flag history could not be read", exc_info=True,
                           extra={"flag": flag})
            changed = None

        if changed is None:
            logger.warning("outside change could not be established", extra={"subject": flag})

            return UndoAttempt(
                subject=flag,
                outcome=Undone.NOT_ESTABLISHED,
                detail=(
                    "was not written: whether anybody changed it since Argus set it "
                    "could not be established"
                )
            )

        if changed:
            logger.info("flag left as found", extra={"subject": flag})

            return UndoAttempt(
                subject=flag,
                outcome=Undone.LEFT_AS_FOUND,
                detail=(
                    "was left as found: it has been changed from outside since Argus "
                    "set it"
                )
            )

        try:
            if isinstance(planned, Exception):
                raise planned

            if planned is not None:
                putting_back.make(self.its, planned)
        except WriteTierUnreachable:
            raise
        except Exception as error:
            logger.warning("restore failed", exc_info=True, extra={"subject": flag})

            return UndoAttempt(
                subject=flag,
                outcome=Undone.NOT_ESTABLISHED,
                detail=(
                    f"could not be put back {flag_state_name(enabled=was_enabled)}: "
                    f"{said_in_its_words(error)}"
                )
            )

        return UndoAttempt(
            subject=flag,
            outcome=Undone.RESTORED,
            detail=f"was put back {flag_state_name(enabled=was_enabled)}"
        )

    def put_back_as(self, descriptor: FlagUndo, /) -> str:
        return flag_state_name(enabled=descriptor.was_enabled)


class RestartServiceKind:
    """Bringing a service back under a new process, which leaves nothing to put
    back."""

    def perform(self,
                action: RestartService,
                planned: None,
                writes: PerformingWrites, /) -> Performed:
        restarted = writes.restart_service(action.service)

        return Performed(
            said=f"restarted [{restarted.service}]",
            # Nothing to put back. A restart changes no persistent state,
            # so there is no prior value to record and no descriptor that
            # would be true.
            undo_descriptor=None
        )

    def intent(self, action: RestartService, /) -> str:
        return f"restart [{action.service}]"

    def arrival(self, action: RestartService, left_behind: UndoDescriptor | None,
                rollouts: RolloutReader, /) -> HasArrived:
        """Whether every pod has been replaced and is available.

        The tier that restarted it waited for the first new pod to be made: that says
        the restart landed, and a pod just made serves nobody yet.
        """
        return partial(_how_the_pods_are_being_replaced, rollouts, action.service)


class RollBackDeploymentKind(
    _PutBackByOneTool[
        RollBackDeployment, OnAService, DeploymentRollbackUndo, DeploymentRestored
    ]
):
    """Returning a deployment to the revision it ran before, and putting it back
    on the one it was running."""

    its = ROLLBACKS
    its_own_half = "the revision it was running"

    @override
    def asks(self, action: RollBackDeployment, /) -> OnAService:
        return OnAService(service=action.service)

    @override
    def could_not(self, descriptor: DeploymentRollbackUndo, /) -> str:
        return f"could not be put back on revision [{descriptor.was_on.revision}]"

    @override
    def restored(self, descriptor: DeploymentRollbackUndo, answer: DeploymentRestored, /
                 ) -> Restored:
        # Still Argus's, for a rollback, is the newest history entry Argus's
        # own, on the revision it rolled back to, with the running images that
        # revision's.
        return Restored(_with_its_sync(
            f"was put back on revision [{descriptor.was_on.revision}]", descriptor,
            ", and its automated sync was restored"
        ))

    @override
    def said(self, action: RollBackDeployment, descriptor: DeploymentRollbackUndo, /) -> str:
        # The revision it came *from*, which is what the descriptor records and
        # what a reader needs to know was undone - by its commit, which a reader
        # can look up, and not by the platform's entry for it, which is an
        # address nobody can read once the history moves on. Where it went is
        # "the one before", by construction.
        return (f"rolled [{action.service}] back off revision "
                f"[{descriptor.was_on.revision}]")

    def intent(self, action: RollBackDeployment, /) -> str:
        return f"roll [{action.service}] back to its previous revision"

    def arrival(self, action: RollBackDeployment, left_behind: UndoDescriptor | None,
                rollouts: RolloutReader, /) -> HasArrived:
        """Whether the revision a rollback returned to has reached every replica,
        and every one is available.

        The revision reaching every replica, which is not the count a scale-out waits
        on.
        """
        return partial(self._how_the_revision_is_arriving, rollouts, action.service)

    def put_back_arrival(self, descriptor: DeploymentRollbackUndo, rollouts: RolloutReader, /
                         ) -> HasArrived:
        """The rollback's own count: putting it back is a sync to a revision too."""
        return partial(self._how_the_revision_is_arriving, rollouts, descriptor.service)

    def _how_the_revision_is_arriving(self, rollouts: RolloutReader, service: str) -> Arrival:
        """A sync to a revision, and then the revision's counts, read as a state of
        arrival.

        How the sync stands is asked before the counts, because until it is applied every
        replica is converged on the revision it is to leave: under way it is still
        arriving, and one that was not applied never will.
        """
        progress = rollouts(service)

        if progress.last_sync is PlatformSync.UNDER_WAY:
            return Arrival.STILL_ARRIVING

        if progress.last_sync is PlatformSync.NOT_APPLIED:
            return Arrival.WILL_NOT_ARRIVE

        return _how_the_pods_are_arriving(progress)

    def put_back_as(self, descriptor: DeploymentRollbackUndo, /) -> str:
        return f"to revision [{descriptor.was_on.revision}]"


class ScaleOutKind(_PutBackByOneTool[ScaleOut, OnAService, ReplicaUndo, CapacityRestored]):
    """Giving a deployment more replicas than it has, and putting it back to the
    count it was running."""

    its = SCALE_OUTS
    its_own_half = "the number of replicas it was running"

    @override
    def asks(self, action: ScaleOut, /) -> OnAService:
        return OnAService(service=action.service)

    @override
    def could_not(self, descriptor: ReplicaUndo, /) -> str:
        return (f"could not be put back to [{descriptor.was_replicas}] "
                f"{_replicas(descriptor.was_replicas)}")

    @override
    def restored(self, descriptor: ReplicaUndo, answer: CapacityRestored, /) -> Restored:
        """The count put back, or left to the autoscaler that sizes it.

        A deployment an autoscaler sizes has no count of Argus's to put back: the
        count is the controller's, so the tier writes none and resumes
        reconciliation, and the change is restored with its count left to its
        autoscaler rather than to a figure nobody wrote.
        """
        if answer.count_left_to_its_autoscaler:
            return Restored(
                _with_its_sync("had its count left to its autoscaler", descriptor,
                               ", and its automated sync was restored"),
                said_as=_with_its_sync("its count was left to its autoscaler", descriptor,
                                       " and its automated sync restored")
            )

        return Restored(_with_its_sync(
            f"was put back to [{descriptor.was_replicas}] "
            f"{_replicas(descriptor.was_replicas)}", descriptor,
            ", and its automated sync was restored"
        ))

    @override
    def said(self, action: ScaleOut, descriptor: ReplicaUndo, /) -> str:
        # The count it came *from*, which is what the descriptor records and
        # what a reader needs to know was undone. Where it went is the tier's to
        # have decided, and it reports that figure nowhere a verdict can quote
        # it.
        #
        # The write's count and not the plan's: an autoscaler moves a count
        # between the two as a matter of course, the write scales out from the
        # count it finds, and the plan's figure is one the deployment was no
        # longer running when Argus changed it.
        return (f"scaled [{action.service}] out from "
                f"[{descriptor.was_replicas}] {_replicas(descriptor.was_replicas)}")

    def intent(self, action: ScaleOut, /) -> str:
        return f"scale [{action.service}] out"

    def arrival(self, action: ScaleOut, left_behind: UndoDescriptor | None,
                rollouts: RolloutReader, /) -> HasArrived:
        """Whether the replicas a scale-out asked for are available.

        A different question from the rollback's and not a spelling of it. Every
        replica that exists can be on the right revision while half the replicas asked
        for have yet to be created, so one answer would be wrong for one of the two actions
        - see `RolloutProgress`.
        """
        asked_for = (known(left_behind.replicas_asked_for)
                     if isinstance(left_behind, ReplicaUndo) else None)

        return partial(self._how_the_capacity_is_arriving, rollouts, action.service, asked_for)

    def put_back_arrival(self, descriptor: ReplicaUndo, rollouts: RolloutReader, /) -> HasArrived:
        """Whether the replicas a scale-out added have gone.

        The scale-out's own count is met before one of them has: there are enough
        replicas from the moment fewer are asked for.
        """
        return partial(self._how_the_capacity_is_leaving, rollouts, descriptor.service)

    def _how_the_capacity_is_leaving(self, rollouts: RolloutReader, service: str) -> Arrival:
        """The surplus read as a state of arrival: gone, or still going.

        Neither a pause nor a failure ends it. The controller goes on scaling a paused
        Deployment, and one that failed could not create its pods or finish replacing
        them, where asking for fewer creates none: the failure is the incident's own.
        """
        return (Arrival.ARRIVED if rollouts(service).has_no_more_than_it_asked_for
                else Arrival.STILL_ARRIVING)

    def _how_the_capacity_is_arriving(self,
                                      rollouts: RolloutReader,
                                      service: str,
                                      asked_for: int | None) -> Arrival:
        """The replica count read as a state of arrival, with no regard to a pause.

        A pause stops a new template rolling out, and nothing else: the deployment
        controller still scales a paused Deployment, across both sides of the split.
        So a held rollout says nothing about whether the replicas asked for are
        coming, and reading it here would escalate a scale-out the platform is in the
        middle of applying.

        A failure is what ends this wait instead: the platform saying it cannot
        create the pods, or has made no progress within the Deployment's deadline.
        Counts first here too, so replicas that all arrived before something else
        went wrong are an arrival - and before either, whether the platform has
        looked at the change at all: until it has, the failure is of the rollout
        before.

        `asked_for` is the count the write asked for, or `None` on a record kept before it
        was. Fewer than that asked for now is the change written over, and is said before
        the counts, which are met by the fewer. More is somebody having added to it, and
        those are waited for too.
        """
        progress = rollouts(service)

        if progress.is_awaiting_the_platform:
            return Arrival.STILL_ARRIVING

        if asked_for is not None and progress.replicas_wanted < asked_for:
            return Arrival.TAKEN_BACK

        if progress.has_every_replica_it_asked_for:
            return Arrival.ARRIVED

        return Arrival.WILL_NOT_ARRIVE if progress.has_failed else Arrival.STILL_ARRIVING

    def put_back_as(self, descriptor: ReplicaUndo, /) -> str:
        return (f"to [{descriptor.was_replicas}] "
                f"{_replicas(descriptor.was_replicas)}")


class PinAutoscalerKind(
    _PutBackByOneTool[PinAutoscaler, OnAService, AutoscalerUndo, AutoscalingRestored]
):
    """Stopping a deployment's autoscaler scaling it down, and letting it move
    again."""

    its = AUTOSCALER_PINS
    its_own_half = "the floor its autoscaler was holding"

    @override
    def asks(self, action: PinAutoscaler, /) -> OnAService:
        return OnAService(service=action.service)

    @override
    def could_not(self, descriptor: AutoscalerUndo, /) -> str:
        return (f"could not have its autoscaler floor put back to "
                f"[{descriptor.was_min_replicas}]")

    @override
    def restored(self, descriptor: AutoscalerUndo, answer: AutoscalingRestored, /) -> Restored:
        """The floor put back, which is the one put-back that starts something
        moving again rather than putting a value back.

        The count will begin oscillating within a cycle of it. That is the honest
        ending and not a failure - the repository still declares the autoscaler
        that flaps, so a withdrawal returns the shop to the incident, exactly as a
        withdrawn scale-out returns it to saturation.
        """
        return Restored(_with_its_sync(
            f"had its autoscaler floor put back to [{descriptor.was_min_replicas}]",
            descriptor, ", and its automated sync restored"
        ))

    @override
    def said(self, action: PinAutoscaler, descriptor: AutoscalerUndo, /) -> str:
        # The floor it came *from*, named as the floor it came from rather than
        # as the floor it is now - which is the whole care of this line. The
        # descriptor records the prior floor, and a sentence that used it to
        # assert a present state would be false the moment the pin succeeded:
        # "scaling below three" was already true before Argus acted.
        #
        # Where it went, by its number and not by the name of a bound. The tier
        # asks for whichever is smaller of the autoscaler's declared ceiling and
        # the most replicas Argus may hold a deployment at - so "to its ceiling"
        # is false exactly where Argus's own cap was the binding one, and names a
        # figure belonging to somebody else's declaration rather than to
        # anything Argus wrote. The tier records what it asked for, which is why
        # this can say it.
        return (f"raised [{action.service}]'s autoscaler floor from "
                f"[{descriptor.was_min_replicas}] {_replicas(descriptor.was_min_replicas)} "
                f"to [{descriptor.min_replicas_asked_for}]")

    def intent(self, action: PinAutoscaler, /) -> str:
        return f"stop [{action.service}]'s autoscaler scaling it down"

    def arrival(self, action: PinAutoscaler, left_behind: UndoDescriptor | None,
                rollouts: RolloutReader, /) -> HasArrived:
        """Nothing to wait for: an autoscaler's floor is a field on its own object
        rather than a state anything converges on."""
        return an_action_in_force_at_once

    def put_back_arrival(self, descriptor: AutoscalerUndo, rollouts: RolloutReader, /
                         ) -> HasArrived:
        """Nothing to wait for, for the reason making the change had none."""
        return an_action_in_force_at_once

    def put_back_as(self, descriptor: AutoscalerUndo, /) -> str:
        return (
            f"to an autoscaler floor of "
            f"[{descriptor.was_min_replicas}] "
            f"{_replicas(descriptor.was_min_replicas)}"
        )


class DiscardCacheEntriesKind:
    """Throwing away cached figures that disagree with their records, which owes
    no undo."""

    def perform(self,
                action: DiscardCacheEntries,
                planned: None,
                writes: PerformingWrites, /) -> Performed:
        discarded = writes.discard_cache_entries(action.service, action.keys)

        return Performed(
            said=(
                # The store's figure and never the number of keys asked for.
                # This is the one action confirmed from its own answer, so a
                # sentence quoting what was requested would report a discard
                # that removed nothing as one that removed everything - and
                # nothing downstream watches a series that could contradict
                # it.
                f"discarded [{discarded.discarded}] of "
                f"[{action.service}]'s stale cached figures"
            ),
            # The one action that changes something persistent and still
            # records no way back. A restart records none because it changed
            # nothing to record; this changed something and there is nothing
            # to restore, because the figures were a copy of records it never
            # touched. A descriptor here would promise to write the stale
            # values back, which is a promise to recreate the incident.
            undo_descriptor=None
        )

    def intent(self, action: DiscardCacheEntries, /) -> str:
        # Figures thrown away, never data deleted or a cache cleared. What
        # goes is a copy and the records behind it are untouched, so a verb
        # suggesting otherwise would describe an action a reader should be
        # alarmed by - in a line that exists to explain why Argus is *not*
        # doing it again.
        return f"discard [{action.service}]'s stale cached figures"

    def arrival(self, action: DiscardCacheEntries, left_behind: UndoDescriptor | None,
                rollouts: RolloutReader, /) -> HasArrived:
        """Nothing to wait for: a discard is answered with how many entries went -
        the store has already done it by the time it says so, and nothing converges
        on an absence."""
        return an_action_in_force_at_once


class PinToAcceleratorKind(
    _PutBackByOneTool[
        PinToAccelerator, OnAServicesCard, AcceleratorPinUndo, AcceleratorPinRestored
    ]
):
    """Holding a deployment's pods to one card, and letting them off it."""

    its = ACCELERATOR_PINS
    its_own_half = "the card its pods are held to"

    @override
    def asks(self, action: PinToAccelerator, /) -> OnAServicesCard:
        return OnAServicesCard(service=action.service,
                               accelerator=action.accelerator)

    @override
    def could_not(self, descriptor: AcceleratorPinUndo, /) -> str:
        return "could not have its pods let off their card"

    @override
    def restored(self, descriptor: AcceleratorPinUndo, answer: AcceleratorPinRestored, /
                 ) -> Restored:
        """The pods let off the card Argus held them to - back onto the card
        somebody else had chosen, or onto any card.

        Letting go replaces every pod, since the card is named in the template they are
        made from. Where the new ones run is the scheduler's to choose, so a withdrawal
        may leave the shop well or return it to the incident - unlike a withdrawn
        autoscaler pin, which always returns it.
        """
        return Restored(_with_its_sync(
            f"had its pods let off [{descriptor.pinned_to}]", descriptor,
            ", and its automated sync restored"
        ))

    @override
    def said(self, action: PinToAccelerator, descriptor: AcceleratorPinUndo, /) -> str:
        # Where the pods were held before, because that is what a withdrawal
        # puts back - and "held to the V100" alone reads as though they had been
        # held to something else.
        return (f"held [{action.service}]'s pods to [{action.accelerator}], "
                f"where they had been held to "
                f"{_the_card_in_words(descriptor.was_pinned_to)}")

    def intent(self, action: PinToAccelerator, /) -> str:
        return f"hold [{action.service}]'s pods to [{action.accelerator}]"

    def arrival(self, action: PinToAccelerator, left_behind: UndoDescriptor | None,
                rollouts: RolloutReader, /) -> HasArrived:
        """Whether every pod has been replaced and is available.

        The card is named in the pod template, so holding the deployment to one
        replaces them all, and until it has the old ones go on serving from the card
        they were on.
        """
        return partial(_how_the_pods_are_being_replaced, rollouts, action.service)

    def put_back_arrival(self, descriptor: AcceleratorPinUndo, rollouts: RolloutReader, /
                         ) -> HasArrived:
        """The pin's own count: putting the card back replaces every pod too."""
        return partial(_how_the_pods_are_being_replaced, rollouts, descriptor.service)

    def put_back_as(self, descriptor: AcceleratorPinUndo, /) -> str:
        # Two endings, and a sentence saying "let go" for both would report
        # a pin somebody else had set as one removed.
        if descriptor.was_pinned_to is None:
            return "to letting its pods run on any card"

        return f"to holding its pods to [{descriptor.was_pinned_to}]"


# One of each: a kind holds nothing of an action, so every action of a kind is taken
# by the same instance. A deployment whose service holds its flags has one more
# (`kind_of_where_a_flag_takes`).
_REVERT_FEATURE_FLAG = RevertFeatureFlagKind()
_RESTART_SERVICE = RestartServiceKind()
_ROLL_BACK_DEPLOYMENT = RollBackDeploymentKind()
_SCALE_OUT = ScaleOutKind()
_PIN_AUTOSCALER = PinAutoscalerKind()
_DISCARD_CACHE_ENTRIES = DiscardCacheEntriesKind()
_PIN_TO_ACCELERATOR = PinToAcceleratorKind()


def kind_of(action: Action) -> ActionKind[Any, Any]:
    """The kind that takes `action`.

    A `match` rather than a table, with `assert_never` on the remaining branch,
    so that a further kind of action is a type error here rather than an action
    performed by falling through to whichever branch happened to be last.
    """
    match action:
        case RevertFeatureFlag():
            return _REVERT_FEATURE_FLAG
        case RestartService():
            return _RESTART_SERVICE
        case RollBackDeployment():
            return _ROLL_BACK_DEPLOYMENT
        case ScaleOut():
            return _SCALE_OUT
        case PinAutoscaler():
            return _PIN_AUTOSCALER
        case PinToAccelerator():
            return _PIN_TO_ACCELERATOR
        case DiscardCacheEntries():
            return _DISCARD_CACHE_ENTRIES
        case _:
            assert_never(action)


def kind_of_where_a_flag_takes(takes: timedelta, *, now: Now = utc_now) -> KindOf:
    """`kind_of`, for a deployment whose service has a flag in force `takes` after it is
    written: the flag's kind waits that long, and every other is `kind_of`'s own."""
    a_flag_held = RevertFeatureFlagKind(takes, now)

    return lambda action, /: (a_flag_held if isinstance(action, RevertFeatureFlag)
                              else kind_of(action))


def undoing_kind_where_a_flag_takes(takes: timedelta, *, now: Now = utc_now) -> UndoingKindOf:
    """`kind_undoing`, for the same deployment: a flag put back is in force `takes` after
    it is written, and every other change's kind is `kind_undoing`'s own."""
    a_flag_held = RevertFeatureFlagKind(takes, now)

    return lambda descriptor, /: (a_flag_held if isinstance(descriptor, FlagUndo)
                                  else kind_undoing(descriptor))


def kind_planning(action: Action) -> UndoableKind[Any] | None:
    """The kind that plans `action`, or `None` for an action with nothing to
    plan.

    The kinds that leave a change behind are planned: the write compares
    the estate with the plan before it changes anything. A restart changes
    nothing that outlives it and a discard's figures are not Argus's to write
    back, so neither leaves the write anything to compare with - and the claim
    carries no plan rather than a plan of nothing. Exhaustive for `kind_of`'s
    reason.
    """
    match action:
        case RevertFeatureFlag():
            return _REVERT_FEATURE_FLAG
        case RollBackDeployment():
            return _ROLL_BACK_DEPLOYMENT
        case ScaleOut():
            return _SCALE_OUT
        case PinAutoscaler():
            return _PIN_AUTOSCALER
        case PinToAccelerator():
            return _PIN_TO_ACCELERATOR
        case RestartService() | DiscardCacheEntries():
            return None
        case _:
            assert_never(action)


def kind_undoing(descriptor: UndoDescriptor) -> UndoableKind[Any]:
    """The kind that puts the change `descriptor` records back.

    The tag decides it, and the tag alone. A rollback sent to something that
    writes flags would be an undo writing to the wrong system entirely - which
    is what a single untagged shape made possible, and what the union exists to
    prevent. `assert_never` on the remaining branch, for the reason `kind_of`
    has one.
    """
    match descriptor:
        case FlagUndo():
            return _REVERT_FEATURE_FLAG
        case DeploymentRollbackUndo():
            return _ROLL_BACK_DEPLOYMENT
        case ReplicaUndo():
            return _SCALE_OUT
        case AutoscalerUndo():
            return _PIN_AUTOSCALER
        case AcceleratorPinUndo():
            return _PIN_TO_ACCELERATOR
        case _:
            assert_never(descriptor)


def undo_change(undo_descriptor: UndoDescriptor, putting_back: PuttingBack) -> UndoAttempt:
    """Puts one recorded change back, where it is still Argus's to put back.

    The capability, on its own: one change, one answer. Which changes to undo,
    in what order, and where the answers are written down belong to whoever
    holds the records - a refuted action asks for its own, and a withdrawn
    incident asks for every change it made. Sequencing them here would put a
    coordinator inside the Mitigator, and a database behind it.

    Conditional, and that is the whole of why this is not a bare write.
    Somebody who has changed the flag since Argus set it changed it
    deliberately, and a restore that overwrote them would replace a decision
    with a state nobody chose - while claiming to be tidying up after itself.

    The state the descriptor records is what gets written, rather than the
    inverse of what the flag reads now: the descriptor is the record of what
    actually changed, and re-deriving it from a live reading would restore
    whatever happens to be true at the moment of the read.

    A failure is an answer and is not raised. An unwind runs over every change an
    incident made, and one flag nobody can read must not stop the others being put
    back. A write tier that was not there raises `WriteTierUnreachable`: it is
    Argus's own, no other change could be put back either, and a later try of the
    run puts back what is still owed. A lost run raises too.

    Which kind of change this is decides everything the kind then does, and the
    tag is what decides it - see `kind_undoing`. Every kind is handed the same
    `PuttingBack` and asks it through its own row, so a further kind of change is
    a kind here and nothing more on whoever puts one back.
    """
    return kind_undoing(undo_descriptor).undo(undo_descriptor, putting_back)


def still_argus_s(planned: Planned[Any] | None,
                  descriptor: UndoDescriptor,
                  *,
                  writes: PerformingWrites,
                  undoing_kinds: UndoingKindOf = kind_undoing) -> ChangeFound:
    """Whether the change `descriptor` records, made from `planned`, is still as
    Argus left it - asked of the write tier by the kind that made it.

    What a walk resumed after the worker that made the change died asks before
    it watches it. The resumed walk holds the claim's plan and the row's way
    back, and nothing saying which kind made the change but the way back
    itself - so the change finds its kind, as it does to be put back. A claim
    that kept no plan is still asked of by every kind that reads the change
    alone; only a flag's read needs the plan. Writes nothing.
    """
    return undoing_kinds(descriptor).still_argus_s(planned, descriptor, writes)


def performed_as_recorded(action: Action,
                          descriptor: UndoDescriptor,
                          *,
                          undoing_kinds: UndoingKindOf = kind_undoing) -> Performed:
    """The change `descriptor` records, as the write that made it said it: the
    kind's words for it and the way back.

    What a walk resumed after the worker that made the change died holds of it
    is the action and the row's way back, and a change watched or put back by a
    walk that did not make it is said as the walk that made it said it - so the
    words are the kind's that made the change, found by the change.
    """
    return Performed(said=undoing_kinds(descriptor).said(action, descriptor),
                     undo_descriptor=descriptor)


def arrival_of(action: Action,
               left_behind: UndoDescriptor | None,
               *,
               rollouts: RolloutReader,
               kinds: KindOf = kind_of) -> HasArrived:
    """Which arrival this action has to wait for, chosen by what it changes, and told
    what its write left behind.

    Most kinds have nothing to wait for, each for a reason of its own that comes to the
    same thing - every one of them says its reason on its `arrival` - unless the service
    holds its flags for a while, which `kinds` is told (`kind_of_where_a_flag_takes`).
    Those that replace a Deployment's pods or change its size wait on different counts -
    every replica being a new one, for a rollback, a restart and a pin to a card, and the
    replicas asked for existing, for a scale-out - which is why this dispatches rather
    than handing one check to every kind. A single check would
    either make the rest wait for a rollout nobody started, or let these be judged on
    minutes their change was not in force for.

    Here rather than at the caller that assembles the walk, because the caller
    builds the Mitigator and holds no action - the kind is only known at the
    moment one is taken. `kind_of` is exhaustive, so a further kind of action is a
    type error rather than an action silently judged as though it had arrived.
    """
    return kinds(action).arrival(action, left_behind, rollouts)


def put_back_arrival_of(descriptor: UndoDescriptor,
                        *,
                        rollouts: RolloutReader,
                        undoing_kinds: UndoingKindOf = kind_undoing) -> HasArrived:
    """Which arrival the put-back of the change `descriptor` records has to wait for.

    `arrival_of`, found by the change rather than by the action, and told of a service
    that holds its flags by `undoing_kinds` (`undoing_kind_where_a_flag_takes`).
    """
    return undoing_kinds(descriptor).put_back_arrival(descriptor, rollouts)


def _how_the_pods_are_being_replaced(rollouts: RolloutReader, service: str) -> Arrival:
    """The pods' own counts, however the last sync stands: a restart and a card are
    written on the Deployment, so somebody else's sync says nothing of either."""
    return _how_the_pods_are_arriving(rollouts(service))


def _how_the_pods_are_arriving(progress: RolloutProgress) -> Arrival:
    """The newest pod template's counts read as a state of arrival.

    A change the platform has yet to look at is on its way, whatever else is
    reported: the counts and the failure are of the rollout before it, and no
    pause has stopped what nobody has started.

    Then landed is asked ahead of the pause, and the order matters. A rolling update can
    be stopped after it has finished - every replica already on the new revision,
    nothing left to converge - and a pause read ahead of the counts would answer
    that such a change will never arrive, so Mitigation would report a mitigation
    that is in force on every replica as one that never applied, and wake somebody
    about it.

    The pause answers for a fleet not yet all on the new revision, which is the
    case it is read for: a pause stops replicas being replaced, and not one
    already replaced from becoming available. A rolling update nobody is
    advancing satisfies no count it has not already satisfied, so a caller told
    only "not yet" would spend the whole of its time waiting for a convergence
    that is not coming. Reported as a state rather than judged as a duration,
    which is what makes it readable here at all rather than a judgement §16
    keeps out of this side.

    A platform reporting the Deployment failed - past the deadline it declares,
    or unable to create its pods - is not converging it either, and ends the
    wait the same way.
    """
    if progress.is_awaiting_the_platform:
        return Arrival.STILL_ARRIVING

    if progress.has_converged:
        return Arrival.ARRIVED

    is_held = progress.is_paused and not progress.has_every_replica_updated

    return Arrival.WILL_NOT_ARRIVE if is_held or progress.has_failed else Arrival.STILL_ARRIVING


def _left_as_somebody_set_it(subject: str,
                             found: str,
                             *,
                             its_sync_is_of: str,
                             reconciliation_still_suspended: bool) -> UndoAttempt:
    """A change to a deployment the write tier found no longer Argus's, and so
    wrote nothing to - said in the tier's own words for what it found, and
    carrying whether reconciliation is back as every put-back of these kinds does:
    left standing, it is not; left as found, it is (`UndoAttempt`).

    By whom is the tier's to say and nothing is added to it here: a sync past the
    platform's own timeout is stopped in the words of one a person stopped, and
    the tier says it may be either.

    Two answers, decided on what the tier read rather than on what Argus found
    before it acted. Where the reconciliation Argus suspended still stands,
    resuming it would have the platform re-apply git over the person's change,
    so the tier left the suspension too: something of Argus's is still in place,
    and the change is left standing for a person to decide. Where nothing of
    Argus's stands - reconciliation was off before Argus came, or the person turned it
    back on themselves - the change is left as found, as a flag somebody changed
    is.

    `its_sync_is_of` follows the words for the suspension that still stands: what
    the platform calls the service, where that is another name.
    """
    if reconciliation_still_suspended:
        return UndoAttempt(
            subject=subject,
            outcome=Undone.LEFT_STANDING,
            detail=(
                f"was left as it was found ({found}) - and the reconciliation Argus "
                f"suspended{its_sync_is_of} still stands, because resuming it would "
                f"overwrite what was found"
            ),
            reconciliation_put_back=False
        )

    logger.info("change left as found", extra={"subject": subject, "found": found})

    return UndoAttempt(
        subject=subject,
        outcome=Undone.LEFT_AS_FOUND,
        detail=f"was left as found: {found}",
        reconciliation_put_back=True
    )


def _only_partly_put_back(subject: str,
                          its_own_half: str,
                          *,
                          its_sync_is_of: str,
                          its_own_half_put_back: bool,
                          reconciliation_put_back: bool) -> UndoAttempt:
    """The answer for a change the write tier put back only half of, naming the
    half that remains as Argus left it: its own (`its_own_half`, said as what
    remains) or the reconciliation Argus suspended (said as its automated sync, with
    `its_sync_is_of` after it: what the platform calls the service, where that is
    another name).
    Every kind that changes the deployment platform puts back these two halves.

    Carries whether reconciliation is back, which the outcome cannot say: a
    change whose own half failed with its reconciliation resumed has nothing of
    Argus's stopping it.
    """
    still_changed = ", ".join(
        what for what, put_back in (
            (its_own_half, its_own_half_put_back),
            (f"automated sync{its_sync_is_of}", reconciliation_put_back)
        ) if not put_back
    )
    logger.warning("change only partly put back",
                   extra={"subject": subject, "still_changed": still_changed})

    return UndoAttempt(
        subject=subject,
        outcome=Undone.NOT_ESTABLISHED,
        detail=(
            f"was only partly put back - {still_changed} "
            f"remains as Argus left it"
        ),
        reconciliation_put_back=reconciliation_put_back
    )


def _with_its_sync(put_back: str, descriptor: PlatformUndo, sync_restored: str) -> str:
    """A put-back in words, with `sync_restored` after them where Argus stopped
    the application's reconciliation to make the change.

    Where it was off before Argus came, Argus stopped nothing and resumed
    nothing, and the words end without it."""
    return f"{put_back}{sync_restored}" if descriptor.was_reconciling_itself else put_back


def _replicas(count: int) -> str:
    return "replica" if count == 1 else "replicas"


def _the_card_in_words(card: str | None) -> str:
    return "no card" if card is None else f"[{card}]"
