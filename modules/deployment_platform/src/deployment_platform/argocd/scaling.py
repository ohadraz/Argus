"""Making a deployment larger through the platform (spec §7.3, §12.1, §13).

The Argo CD adapter's scale-out, the port's `scale_outs` - the write tier's fourth
action, and the only one that adds something rather than restoring something.
Everything above the port sees an application name going in and a record of what
changed coming back.

A merge patch of the Deployment's count through Argo CD's own resource route, with
Argus's mark beside it. Not the `scale` action Argo CD builds in, which writes the
count and nothing else, so a count made through it could not say whose it was; and
not Kubernetes' own scale subresource, which would have put a Kubernetes client in
an adapter that has needed only Argo CD. How it is asked is the client's
(`client.ArgoCdClient`).

The count is the platform's to tell and Argus's to derive (`policy`). The repository
says what the deployment is asked to converge on and the platform says what it is
running, and those are different numbers the moment anybody scales - so the count
to replace is read from the live resource, doubled, and bounded by the most Argus
may ask for of the service (`deployed.DeployedAs`). Nothing above the port could have
named it honestly: a target is meaningless without the count it replaces, and an
agent asserting one would be asserting a fact no evidence in front of it carries.

Planned before it is made. The plan reads the count and whether the platform is
reconciling the application, works out the count to ask for, is dated by the
platform's own clock, and changes nothing - so a claim can carry it before
anything in the estate moves. The write takes the plan rather than working it out
again, and reads the platform once more before it writes: what it finds decides
whether the change is still to be made, was already made under this claim's mark,
or has been overtaken by somebody's change since.

Several asks rather than one, because the platform's own rules make it so. The
reconciliation is suspended before the count is written - Argo CD puts a live
replica count straight back at its next sync, so a scale-out taken under automated
sync is a mitigation with a timer on it and a service that returns to saturation
at a moment nothing in the record explains. Only then is the count written.

Reconciliation is one instance of a general rule and not the rule itself:
**anything that re-derives the state a mitigation just set has to be suspended or
changed before it is set**, and a repository is only one such thing. A live
autoscaler owns the replica count too, and re-derives it from its own metric
within a sync period.

This module deliberately does nothing about that, and the restraint is the point.
A scale-out is not the mitigation for a deployment whose count a controller is
moving - that is a different failure mode with a different answer, and the answer
patches the controller rather than working around it (`pinning.py`). A scale-out
that suspended an autoscaler to make itself stick would be one action quietly
becoming two, and it would be the wrong mode's answer arriving by the back door.
So an autoscaler here is left exactly as it was found, recorded nowhere in the
descriptor, and a scale-out aimed at a flapping deployment is left to be refuted
the way any action the evidence does not bear out is refuted: the count is
re-derived, the service does not recover, and the walk moves on.

Which is also why this mitigates without resolving, and why the descriptor it
returns records two things. The repository still asks for the size that was too
small, and reconciliation is off so that nothing re-applies it. Both have to be put
back by a withdrawal, and only this module ever knew either. It records the count
it asked for beside them, which is what that withdrawal compares the live count
with.

A withdrawal puts back only what is still Argus's, and reads the platform before
it writes to find out. A count still the one Argus asked for, under the mark of
the action that asked for it, is put back; one already back where Argus found it
needs no write; any other - the very count Argus asked for without that mark among
them - is somebody's since, and is left as they set it - with the reconciliation
Argus suspended left suspended too, because resuming it would have the platform
re-apply git over them.
Where an autoscaler owns the count, the count is the controller's whatever it
reads, and nobody's to put back: only the sync is.
"""

from __future__ import annotations

import logging
from datetime import datetime

from core import said_in_its_words
from mitigation_contract import (
    CapacityRestored,
    ChangeFound,
    ChangeRefused,
    Made,
    NotMade,
    OnAnApplication,
    Planned,
    ReplicaUndo,
    a_refusal_saying_what_it_left,
    an_exhausted_action,
)

from deployment_platform.argocd.marked_change import MarkedChange, Place, Reading, Words
from deployment_platform.argocd.server import ArgoCdServer, MarkedObject
from deployment_platform.deployed import DeployedAsOf
from deployment_platform.failures import DeploymentPlatformError
from deployment_platform.policy import (
    is_as_large_as_it_may_be,
    may_ask_for_the_count,
    the_count_to_ask_for,
)
from deployment_platform.port import Mark
from deployment_platform.refusing import a_platform_refusal

logger = logging.getLogger(__name__)


class AlreadyAtItsLargest(ChangeRefused):
    """The deployment is already as large as Argus may make it.

    Raised rather than answered with a no-op, and raised *before* anything is
    changed. A caller told "done" would record a mitigation that never happened
    and then judge the service against it - and the honest account is the one a
    refusal gives: the action Argus has for this cause is exhausted, so the walk
    moves on to another candidate.

    Marked as an exhausted action on the way out, which is what lets the walk do
    that. The tool worked, the estate was read correctly, and nothing was
    changed; a caller that could not tell this from a platform it failed to reach
    would wake a human over an answer.
    """


class ScaleRefused(ChangeRefused):
    """The platform would not report the size, or would not change it."""


class _RaisedCount:
    """The replica count, as `marked_change` is told of it: the mark on the
    Deployment, and the count the platform says it is asked to run.

    Under an autoscaler the count is the controller's to move, within a sync period
    of any write. So it says nothing of whose the change is, this action's mark
    alone does, and nothing is written for it by a put-back.

    `most` is the most replicas Argus may ask for of the service, which only a write
    is held to.
    """

    marked = MarkedObject.DEPLOYMENT
    logger = logger
    refusal = ScaleRefused
    found_made = Made[ReplicaUndo]
    found_not_made = NotMade[ReplicaUndo]
    words = Words(
        noun="count",
        half="count",
        whose_sync="",
        put_back_of="replica count",
        already_made="deployment already scaled out",
        refused="scale-out refused",
        made="deployment scaled out",
        from_field="from_replicas",
        to_field="to_replicas",
        record_field="replicas_asked_for"
    )

    def __init__(self, most: int) -> None:
        self._most = most

    def asked_for(self, record: ReplicaUndo, /) -> int | None:
        """The count, or `None` for a scale-out recorded without it."""
        return record.replicas_asked_for

    def found_at(self, record: ReplicaUndo, /) -> int:
        return record.was_replicas

    def the_place(self, application: str, server: ArgoCdServer, /) -> Place:
        autoscaler = server.autoscaler_of(application)

        return Place(autoscaler=autoscaler, says_nothing=autoscaler is not None)

    def the_value_at(self,
                     application: str,
                     place: Place,
                     server: ArgoCdServer,
                     /) -> Reading[int]:
        return Reading(place=place, value=server.rollout_of(application).replicas_wanted)

    def write(self,
              application: str,
              place: Place,
              value: int,
              mark: Mark,
              server: ArgoCdServer,
              /) -> datetime | None:
        return server.scale(application, value, mark)

    def why_the_rule_gives_no_such_plan(self,
                                        record: ReplicaUndo,
                                        reading: Reading[int],
                                        /) -> str | None:
        """Held against the count the plan found, not the one read now: an
        autoscaler may have moved that, and it is doubled again from there."""
        if may_ask_for_the_count(record.replicas_asked_for, found=record.was_replicas,
                                 most=self._most):
            return None

        return (f"{self.named(record.application)} asks for "
                f"[{record.replicas_asked_for}] replicas from [{record.was_replicas}], which is "
                f"not twice that within the [{self._most}] Argus may ask for")

    def what_to_write(self,
                      record: ReplicaUndo,
                      reading: Reading[int],
                      left_behind: ReplicaUndo | None,
                      /) -> tuple[ReplicaUndo, int]:
        """The scale-out, doubled from the count running now: the one the plan found,
        unless an autoscaler moved it since - its routine move, and nobody's change.

        Refused as exhausted where the count is already as large as Argus may make
        it - and plainly, carrying `left_behind`, where this claim's suspension
        stands: an exhausted action says it left nothing.
        """
        running = record.was_replicas if reading.value is None else reading.value

        if left_behind is not None and is_as_large_as_it_may_be(running, most=self._most):
            raise ScaleRefused(a_refusal_saying_what_it_left(
                _as_large_as_it_may_be(record.application, running, most=self._most), left_behind
            ))

        _refuse_where_it_is_as_large_as_it_may_be(record.application, running, most=self._most)

        asked_for = the_count_to_ask_for(running, most=self._most)

        return record.model_copy(update={
            "was_replicas": running, "replicas_asked_for": asked_for
        }), asked_for

    def answered(self, *,
                 half: bool,
                 sync: bool,
                 left_because: str | None,
                 sync_still_suspended: bool,
                 left_to_what_moves_it: bool) -> CapacityRestored:
        return CapacityRestored(count_put_back=half, reconciliation_put_back=sync,
                                left_because=left_because,
                                reconciliation_still_suspended=sync_still_suspended,
                                count_left_to_its_autoscaler=left_to_what_moves_it)

    def the_change(self, record: ReplicaUndo, /) -> str:
        return f"the scale-out from [{record.was_replicas}] to [{record.replicas_asked_for}]"

    def named(self, application: str, /) -> str:
        return f"the scale-out of [{application}]"

    def as_it_reads(self, application: str, reading: Reading[int], /) -> str:
        return f"[{application}] is asked to run [{reading.value}] replicas"

    def neither(self, record: ReplicaUndo, /) -> str:
        return (f"neither the [{record.was_replicas}] Argus found nor the "
                f"[{record.replicas_asked_for}] it asked for")

    def could_not_read(self, application: str, /) -> str:
        return f"could not read what [{application}] is now"

    def could_not_write(self, record: ReplicaUndo, /) -> str:
        return (f"[{record.application}] could not be scaled to "
                f"[{record.replicas_asked_for}] replicas")


def _refusing_the_plan(said: str, error: DeploymentPlatformError) -> ScaleRefused:
    """A plan's refusal: a read that failed, with nothing changed before it."""
    return ScaleRefused(a_platform_refusal(said, error, asked_to_change=False,
                                           left_behind=None))


def plan_scale_out(application: str,
                   platform: ArgoCdServer,
                   *,
                   most: int) -> Planned[ReplicaUndo]:
    """The scale-out of `application` to make, worked out and dated - and
    nothing changed.

    Doubling rather than a figure somebody chose: what a saturated deployment
    needs is more capacity than it has, and the multiple of its current size is
    the only expression of that which does not need to know what the traffic is
    doing. Bounded by `most`, which it reaches rather than exceeds.

    The count is the one the Deployment is asked to run, read from the live
    resource and not from the repository: after one scale-out the two disagree,
    and the number a doubling has to start from is the one in force. A platform
    that cannot say it is refused rather than guessed - a guess of one would
    halve a shop serving three.

    Dated by the platform's clock, read before anything it dates. A deployment
    already at `most` raises here, before a claim is written for it.
    """
    try:
        since = platform.now(application)
        running = platform.rollout_of(application).replicas_wanted
    except DeploymentPlatformError as error:
        raise _refusing_the_plan(
            f"could not read what [{application}] is running: {said_in_its_words(error)}", error
        ) from error

    _refuse_where_it_is_as_large_as_it_may_be(application, running, most=most)

    try:
        was_reconciling_itself = platform.is_syncing_itself(application)
    except DeploymentPlatformError as error:
        raise _refusing_the_plan(
            f"could not read whether [{application}] syncs itself: "
            f"{said_in_its_words(error)}", error
        ) from error

    return Planned(
        descriptor=ReplicaUndo(
            application=application,
            was_replicas=running,
            replicas_asked_for=the_count_to_ask_for(running, most=most),
            was_reconciling_itself=was_reconciling_itself
        ),
        since=since
    )


def scale_out(planned: Planned[ReplicaUndo],
              platform: ArgoCdServer,
              mark: Mark,
              *,
              most: int) -> ReplicaUndo:
    """Makes the scale-out `planned` describes (`MarkedChange.make`): the Deployment
    asked for its count. Under an autoscaler the count is no evidence of whose
    change it is, so this claim's mark alone says the scale-out was made, and a
    count moved since the plan is doubled from where it is now - refused as
    exhausted where that is already as large as Argus may make it."""
    return MarkedChange(_RaisedCount(most), platform).make(planned, mark)


def _refuse_where_it_is_as_large_as_it_may_be(application: str,
                                              running: int,
                                              *,
                                              most: int) -> None:
    """Raises `AlreadyAtItsLargest` where `running` is at `most` or past it."""
    if is_as_large_as_it_may_be(running, most=most):
        raise AlreadyAtItsLargest(
            an_exhausted_action(_as_large_as_it_may_be(application, running, most=most))
        )


def _as_large_as_it_may_be(application: str, running: int, *, most: int) -> str:
    return (f"[{application}] is running [{running}] replicas, which is as "
            f"large as Argus may make it ([{most}])")


def whether_it_was_made(planned: Planned[ReplicaUndo],
                        platform: ArgoCdServer,
                        action_id: str,
                        *,
                        most: int
                        ) -> Made[ReplicaUndo] | NotMade[ReplicaUndo]:
    """Whether the scale-out `planned` describes was made under the claim
    `action_id` (`MarkedChange.was_made`)."""
    return MarkedChange(_RaisedCount(most), platform).was_made(planned, action_id)


def still_argus_s(descriptor: ReplicaUndo,
                  platform: ArgoCdServer,
                  action_id: str,
                  *,
                  most: int) -> ChangeFound:
    """Whether the scale-out `descriptor` records is still as Argus left it - under
    an autoscaler, by the mark alone (`MarkedChange.still_argus_s`)."""
    return MarkedChange(_RaisedCount(most), platform).still_argus_s(descriptor, action_id)


def restore_replica_count(descriptor: ReplicaUndo,
                          platform: ArgoCdServer,
                          mark: Mark,
                          *,
                          most: int) -> CapacityRestored:
    """Asks for the count Argus found and resumes the sync, where both are still
    Argus's (`MarkedChange.put_back`). Where an autoscaler owns the count, none is
    written whatever it reads: a figure written here would be re-derived within a
    sync period. The sync is still Argus's, and is resumed, and the answer says the
    count was left to its autoscaler."""
    return MarkedChange(_RaisedCount(most), platform).put_back(descriptor, mark)


class ScaleOutsOnArgoCd:
    """The port's `scale_outs` on one Argo CD server: each question answered by
    the function of this module that asks the server, with the most replicas Argus may
    ask for of the service it is asked about."""

    def __init__(self, server: ArgoCdServer, deployed_as: DeployedAsOf) -> None:
        self._server = server
        self._deployed_as = deployed_as

    def plan(self, asked: OnAnApplication, /) -> Planned[ReplicaUndo]:
        return plan_scale_out(asked.application, self._server,
                              most=self._the_most_for(asked.application))

    def make(self, planned: Planned[ReplicaUndo], mark: Mark, /) -> ReplicaUndo:
        return scale_out(planned, self._server, mark,
                         most=self._the_most_for(planned.descriptor.application))

    def was_made(self,
                 planned: Planned[ReplicaUndo],
                 action_id: str,
                 /) -> Made[ReplicaUndo] | NotMade[ReplicaUndo]:
        return whether_it_was_made(planned, self._server, action_id,
                                   most=self._the_most_for(planned.descriptor.application))

    def still_argus_s(self, record: ReplicaUndo, action_id: str, /) -> ChangeFound:
        return still_argus_s(record, self._server, action_id,
                             most=self._the_most_for(record.application))

    def put_back(self, record: ReplicaUndo, mark: Mark, /) -> CapacityRestored:
        return restore_replica_count(record, self._server, mark,
                                     most=self._the_most_for(record.application))

    def _the_most_for(self, application: str) -> int:
        return self._deployed_as(application).most_replicas
