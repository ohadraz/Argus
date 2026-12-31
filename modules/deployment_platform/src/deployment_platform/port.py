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
still, pods held to one card - and each intent is a member of the port, asked the
same five questions as every other (`PlatformChange`): what it would be, worked
out and dated; make it as planned; whether a claim's was made; whether a made one
still stands as Argus left it; and put it back. One question is asked two ways,
and a member's type says which: whether a made one stands is told by the mark it
carries (`ToldByItsMark`) or by the account the platform recorded making it
(`ToldByTheAccount`).

How many asks of the platform each takes, in what order, and what the platform
has to be kept from doing meanwhile, is the adapter's: a platform that reconciles
applications on its own has to be held off one while a change of Argus's stands,
and one that does not has nothing to hold off.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from evidence_contract import PodPlacement, RolloutProgress, ServiceScaling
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
    OnAService,
    OnAServicesCard,
    Planned,
    PlatformUndo,
    PutBack,
    ReplicaUndo,
)


@dataclass(frozen=True)
class Applied:
    """What a deployment applied, in the two parts it is told from another by:
    the revision, and the whole of the source it was synced from - the
    repository and the directory, and whatever else the platform lets an
    application say of what it runs, an image among it.

    Each as the platform's adapter spells it, so that two are equal exactly
    where the platform takes them for one. Compared and never read: what is in
    the source is the adapter's to know. Apart, because a deployment can go back
    on either alone.
    """

    revision: str
    source: str


@dataclass(frozen=True)
class DeploymentRecord:
    """One deployment the platform recorded of an application, as a reader of
    its history is told it.

    `revision` is what the platform names what it ran by: a commit, where it was
    synced from a repository, and otherwise whatever it goes by there - a chart's
    version, for one, which is no commit of anything. `repo_url` is what tells them
    apart, so nobody takes a revision for a commit without it.

    `deployed_at` is when it landed, which is the moment its symptoms could
    start - a time and never its spelling, which is the platform's. `applied` is
    what tells it from another deployment of the same revision: a source edited at
    one commit is a deployment of its own. Where it was synced from - the
    repository, the directory within it and the commit,
    git's own address for a set of manifests - and who started it are `None`
    where the platform did not say. How the platform names the deployment is its
    adapter's alone: no reader asks for one by it.

    `made_by_argus` is whether the account that started it is the one Argus
    goes by on the platform - which only the adapter knows - and `None` where
    that cannot be told: no account recorded, or none configured as Argus's.
    """

    revision: str
    deployed_at: datetime
    applied: Applied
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


@dataclass(frozen=True)
class ComparedRollout:
    """How far a rollout has got, and what the replicas still to be replaced are
    replaced by.

    `replicas_replaced_alike` is how many of those the platform makes again as they
    are: from the same images and settings, in a restart or a move to another card.
    The platform counts one as not updated, as it counts a replica of the revision
    before, and only comparing the two says which it is.
    """

    progress: RolloutProgress
    replicas_replaced_alike: int


class DeploymentPlatformReads(Protocol):
    """What reading the platform can ask, and nothing that changes it.

    Failures raise a `DeploymentPlatformError`, never an empty answer: an outage
    read as "nothing deployed" or "it converged" is a fabricated account of an
    incident.
    """

    def deployments_of(self, service: str, /) -> list[DeploymentRecord]:
        """Every deployment the platform recorded, in the order it serves them."""
        ...

    def rollout_of(self, service: str, /) -> RolloutProgress:
        """How far the running Deployment has got towards what it was asked for.

        Beside the counts, how the last sync stands where it is under way or was not
        applied, for a caller waiting on a rollback: the Deployment read may still be the
        one before it."""
        ...

    def compared_rollout_of(self, service: str, /) -> ComparedRollout:
        """The same, and how many of the replicas still to be replaced are replaced
        by ones alike. Raised, never guessed, where the two cannot be compared: a
        new revision read as a restart is an incident said not to be there."""
        ...

    def scaling_of(self, service: str, /) -> ServiceScaling:
        """How many replicas the service's own deployment is asked to run, and the most
        the autoscaler that sizes it may ask for: `None` where no autoscaler does."""
        ...

    def placements_of(self, service: str, /) -> list[PodPlacement]:
        """Where each of the service's pods is running, and since when.

        A pod whose node or start the platform does not say is left out, and a
        node whose card it does not say has none - never a guess at either.
        """
        ...


class PlatformChange[Asked, Record: PlatformUndo, Answer: PutBack](Protocol):
    """One kind of change to the platform that leaves something to put back, and
    what Argus asks of each: every question but whether a made one still stands,
    which the two kinds of it below ask each in its own way.

    `Asked` is what the change is asked for with, `Record` what it leaves behind,
    which puts it back, and `Answer` what putting it back says.

    Refusals are `ChangeRefused`, by the kind of refusal they are: exhausted where
    there is nothing left to change, changed since where anybody else changed the
    same thing after the plan, and as the platform's failure says where it would
    not answer.
    """

    def plan(self, asked: Asked, /) -> Planned[Record]:
        """The change to make, worked out and dated by the platform's own clock -
        and nothing changed. Its record says what the platform calls the service
        (`deployed_as`), where that is not the service's own name."""
        ...

    def make(self, planned: Planned[Record], mark: Mark, /) -> Record:
        """Makes the change `planned` describes, where the platform still stands
        as the plan found it - answered as made, writing nothing, where this
        claim's change already landed - and reports what it cost. Whatever it
        leaves changed carries `mark` where the platform has an object to put
        one on, and the two land in one write: a worker that stopped between them
        would leave Argus's own change under nobody's name, with nothing to put it
        back by. A platform that takes them in two is held to the same: the value
        asked for, found under no mark, is refused as unaccounted for - here and by
        `was_made` - and never answered as somebody else's.

        A plan the kind's own rule would not give is refused, writing nothing:
        the plan is the caller's data, and how far Argus may go is not."""
        ...

    def was_made(self,
                 planned: Planned[Record],
                 action_id: str,
                 /) -> Made[Record] | NotMade[Record]:
        """Whether the change the claim `action_id` planned was made - the
        write's own compare, with the write left out, refusing where the write
        would. Changes nothing."""
        ...

    def put_back(self, record: Record, mark: Mark, /) -> Answer:
        """Puts back what the change `record` tells of changed, where it is still
        Argus's, and says which of it was put back - nothing written over a
        change of somebody's since. The very value Argus asked for, on an
        object that does not carry this action's mark, is somebody's as much as
        another value is: a value alone never says whose it is. What cannot be
        seen is a value changed and then set back to Argus's with the mark still
        on the object, which reads as Argus's own."""
        ...


class ToldByItsMark[Asked, Record: PlatformUndo, Answer: PutBack](
    PlatformChange[Asked, Record, Answer], Protocol
):
    """A change made to an object that can carry Argus's mark, so that whose it is
    is asked under a claim: only the claim says which mark to look for."""

    def still_argus_s(self, record: Record, action_id: str, /) -> ChangeFound:
        """Whether the change `record` tells of still stands as the claim
        `action_id` left it - the put-back's own check, asked on its own. Changes
        nothing."""
        ...


class ToldByTheAccount[Asked, Record: PlatformUndo, Answer: PutBack](
    PlatformChange[Asked, Record, Answer], Protocol
):
    """A change the platform itself records by the account that made it, so that
    whose it is needs no claim: the adapter knows the account Argus goes by."""

    def still_argus_s(self, record: Record, /) -> ChangeFound:
        """Whether the change `record` tells of still stands as Argus left it -
        the put-back's own check, asked on its own. Changes nothing."""
        ...


class DeploymentPlatformWrites(DeploymentPlatformReads, Protocol):
    """What changing the platform can ask, beside everything reading can: each
    intent, and a restart.

    Every intent's change carries Argus's `Mark` wherever the platform has an
    object to put one on. A restart leaves nothing to put back, and carries
    none.

    Each intent is declared as an attribute and not a property, so that a stand-in
    for the port made from this declaration refuses an intent nobody gave it,
    where one made from a property would answer whatever it was asked.
    """

    # A deployment returned to the revision it ran before, and put back.
    #
    # The revision it returns to was reviewed and ran before, so a rollback
    # replays somebody's change rather than authoring one, and writes nothing to
    # the repository it came from. Which revision is worked out from the
    # platform's own history and never asked for: the last of the stretch of
    # deployments applying one source at one revision, before the stretch running.
    # Dated by when the platform made it, and recorded by the platform as whose it
    # was.
    #
    # Never from a deployment that is itself a return - one whose revision, or
    # whose source, went back to what an earlier deployment held. What ran before
    # it is what somebody took away, and a rollback from it would bring that back.
    #
    # Exhausted where there is nothing earlier to return to, and where the one
    # running is a return.
    rollbacks: ToldByTheAccount[OnAService, DeploymentRollbackUndo, DeploymentRestored]

    # A deployment given more replicas than it is running, and put back.
    #
    # How many is worked out and never asked for: twice the count the platform
    # says is running, and never past the most Argus may ask for of the service
    # (`deployed.DeployedAs`), nor past the most the autoscaler that sizes it may: every
    # replica over that is taken back.
    # There is no intent for the reverse: being wrong about adding capacity costs
    # money, and being wrong about removing it costs an outage. A count an
    # autoscaler owns is the controller's, and nobody's to put back.
    #
    # It mitigates and resolves nothing: the traffic that outgrew the deployment
    # is still arriving, and the repository still asks for the size too small.
    #
    # Exhausted where the deployment is already as large as Argus may make it. Refused
    # plainly where it is as large as its autoscaler may make it, since raising that
    # ceiling is what answers it, and a person's to do.
    scale_outs: ToldByItsMark[OnAService, ReplicaUndo, CapacityRestored]

    # A deployment's autoscaler held still, and let go.
    #
    # Held by raising its floor to its ceiling and no further: the controller is
    # left running with nowhere to scale down to, nothing is removed, and the
    # ceiling - a bound a human declared - is never moved, since lowering it
    # would take capacity away. Nor is the floor raised past the most replicas
    # Argus may ask for of the service.
    #
    # It mitigates and resolves nothing: whatever the controller was reacting to
    # is still there.
    #
    # Exhausted where there is no room left between the floor and the ceiling -
    # and one refusal more: an application with no autoscaler is refused, since a
    # pin reported as made on a controller that does not exist would be confirmed
    # against a world that does not exist either.
    autoscaler_pins: ToldByItsMark[OnAService, AutoscalerUndo, AutoscalingRestored]

    # A deployment's pods held to one accelerator card, and let go.
    #
    # A drain: the pods move off a class of hardware and nothing deployed changes.
    # Which card is the caller's, worked out from where the replicas ran before
    # the onset - a placement the platform's adapter never saw. What is put back
    # is the card the pods were held to, or that they were held to none.
    #
    # It mitigates and resolves nothing: the code that behaves differently on the
    # other card is still there.
    #
    # Exhausted where the pods are already held to the card asked for.
    accelerator_pins: ToldByItsMark[OnAServicesCard, AcceleratorPinUndo,
                                    AcceleratorPinRestored]

    def restart(self, service: str, /) -> None:
        """Restarts the processes serving `service`."""
        ...

    def newest_pod_started_at(self, service: str, /) -> float | None:
        """When the newest process serving `service` came up, in epoch seconds.

        `None` where nothing is running or no start time can be read - the
        absence of a reading, never a reading of no change.
        """
        ...
