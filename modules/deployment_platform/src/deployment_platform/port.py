"""What Argus asks of whatever deploys its services, and what comes back.

Two ports, split where the MCP servers are split (spec §12.1): one that can only
read, and one that can also change the platform. The read server is handed the
first, so a change typed there does not type-check, and the line the two servers
draw holds in the code they run as well as in the processes they run in.

Every operation is named for what Argus wants rather than for the route that
answers it, and every answer is Argus's own value. Nothing here is a URL, a
selector or a response body; those are an adapter's, and an adapter is named for
its vendor.

A change is asked for as an intent - a rollback, a scale-out, an autoscaler held
still, pods held to one card - and each intent is five questions: what it would
be, worked out and dated; make it as planned; whether a claim's was made; whether
a made one still stands as Argus left it; and put it back. How many asks of the
platform each takes, in what order, and what the platform has to be kept from
doing meanwhile, is the adapter's: a platform that reconciles applications on its
own has to be held off one while a change of Argus's stands, and one that does
not has nothing to hold off.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Final, Protocol

from evidence_contract import PodPlacement, RolloutProgress
from mitigation_contract import (
    AcceleratorPinRestored,
    AcceleratorPinUndo,
    AutoscalerUndo,
    AutoscalingRestored,
    CapacityRestored,
    ChangeFound,
    DeploymentRestored,
    DeploymentRollbackUndo,
    Made,
    NotMade,
    Planned,
    ReplicaUndo,
)

# How far one scale-out may take a deployment, and how high a pin may raise an
# autoscaler's floor. Two doublings past the three replicas this estate's one
# deployment is declared with, which is the bound on the *size* of an attempt
# where the gate's cap bounds the *number* of them - and either alone leaves the
# other's failure available: a cap of two with no ceiling permits an unbounded
# second attempt, and a ceiling with no cap permits attempts without end below it.
#
# The port's rather than an adapter's, because it is Argus's bound on what it asks
# for, whichever platform is asked. A constant rather than a setting because this
# estate has one deployment, and a figure configured per environment would be a
# knob nobody has a second value for. The day there are two deployments of
# different sizes, this is the line that moves.
THE_MOST_REPLICAS_ARGUS_MAY_ASK_FOR: Final = 12


@dataclass(frozen=True)
class DeploymentRecord:
    """One deployment the platform recorded of an application, as a reader of
    its history is told it.

    `deployed_at` is when it landed, which is the moment its symptoms could
    start. Where it was synced from - the repository, the directory within it
    and the commit, git's own address for a set of manifests - and who started
    it are `None` where the platform did not say. How the platform names the
    deployment is its adapter's alone: no reader asks for one by it.

    `made_by_argus` is whether the account that started it is the one Argus
    goes by on the platform - which only the adapter knows - and `None` where
    that cannot be told: no account recorded, or none configured as Argus's.
    """

    revision: str
    deployed_at: str
    repo_url: str | None
    path: str | None
    initiated_by: str | None
    made_by_argus: bool | None = None


@dataclass(frozen=True)
class Mark:
    """Argus's mark on a change it writes: which action it was made for, by the
    action's row id, and when the write tier wrote it.

    Carried by the change itself, on the object changed, so that whoever reads
    the platform afterwards - a put-back asking whether anybody changed it since,
    a walk resumed after its worker died - can tell Argus's change from a
    person's, and which of Argus's actions it was.
    """

    action_id: str
    written_at: datetime


class DeploymentPlatformReads(Protocol):
    """What reading the platform can ask, and nothing that changes it.

    Failures raise a `DeploymentPlatformError`, never an empty answer: an outage
    read as "nothing deployed" or "it converged" is a fabricated account of an
    incident.
    """

    def deployments_of(self, application: str, /) -> list[DeploymentRecord]:
        """Every deployment the platform recorded, in the order it serves them."""
        ...

    def rollout_of(self, application: str, /) -> RolloutProgress:
        """How far the running Deployment has got towards what it was asked for."""
        ...

    def placements_of(self, application: str, /) -> list[PodPlacement]:
        """Where each of the application's pods is running, and since when.

        A pod whose node or start the platform does not say is left out, and a
        node whose card it does not say has none - never a guess at either.
        """
        ...


class Rollbacks(Protocol):
    """A deployment returned to the revision it ran before, and put back.

    The revision it returns to was reviewed and ran before, so a rollback
    replays somebody's change rather than authoring one, and writes nothing to
    the repository it came from. Which revision is worked out from the
    platform's own history and never asked for: the last of the stretch of one
    revision before the one running.

    Refusals are `ChangeRefused`, by the kind of refusal they are: exhausted
    where there is nothing earlier to return to, changed since where anybody
    else moved the deployment after the plan, and as the platform's failure says
    where it would not answer.
    """

    def plan_rollback(self, application: str, /) -> Planned[DeploymentRollbackUndo]:
        """The rollback of `application` to make, worked out and dated by the
        platform's own clock - and nothing changed."""
        ...

    def roll_back_deployment(self,
                             planned: Planned[DeploymentRollbackUndo],
                             mark: Mark,
                             /) -> DeploymentRollbackUndo:
        """Makes the rollback `planned` describes, where the platform still
        stands as the plan found it - answered as made, writing nothing, where
        this claim's rollback already landed - and reports what it cost, dated
        by when the platform made it. Whatever it leaves changed carries
        `mark` where the platform has an object to put one on; the rollback's
        own change the platform records as whose it was."""
        ...

    def restore_deployment(self,
                           descriptor: DeploymentRollbackUndo,
                           mark: Mark,
                           /) -> DeploymentRestored:
        """Puts back what the rollback `descriptor` records changed, where it is
        still Argus's, and says which of it was put back - nothing written over
        a change of somebody's since."""
        ...

    def whether_rollback_was_made(self,
                                  planned: Planned[DeploymentRollbackUndo],
                                  action_id: str,
                                  /) -> (Made[DeploymentRollbackUndo]
                                         | NotMade[DeploymentRollbackUndo]):
        """Whether the rollback the claim `action_id` planned was made - the
        write's own compare, with the write left out, refusing where the write
        would. Changes nothing."""
        ...

    def rollback_still_argus_s(self, descriptor: DeploymentRollbackUndo, /) -> ChangeFound:
        """Whether the rollback `descriptor` records still stands as Argus left
        it - the put-back's own check, asked on its own. Changes nothing."""
        ...


class ScaleOuts(Protocol):
    """A deployment given more replicas than it is running, and put back.

    How many is worked out and never asked for: twice the count the platform says
    is running, and never past `THE_MOST_REPLICAS_ARGUS_MAY_ASK_FOR`. There is
    no intent for the reverse: being wrong about adding capacity costs money,
    and being wrong about removing it costs an outage.

    Refusals as `Rollbacks` has them - exhausted where the deployment is already
    as large as Argus may make it.
    """

    def plan_scale_out(self, application: str, /) -> Planned[ReplicaUndo]:
        """The scale-out of `application` to make, worked out and dated by the
        platform's own clock - and nothing changed."""
        ...

    def scale_out(self, planned: Planned[ReplicaUndo], mark: Mark, /) -> ReplicaUndo:
        """Makes the scale-out `planned` describes, as `roll_back_deployment`
        makes a rollback."""
        ...

    def restore_replica_count(self, descriptor: ReplicaUndo, mark: Mark, /) -> CapacityRestored:
        """Puts back what the scale-out `descriptor` records changed, as
        `restore_deployment` puts back a rollback. A count an autoscaler owns is
        the controller's, and nobody's to put back."""
        ...

    def whether_scale_out_was_made(self,
                                   planned: Planned[ReplicaUndo],
                                   action_id: str,
                                   /) -> Made[ReplicaUndo] | NotMade[ReplicaUndo]:
        """Whether the scale-out the claim `action_id` planned was made under
        its mark, as `whether_rollback_was_made` asks of a rollback."""
        ...

    def scale_out_still_argus_s(self, descriptor: ReplicaUndo, action_id: str, /) -> ChangeFound:
        """Whether the scale-out `descriptor` records still stands as the claim
        `action_id` left it, as `rollback_still_argus_s` asks of a rollback."""
        ...


class AutoscalerPins(Protocol):
    """A deployment's autoscaler held still, and let go.

    Held by raising its floor to its ceiling and no further: the controller is
    left running with nowhere to scale down to, nothing is removed, and the
    ceiling - a bound a human declared - is never moved. Nor is the floor raised
    past `THE_MOST_REPLICAS_ARGUS_MAY_ASK_FOR`.

    Refusals as `Rollbacks` has them - exhausted where there is no room left
    between the floor and the ceiling - and one more: an application with no
    autoscaler is refused, since a pin reported as made on a controller that does
    not exist would be confirmed against a world that does not exist either.
    """

    def plan_autoscaler_pin(self, application: str, /) -> Planned[AutoscalerUndo]:
        """The pin of `application`'s autoscaler to make, worked out and dated
        by the platform's own clock - and nothing changed."""
        ...

    def pin_autoscaler(self, planned: Planned[AutoscalerUndo], mark: Mark, /) -> AutoscalerUndo:
        """Makes the pin `planned` describes, as `roll_back_deployment` makes a
        rollback."""
        ...

    def restore_autoscaler_floor(self,
                                 descriptor: AutoscalerUndo,
                                 mark: Mark,
                                 /) -> AutoscalingRestored:
        """Puts back what the pin `descriptor` records changed, as
        `restore_deployment` puts back a rollback."""
        ...

    def whether_autoscaler_pin_was_made(self,
                                        planned: Planned[AutoscalerUndo],
                                        action_id: str,
                                        /) -> Made[AutoscalerUndo] | NotMade[AutoscalerUndo]:
        """Whether the pin the claim `action_id` planned was made under its
        mark, as `whether_rollback_was_made` asks of a rollback."""
        ...

    def autoscaler_pin_still_argus_s(self,
                                     descriptor: AutoscalerUndo,
                                     action_id: str,
                                     /) -> ChangeFound:
        """Whether the pin `descriptor` records still stands as the claim
        `action_id` left it, as `rollback_still_argus_s` asks of a rollback."""
        ...


class AcceleratorPins(Protocol):
    """A deployment's pods held to one accelerator card, and let go.

    A drain: the pods move off a class of hardware and nothing deployed changes.
    Which card is the caller's, worked out from where the replicas ran before
    the onset - a placement the platform's adapter never saw.

    Refusals as `Rollbacks` has them - exhausted where the pods are already held
    to the card asked for.
    """

    def plan_accelerator_pin(self,
                             application: str,
                             accelerator: str,
                             /) -> Planned[AcceleratorPinUndo]:
        """The pin of `application`'s pods to `accelerator` to make, worked out
        and dated by the platform's own clock - and nothing changed."""
        ...

    def pin_to_accelerator(self,
                           planned: Planned[AcceleratorPinUndo],
                           mark: Mark,
                           /) -> AcceleratorPinUndo:
        """Makes the pin `planned` describes, as `roll_back_deployment` makes a
        rollback."""
        ...

    def restore_accelerator_pin(self,
                                descriptor: AcceleratorPinUndo,
                                mark: Mark,
                                /) -> AcceleratorPinRestored:
        """Puts back what the pin `descriptor` records changed - the card the
        pods were held to, or that they were held to none - as
        `restore_deployment` puts back a rollback."""
        ...

    def whether_accelerator_pin_was_made(self,
                                         planned: Planned[AcceleratorPinUndo],
                                         action_id: str,
                                         /) -> (Made[AcceleratorPinUndo]
                                                | NotMade[AcceleratorPinUndo]):
        """Whether the pin the claim `action_id` planned was made under its
        mark, as `whether_rollback_was_made` asks of a rollback."""
        ...

    def accelerator_pin_still_argus_s(self,
                                      descriptor: AcceleratorPinUndo,
                                      action_id: str,
                                      /) -> ChangeFound:
        """Whether the pin `descriptor` records still stands as the claim
        `action_id` left it, as `rollback_still_argus_s` asks of a rollback."""
        ...


class DeploymentPlatformWrites(DeploymentPlatformReads,
                               Rollbacks,
                               ScaleOuts,
                               AutoscalerPins,
                               AcceleratorPins,
                               Protocol):
    """What changing the platform can ask, beside everything reading can: each
    intent, and a restart.

    Every intent's change carries Argus's `Mark` wherever the platform has an
    object to put one on. A restart leaves nothing to put back, and carries
    none.
    """

    def restart(self, service: str, /) -> None:
        """Restarts the processes serving `service`."""
        ...

    def newest_pod_started_at(self, service: str, /) -> float | None:
        """When the newest process serving `service` came up, in epoch seconds.

        `None` where nothing is running or no start time can be read - the
        absence of a reading, never a reading of no change.
        """
        ...
