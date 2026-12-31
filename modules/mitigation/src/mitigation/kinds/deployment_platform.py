"""The kinds of action taken on the deployment platform, and how each is put back.

A restart leaves nothing behind. Each of the others is put back by one tool of the write
tier, which restores the change and the sync Argus stopped for it (`PutBackByOneTool`).
"""

from __future__ import annotations

import logging
from abc import abstractmethod
from functools import partial
from typing import NamedTuple, override

from core import said_in_its_words
from core.stored import known
from evidence_contract import PlatformSync, RolloutProgress
from mitigation_contract import (
    ACCELERATOR_PINS,
    AUTOSCALER_PINS,
    ROLLBACKS,
    SCALE_OUTS,
    AcceleratorPinRestored,
    AcceleratorPinUndo,
    AutoscalerUndo,
    AutoscalingRestored,
    CapacityRestored,
    ChangeFound,
    DeploymentRestored,
    DeploymentRollbackUndo,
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
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
    WriteTierUnreachable,
    as_the_platform_calls_it,
    said_of_its_sync,
)
from pydantic import BaseModel

from mitigation.actions import UndoAttempt, Undone
from mitigation.arriving import Arrival, HasArrived, an_action_in_force_at_once
from mitigation.kinds.kind import LeavesAChange, Performed
from mitigation.tier_ports import PerformingWrites, PuttingBack, RolloutReader

logger = logging.getLogger(__name__)


class Restored(NamedTuple):
    """A change put back, in the kind's words.

    `detail` is what the outcome says became of it. `said_as` is the ending a
    kind gives it where `put_back_as` would say what did not happen, and `None`
    where that ending is true.
    """

    detail: str
    said_as: str | None = None


class _PutBackByOneTool[Act, Asked: BaseModel, Record: PlatformUndo, Answer: PutBack](
    LeavesAChange[Act, Asked, Record]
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
