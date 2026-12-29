"""Holding a deployment's autoscaler still through the platform (spec §7.3, §12.1,
§13).

The Argo CD adapter's autoscaler pin, the port's `autoscaler_pins` - the write
tier's fifth action, and the first that *stops* something rather than adding or
restoring something. It stops it by raising a floor: the controller is
left running, with nowhere left to scale down to. Nothing is removed, nothing is
deleted, and the ceiling a human declared is never moved - which is what keeps
this reversible, and what makes the thing to put back one number.

Written as the scale-out beside it is: a merge patch of the resource itself, with
Argus's mark beside the floor. How is the client's (`client.ArgoCdClient`).

Where the autoscaler is is discovered rather than configured, which is what
separates this from the restart and the scale-out. Both of those
address a resource whose name the caller already knows. An autoscaler's is not
knowable that way - it is named by whoever wrote the chart, and it need not be
named after the deployment it scales - and the platform already publishes the
answer. So a pin asks where to write rather than being told, and a namespace held
in configuration is one fewer copy of a fact the cluster owns.

The bounds are the platform's to tell and this module's to read. The repository
says what the autoscaler is asked to converge on and the platform says what it is
running, and those are different numbers the moment anybody pins - so the floor to
replace and the ceiling to raise it to are both read from the live resource.
Nothing above the port could have named either honestly.

Several asks rather than one, which is the scale-out's plus the question of where
to send them. The platform is asked where the autoscaler is, then for its bounds,
then whether it is reconciling the application, which is then suspended - Argo CD
re-applies an autoscaler's whole manifest at its next sync, floor included, so a
pin taken under automated sync is a mitigation with a timer on it and a service
that returns to flapping at a moment nothing in the record explains. Only then is
the floor raised.

Which is also why this mitigates without resolving, and why the descriptor it
returns records two things. The repository still declares the floor the controller
was thrashing between, and reconciliation is off so that nothing re-applies it.
Both have to be put back by a withdrawal, and only this module ever knew either.

A withdrawal puts back only what is still Argus's, and reads the platform before
it writes to find out. A floor still the one Argus asked for, under the mark of the
action that asked for it, is put back; one already back where Argus found it needs
no write; any other - the very floor Argus asked for without that mark, or an
autoscaler no longer there at all, among them - is somebody's change since, and is
left as they set it, with the reconciliation Argus suspended left suspended too,
because resuming it would have the platform re-apply git over them.
"""

from __future__ import annotations

import logging
from datetime import datetime

from core import said_in_its_words
from mitigation_contract import (
    AutoscalerUndo,
    AutoscalingRestored,
    ChangeFound,
    ChangeRefused,
    Made,
    NotMade,
    OnAnApplication,
    Planned,
    an_exhausted_action,
    with_what_it_left,
)

from deployment_platform.argocd.marked_change import MarkedChange, Place, Reading, Words
from deployment_platform.argocd.server import ArgoCdServer, Autoscaler, MarkedObject
from deployment_platform.deployed import DeployedAsOf
from deployment_platform.failures import DeploymentPlatformError, DeploymentPlatformRefused
from deployment_platform.policy import may_ask_for_the_floor, the_highest_floor_within
from deployment_platform.port import Mark
from deployment_platform.refusing import a_platform_refusal

logger = logging.getLogger(__name__)


class AlreadyHeldStill(ChangeRefused):
    """There is no room left between the floor and the ceiling.

    Raised rather than answered with a no-op, and raised *before* anything is
    changed. A count that is not moving has nothing about it left to stop, so a
    caller told "done" would record a mitigation that never happened and then
    judge the service against it - and the honest account is the one a refusal
    gives: the action Argus has for this cause is exhausted, so the walk moves on
    to another candidate.

    Marked as an exhausted action on the way out, which is what lets the walk do
    that. The tool worked, the estate was read correctly, and nothing was
    changed; a caller that could not tell this from a platform it failed to reach
    would wake a human over an answer.
    """


class PinRefused(ChangeRefused):
    """The platform would not report the bounds, or would not change them."""


class _RaisedFloor:
    """The autoscaler's floor, as `marked_change` is told of it: the mark on the
    autoscaler, and the floor its live resource declares.

    The autoscaler is looked for each time rather than remembered: a put-back can
    arrive hours later, and where a resource lives is the platform's to answer at
    the moment it is asked. One no longer there is gone, which no floor says.

    `most` is the most replicas Argus may ask for of the service, which only a write
    is held to.
    """

    marked = MarkedObject.AUTOSCALER
    logger = logger
    refusal = PinRefused
    found_made = Made[AutoscalerUndo]
    found_not_made = NotMade[AutoscalerUndo]
    words = Words(
        noun="floor",
        half="floor",
        whose_sync="the application ",
        put_back_of="autoscaler floor",
        already_made="autoscaler floor already raised",
        refused="autoscaler pin refused",
        made="autoscaler floor raised",
        from_field="from_floor",
        to_field="to_floor"
    )

    def __init__(self, most: int) -> None:
        self._most = most

    def asked_for(self, record: AutoscalerUndo, /) -> int:
        return record.min_replicas_asked_for

    def found_at(self, record: AutoscalerUndo, /) -> int:
        return record.was_min_replicas

    def the_place(self, application: str, server: ArgoCdServer, /) -> Place:
        autoscaler = server.autoscaler_of(application)

        return Place(autoscaler=autoscaler, taken_away=None if autoscaler is not None else (
            f"[{application}] has no autoscaler among its resources any more, so "
            f"the one Argus held still was taken away since"
        ))

    def the_value_at(self,
                     application: str,
                     place: Place,
                     server: ArgoCdServer,
                     /) -> Reading[int]:
        if place.autoscaler is None:
            return Reading(place=place, value=None)

        bounds = server.autoscaler_bounds(application, place.autoscaler)

        return Reading(place=place, value=bounds.floor, ceiling=bounds.ceiling)

    def write(self,
              application: str,
              place: Place,
              value: int,
              mark: Mark,
              server: ArgoCdServer,
              /) -> datetime | None:
        """Sets the floor on the autoscaler just found, and refuses where there is
        none: nothing was asked of the platform, so nothing was applied."""
        if place.autoscaler is None:
            raise DeploymentPlatformRefused(f"{place.taken_away}", known_not_applied=True)

        return server.set_autoscaler_floor(application, place.autoscaler, value, mark)

    def why_the_rule_gives_no_such_plan(self,
                                        record: AutoscalerUndo,
                                        reading: Reading[int],
                                        /) -> str | None:
        """Held against the ceiling as it reads now, which may have come down since
        the plan."""
        if may_ask_for_the_floor(record.min_replicas_asked_for, found=record.was_min_replicas,
                                 ceiling=reading.ceiling, most=self._most):
            return None

        return (f"{self.named(record.application)} asks for a floor of "
                f"[{record.min_replicas_asked_for}] from [{record.was_min_replicas}], which is "
                f"not a floor raised within what Argus may ask for")

    def what_to_write(self,
                      record: AutoscalerUndo,
                      reading: Reading[int],
                      left_behind: AutoscalerUndo | None,
                      /) -> tuple[AutoscalerUndo, int]:
        """The change as planned: nothing but a person moves a floor."""
        return record, record.min_replicas_asked_for

    def answered(self, *,
                 half: bool,
                 sync: bool,
                 left_because: str | None,
                 sync_still_suspended: bool,
                 left_to_what_moves_it: bool) -> AutoscalingRestored:
        return AutoscalingRestored(floor_put_back=half, reconciliation_put_back=sync,
                                   left_because=left_because,
                                   reconciliation_still_suspended=sync_still_suspended)

    def the_change(self, record: AutoscalerUndo, /) -> str:
        return (f"the pin from [{record.was_min_replicas}] to "
                f"[{record.min_replicas_asked_for}]")

    def named(self, application: str, /) -> str:
        return f"the pin of [{application}]'s autoscaler"

    def as_it_reads(self, application: str, reading: Reading[int], /) -> str:
        return (f"[{application}]'s autoscaler "
                f"{'is gone' if reading.place.gone else f'may fall to [{reading.value}]'}")

    def neither(self, record: AutoscalerUndo, /) -> str:
        return (f"neither the [{record.was_min_replicas}] Argus found nor the "
                f"[{record.min_replicas_asked_for}] it asked for")

    def could_not_read(self, application: str, /) -> str:
        return f"could not read what [{application}]'s autoscaler is now"

    def could_not_write(self, record: AutoscalerUndo, /) -> str:
        return (f"[{record.application}]'s autoscaler floor could not be raised to "
                f"[{record.min_replicas_asked_for}]")


def _refusing_the_plan(said: str, error: DeploymentPlatformError) -> PinRefused:
    """A plan's refusal: a read that failed, with nothing changed before it."""
    return PinRefused(a_platform_refusal(said, error, asked_to_change=False,
                                         left_behind=None))


def plan_autoscaler_pin(application: str,
                        platform: ArgoCdServer,
                        *,
                        most: int) -> Planned[AutoscalerUndo]:
    """The pin of `application`'s autoscaler to make, worked out and dated - and
    nothing changed.

    Its floor raised to its ceiling and no further, because the ceiling is a
    bound a human declared - and no further than `most`, where that is lower. What
    Argus is choosing here is not how many replicas should run - that is not its
    to choose even in principle - but that the count should stop moving, and equal
    bounds are how a controller is stopped without being taken away.

    Dated by the platform's clock, read before anything it dates. An application
    with no autoscaler, or one with no room left between its bounds, raises here,
    before a claim is written for it.
    """
    try:
        since = platform.now(application)
        autoscaler = _where_the_autoscaler_is(application, platform)
        bounds = platform.autoscaler_bounds(application, autoscaler)
    except DeploymentPlatformError as error:
        raise _refusing_the_plan(
            f"could not read [{application}]'s autoscaler: {said_in_its_words(error)}", error
        ) from error

    the_floor_to_ask_for = the_highest_floor_within(bounds.ceiling, most=most)

    if not may_ask_for_the_floor(the_floor_to_ask_for, found=bounds.floor,
                                 ceiling=bounds.ceiling, most=most):
        raise AlreadyHeldStill(
            an_exhausted_action(
                f"[{application}]'s autoscaler may fall to [{bounds.floor}] "
                f"replica{'' if bounds.floor == 1 else 's'} and rise to "
                f"[{bounds.ceiling}], and the highest floor "
                f"Argus may ask for is [{the_floor_to_ask_for}] - so there is no "
                f"room left between the two and nothing here for a pin to stop"
            )
        )

    try:
        was_reconciling_itself = platform.is_syncing_itself(application)
    except DeploymentPlatformError as error:
        raise _refusing_the_plan(
            f"could not read whether [{application}] syncs itself: "
            f"{said_in_its_words(error)}", error
        ) from error

    return Planned(
        descriptor=AutoscalerUndo(
            application=application,
            was_min_replicas=bounds.floor,
            min_replicas_asked_for=the_floor_to_ask_for,
            was_reconciling_itself=was_reconciling_itself
        ),
        since=since
    )


def pin_autoscaler(planned: Planned[AutoscalerUndo],
                   platform: ArgoCdServer,
                   mark: Mark,
                   *,
                   most: int) -> AutoscalerUndo:
    """Makes the pin `planned` describes (`MarkedChange.make`): the autoscaler's
    floor raised. An autoscaler gone since is somebody's change, since a pin would
    have nowhere to go. The plan is held to the ceiling as the platform reads it
    now, as well as to the most Argus may ask for."""
    return MarkedChange(_RaisedFloor(most), platform).make(planned, mark)


def whether_it_was_made(planned: Planned[AutoscalerUndo],
                        platform: ArgoCdServer,
                        action_id: str,
                        *,
                        most: int
                        ) -> Made[AutoscalerUndo] | NotMade[AutoscalerUndo]:
    """Whether the pin `planned` describes was made under the claim `action_id`
    (`MarkedChange.was_made`)."""
    return MarkedChange(_RaisedFloor(most), platform).was_made(planned, action_id)


def still_argus_s(descriptor: AutoscalerUndo,
                  platform: ArgoCdServer,
                  action_id: str,
                  *,
                  most: int) -> ChangeFound:
    """Whether the pin `descriptor` records is still as Argus left it, on an
    autoscaler still there (`MarkedChange.still_argus_s`)."""
    return MarkedChange(_RaisedFloor(most), platform).still_argus_s(descriptor, action_id)


def restore_autoscaler_floor(descriptor: AutoscalerUndo,
                             platform: ArgoCdServer,
                             mark: Mark,
                             *,
                             most: int) -> AutoscalingRestored:
    """Lowers the floor to where Argus found it and resumes the sync, where both are
    still Argus's (`MarkedChange.put_back`). An autoscaler no longer among the
    application's resources was taken away by somebody, and resuming the sync would
    have the platform bring back what they removed; one the platform could not be
    asked about is not one somebody removed."""
    return MarkedChange(_RaisedFloor(most), platform).put_back(descriptor, mark)


def _where_the_autoscaler_is(application: str,
                             platform: ArgoCdServer) -> Autoscaler:
    """The autoscaler the platform names for `application`, or a refusal.

    Refused where it names none, which is the one thing a caller reading this
    cannot check for itself: a pin performed against a controller that does not
    exist would be reported as done and then confirmed against a world that does
    not exist either.
    """
    autoscaler = platform.autoscaler_of(application)

    if autoscaler is None:
        raise PinRefused(with_what_it_left(
            f"[{application}] has no autoscaler among its resources, so there is "
            f"no autoscaler here to hold still",
            None
        ))

    return autoscaler


class AutoscalerPinsOnArgoCd:
    """The port's `autoscaler_pins` on one Argo CD server: each question answered
    by the function of this module that asks the server, with the most replicas Argus
    may ask for of the service it is asked about."""

    def __init__(self, server: ArgoCdServer, deployed_as: DeployedAsOf) -> None:
        self._server = server
        self._deployed_as = deployed_as

    def plan(self, asked: OnAnApplication, /) -> Planned[AutoscalerUndo]:
        return plan_autoscaler_pin(asked.application, self._server,
                                   most=self._the_most_for(asked.application))

    def make(self, planned: Planned[AutoscalerUndo], mark: Mark, /) -> AutoscalerUndo:
        return pin_autoscaler(planned, self._server, mark,
                              most=self._the_most_for(planned.descriptor.application))

    def was_made(self,
                 planned: Planned[AutoscalerUndo],
                 action_id: str,
                 /) -> Made[AutoscalerUndo] | NotMade[AutoscalerUndo]:
        return whether_it_was_made(planned, self._server, action_id,
                                   most=self._the_most_for(planned.descriptor.application))

    def still_argus_s(self, record: AutoscalerUndo, action_id: str, /) -> ChangeFound:
        return still_argus_s(record, self._server, action_id,
                             most=self._the_most_for(record.application))

    def put_back(self, record: AutoscalerUndo, mark: Mark, /) -> AutoscalingRestored:
        return restore_autoscaler_floor(record, self._server, mark,
                                        most=self._the_most_for(record.application))

    def _the_most_for(self, application: str) -> int:
        return self._deployed_as(application).most_replicas
