"""Making a deployment larger through the platform (spec §7.3, §12.1, §13).

The Argo CD adapter's scale-out, the port's `scale_outs` - the write tier's only action
that adds something rather than restoring something. Everything above the port sees a
service's name going in and a record of what changed coming back.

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
may ask for of the service (`deployed.DeployedAs`) and by the ceiling of the autoscaler
that sizes it, where one does. Nothing above the port could have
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
So an autoscaler here is left exactly as it was found, and recorded nowhere in the
descriptor. What it would take back at once is never asked for: a count over its ceiling
stops at the ceiling, and a scale-out with no room under it is refused - by the walk's
gate, off the port's `scaling_of`, and here where the gate could not read it or the count
got there since. One it takes back later is found out by the wait for it to arrive, which
reads the count asked for.

What the repository still declares is the size that was too small: `marked_change` says
why that mitigates without resolving. The count asked for is recorded beside it, which is
what a withdrawal compares the live count with.

A withdrawal puts back only what is still Argus's: `marked_change` says how that is
told, and why the sync is left suspended where it is not. Where an autoscaler owns the
count, the count is the controller's whatever it reads, and nobody's to put back: only
the sync is.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Final

from core import said_in_its_words
from core.stored import known
from mitigation_contract import (
    CapacityRestored,
    ChangeFound,
    ChangeRefused,
    Made,
    NotMade,
    OnAService,
    Planned,
    ReplicaUndo,
    a_refusal_saying_what_it_left,
    an_exhausted_action,
)

from deployment_platform.argocd.marked_change import (
    MarkedChange,
    MarkedKind,
    Place,
    Reading,
    Words,
)
from deployment_platform.argocd.server import ArgoCdServer, MarkedObject
from deployment_platform.deployed import DeployedAsOf, called_there
from deployment_platform.failures import DeploymentPlatformError
from deployment_platform.policy import (
    is_as_large_as_it_may_be,
    may_ask_for_the_count,
    the_count_to_ask_for,
    the_largest_count_within,
)
from deployment_platform.port import Mark
from deployment_platform.refusing import a_platform_refusal

logger = logging.getLogger(__name__)


class AlreadyAtItsLargest(ChangeRefused):
    """The deployment is already as large as Argus may make it.

    Refused as an exhausted action, before anything is changed
    (`an_exhausted_action`).
    """


class ScaleRefused(ChangeRefused):
    """The platform would not report the size, or would not change it - or the
    deployment is at its autoscaler's ceiling, which is a person's to raise."""


class _TheCount:
    """The count the platform says the Deployment is asked to run, read and written.

    Under an autoscaler the count is the controller's to move, within a sync period
    of any write. So it says nothing of whose the change is, this action's mark
    alone does, and nothing is written for it by a put-back. What the controller may
    move it to at most is read with it, and is what a scale-out stops at.
    """

    def the_place(self, service: str, server: ArgoCdServer, /) -> Place:
        autoscaler = server.autoscaler_of(service)

        return Place(autoscaler=autoscaler, says_nothing=autoscaler is not None)

    def the_value_at(self,
                     service: str,
                     place: Place,
                     server: ArgoCdServer,
                     /) -> Reading[int]:
        # The count last, since it is what somebody may be changing meanwhile.
        ceiling = (None if place.autoscaler is None
                   else server.autoscaler_bounds(service, place.autoscaler).ceiling)

        return Reading(place=place, value=server.rollout_of(service).replicas_wanted,
                       ceiling=ceiling)

    def write(self,
              service: str,
              place: Place,
              value: int,
              mark: Mark,
              server: ArgoCdServer,
              /) -> datetime | None:
        return server.scale(service, value, mark)


class _WhatAScaleOutDecides:
    """What a scale-out asked for and found, what it is held to, and what its put-back
    answers. `deployed_as` says the most replicas Argus may ask for of the service, which
    only a write is held to."""

    def __init__(self, deployed_as: DeployedAsOf) -> None:
        self._deployed_as = deployed_as

    def asked_for(self, record: ReplicaUndo, /) -> int | None:
        """The count, or `None` for a scale-out recorded without it."""
        return _asked_for(record)

    def found_at(self, record: ReplicaUndo, /) -> int:
        return record.was_replicas

    def why_the_rule_gives_no_such_plan(self,
                                        record: ReplicaUndo,
                                        reading: Reading[int],
                                        /) -> str | None:
        """Held against the count the plan found, not the one read now: an
        autoscaler may have moved that, and it is doubled again from there. And against
        the ceiling as it reads now, which may have come down since the plan."""
        most = self._deployed_as(record.service).most_replicas

        if may_ask_for_the_count(_asked_for(record), found=record.was_replicas,
                                 most=the_largest_count_within(reading.ceiling, most=most)):
            return None

        its_autoscaler_s = ("" if reading.ceiling is None
                            else f" and the [{reading.ceiling}] its autoscaler may")

        return (f"{_named(record.service)} asks for "
                f"[{_asked_for(record)}] replicas from [{record.was_replicas}], which is "
                f"not more than that and at most twice it, within the [{most}] Argus may ask "
                f"for{its_autoscaler_s}")

    def what_to_write(self,
                      record: ReplicaUndo,
                      reading: Reading[int],
                      left_behind: ReplicaUndo | None,
                      /) -> tuple[ReplicaUndo, int]:
        """The scale-out as planned, where the count is the one the plan found: what the
        claim says is asked for is what is asked for. Where an autoscaler moved it
        since - its routine move, and nobody's change - doubled from where it is now.

        Refused there as the plan is where there is no room left
        (`_refuse_where_there_is_no_room`), carrying `left_behind`.
        """
        running = record.was_replicas if reading.value is None else reading.value

        as_planned = _asked_for(record)

        if running == record.was_replicas and as_planned is not None:
            return record, as_planned

        most = self._deployed_as(record.service).most_replicas

        _refuse_where_there_is_no_room(record.service, running, ceiling=reading.ceiling,
                                       most=most, left_behind=left_behind)

        asked_for = the_count_to_ask_for(
            running, most=the_largest_count_within(reading.ceiling, most=most)
        )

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


def _asked_for(record: ReplicaUndo) -> int | None:
    """The count a scale-out asked for, or `None` where it was recorded without it."""
    return known(record.replicas_asked_for)


def _named(service: str) -> str:
    return f"the scale-out of [{service}]"


_WORDS: Final = Words[ReplicaUndo, int](
    noun="count",
    half="count",
    whose_sync="",
    put_back_of="replica count",
    already_made="deployment already scaled out",
    refused="scale-out refused",
    made="deployment scaled out",
    from_field="from_replicas",
    to_field="to_replicas",
    record_field="replicas_asked_for",
    the_change=lambda record: (
        f"the scale-out from [{record.was_replicas}] to [{_asked_for(record)}]"
    ),
    named=_named,
    as_it_reads=lambda service, reading: (
        f"[{service}] is asked to run [{reading.value}] replicas"
    ),
    neither=lambda record: (
        f"neither the [{record.was_replicas}] Argus found nor the "
        f"[{_asked_for(record)}] it asked for"
    ),
    could_not_read=lambda service: f"could not read what [{service}] is now",
    could_not_write=lambda record: (
        f"[{record.service}] could not be scaled to "
        f"[{_asked_for(record)}] replicas"
    )
)


def _a_scale_out(deployed_as: DeployedAsOf) -> MarkedKind[ReplicaUndo, CapacityRestored, int]:
    """The scale-out, as `marked_change` is told of it: the mark is on the Deployment."""
    return MarkedKind(
        marked=MarkedObject.DEPLOYMENT,
        logger=logger,
        refusal=ScaleRefused,
        found_made=Made[ReplicaUndo],
        found_not_made=NotMade[ReplicaUndo],
        words=_WORDS,
        kept=_TheCount(),
        decides=_WhatAScaleOutDecides(deployed_as)
    )


def _refusing_the_plan(said: str, error: DeploymentPlatformError) -> ScaleRefused:
    """A plan's refusal: a read that failed, with nothing changed before it."""
    return ScaleRefused(a_platform_refusal(said, error, asked_to_change=False,
                                           left_behind=None))


def plan_scale_out(service: str,
                   platform: ArgoCdServer,
                   deployed_as: DeployedAsOf) -> Planned[ReplicaUndo]:
    """The scale-out of `service` to make, worked out and dated - and
    nothing changed.

    Doubling rather than a figure somebody chose: what a saturated deployment
    needs is more capacity than it has, and the multiple of its current size is
    the only expression of that which does not need to know what the traffic is
    doing. Bounded by the most Argus may ask for of the service (`deployed_as`) and by the
    ceiling of the autoscaler that sizes it, which it reaches rather than exceeds.

    The count is the one the Deployment is asked to run, read from the live
    resource and not from the repository: after one scale-out the two disagree,
    and the number a doubling has to start from is the one in force. A platform
    that cannot say it is refused rather than guessed - a guess of one would
    halve a shop serving three.

    Dated by the platform's clock, read before anything it dates. A deployment
    already at either bound raises here, before a claim is written for it.
    """
    most = deployed_as(service).most_replicas

    try:
        since = platform.now(service)
        scaling = platform.scaling_of(service)
    except DeploymentPlatformError as error:
        raise _refusing_the_plan(
            f"could not read what [{service}] is running: {said_in_its_words(error)}", error
        ) from error

    running = scaling.replicas_wanted
    _refuse_where_there_is_no_room(service, running, ceiling=scaling.ceiling, most=most,
                                   left_behind=None)

    try:
        was_reconciling_itself = platform.is_syncing_itself(service)
    except DeploymentPlatformError as error:
        raise _refusing_the_plan(
            f"could not read whether [{service}] syncs itself: "
            f"{said_in_its_words(error)}", error
        ) from error

    return Planned(
        descriptor=ReplicaUndo(
            service=service,
            deployed_as=called_there(service, deployed_as),
            was_replicas=running,
            replicas_asked_for=the_count_to_ask_for(
                running, most=the_largest_count_within(scaling.ceiling, most=most)
            ),
            was_reconciling_itself=was_reconciling_itself
        ),
        since=since
    )


def _refuse_where_there_is_no_room(service: str,
                                   running: int,
                                   *,
                                   ceiling: int | None,
                                   most: int,
                                   left_behind: ReplicaUndo | None) -> None:
    """Raises where nothing larger than `running` may be asked for.

    At `ceiling` or past it, `ScaleRefused`, whatever `most` is: what answers the
    shortfall is a higher ceiling and a person's to raise, so a walk stops for one there
    rather than try a less likely explanation. At `most` or past it,
    `AlreadyAtItsLargest`, an exhausted action - and `ScaleRefused` where `left_behind`
    is something, since an exhausted action says it left nothing.
    """
    if ceiling is not None and is_as_large_as_it_may_be(running, most=ceiling):
        raise ScaleRefused(a_refusal_saying_what_it_left(
            f"[{service}] is asked to run [{running}] replicas, and its autoscaler may ask "
            f"for [{ceiling}] at most, so every one added would be taken back - a person has "
            f"to raise that ceiling first", left_behind
        ))

    if not is_as_large_as_it_may_be(running, most=most):
        return

    as_large = (f"[{service}] is running [{running}] replicas, which is as "
                f"large as Argus may make it ([{most}])")

    if left_behind is not None:
        raise ScaleRefused(a_refusal_saying_what_it_left(as_large, left_behind))

    raise AlreadyAtItsLargest(an_exhausted_action(as_large))


class ScaleOutsOnArgoCd:
    """The port's `scale_outs` on one Argo CD server: the plan worked out here, and the
    rest what `MarkedChange` answers of every change that carries a mark - each held to
    the most replicas Argus may ask for of the service it is about."""

    def __init__(self, server: ArgoCdServer, deployed_as: DeployedAsOf) -> None:
        self._server = server
        self._deployed_as = deployed_as
        self._change = MarkedChange(_a_scale_out(deployed_as), server)

    def plan(self, asked: OnAService, /) -> Planned[ReplicaUndo]:
        return plan_scale_out(asked.service, self._server, self._deployed_as)

    def make(self, planned: Planned[ReplicaUndo], mark: Mark, /) -> ReplicaUndo:
        """Asks the Deployment for the count of `planned` (`MarkedChange.make`). Under an
        autoscaler the count is no evidence of whose change it is, so this claim's mark
        alone says the scale-out was made, and a count moved since the plan is doubled
        from where it is now, up to the autoscaler's ceiling - refused where there is no
        room left."""
        return self._change.make(planned, mark)

    def was_made(self,
                 planned: Planned[ReplicaUndo],
                 action_id: str,
                 /) -> Made[ReplicaUndo] | NotMade[ReplicaUndo]:
        return self._change.was_made(planned, action_id)

    def still_argus_s(self, record: ReplicaUndo, action_id: str, /) -> ChangeFound:
        """Whether the scale-out is still as Argus left it - under an autoscaler, by the
        mark alone (`MarkedChange.still_argus_s`)."""
        return self._change.still_argus_s(record, action_id)

    def put_back(self, record: ReplicaUndo, mark: Mark, /) -> CapacityRestored:
        """Asks for the count Argus found and resumes the sync, where both are still
        Argus's (`MarkedChange.put_back`). Where an autoscaler owns the count, none is
        written whatever it reads: a figure written here would be re-derived within a
        sync period. The sync is still Argus's, and is resumed, and the answer says the
        count was left to its autoscaler."""
        return self._change.put_back(record, mark)
