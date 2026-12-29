"""Holding a deployment to one accelerator card through the platform, and letting
it go (spec §7.3, §12.1, §13).

The Argo CD adapter's pin to a card, the port's `accelerator_pins`.

A drain: the pods move off a class of hardware and nothing deployed changes. The
platform is told which card the deployment's pods may be scheduled onto, and the
scheduler does the rest. Nothing is removed and no replica count is touched,
which is what keeps this reversible, and what makes the thing to put back one
selector - including that there was none.

Which card is not decided here. It arrives worked out from a placement recorded
before anything was done; the adapter is told it, and does the work. An adapter
that chose the card would be judging which hardware is at fault from a cluster it can
see only now, after the walk had already read it as it was at the onset.

Several asks rather than one, in the order every action that changes live state
under a GitOps controller takes. The platform is asked which card the pods are
held to, then whether it is reconciling the application, which is then
suspended - a reconciling application has its declared pod template re-applied
at the next sync, selector included, so a pin taken under automated sync is a
mitigation with a timer on it. Only then is the pin written.

Which is also why this mitigates without resolving, and why the descriptor it
returns records two things. The repository still declares a template that lets
the pods land on any card, and reconciliation is off so that nothing re-applies
it. Both have to be put back by a withdrawal, and only this module ever knew
either.

A withdrawal lets go only of what is still Argus's, and reads the platform before
it writes to find out. Pods still held to the card Argus asked for, under the mark
of the action that asked for it, are let go; pods already back where Argus found
them need no write; any other selector - another card, none at all, or the very
card Argus asked for without that mark - is somebody's change since, and is left as
they set it, with the reconciliation Argus suspended left suspended too, because
resuming it would have the platform re-apply git over them.

How Argo CD is asked any of this is the client's (`client.ArgoCdClient`).
"""

from __future__ import annotations

import logging
from datetime import datetime

from core import said_in_its_words
from mitigation_contract import (
    AcceleratorPinRestored,
    AcceleratorPinUndo,
    ChangeFound,
    ChangeRefused,
    Made,
    NotMade,
    OnAnApplicationsCard,
    Planned,
    an_exhausted_action,
)

from deployment_platform.argocd.marked_change import MarkedChange, Place, Reading, Words
from deployment_platform.argocd.server import ArgoCdServer, MarkedObject
from deployment_platform.failures import DeploymentPlatformError
from deployment_platform.policy import may_ask_for_the_card
from deployment_platform.port import Mark
from deployment_platform.refusing import a_platform_refusal

logger = logging.getLogger(__name__)


class AlreadyPinned(ChangeRefused):
    """The deployment is already held to the card it was to be pinned to.

    Raised rather than answered with a no-op, and raised *before* anything is
    changed. Nothing would move, so a caller told "done" would record a
    mitigation that never happened and then judge the service against it - and
    the honest account is the one a refusal gives: the action Argus has for this
    cause is exhausted, so the walk moves on to another candidate.

    Marked as an exhausted action on the way out, which is what lets the walk do
    that rather than wake a human over a platform that answered correctly.
    """


class AcceleratorPinRefused(ChangeRefused):
    """The platform would not say which card the pods are held to, or would not
    change it."""


class _PinToACard:
    """The pin to a card, as `marked_change` is told of it: the mark on the
    Deployment, and the card its pods are held to - `None` where they are held to
    none, which is a value to put back like any other."""

    marked = MarkedObject.DEPLOYMENT
    logger = logger
    refusal = AcceleratorPinRefused
    found_made = Made[AcceleratorPinUndo]
    found_not_made = NotMade[AcceleratorPinUndo]
    words = Words(
        noun="card",
        half="pin",
        whose_sync="the application ",
        put_back_of="accelerator pin",
        already_made="deployment already pinned to accelerator",
        refused="accelerator pin refused",
        made="deployment pinned to accelerator",
        from_field=None,
        to_field="accelerator"
    )

    def asked_for(self, record: AcceleratorPinUndo, /) -> str:
        return record.pinned_to

    def found_at(self, record: AcceleratorPinUndo, /) -> str | None:
        return record.was_pinned_to

    def the_place(self, application: str, server: ArgoCdServer, /) -> Place:
        """The Deployment itself, which nothing has to look for."""
        return Place()

    def the_value_at(self,
                     application: str,
                     place: Place,
                     server: ArgoCdServer,
                     /) -> Reading[str | None]:
        return Reading(place=place, value=server.accelerator_pin_of(application))

    def write(self,
              application: str,
              place: Place,
              value: str | None,
              mark: Mark,
              server: ArgoCdServer,
              /) -> datetime | None:
        """Holds the pods to `value`, or takes the pin off where it is `None`. Either
        way every pod is replaced: the card is named in the template they are made
        from."""
        return server.set_accelerator_pin(application, value, mark)

    def why_the_rule_gives_no_such_plan(self,
                                        record: AcceleratorPinUndo,
                                        reading: Reading[str | None],
                                        /) -> str | None:
        if may_ask_for_the_card(record.pinned_to, found=record.was_pinned_to):
            return None

        return (f"{self.named(record.application)} asks to hold its pods to "
                f"[{record.pinned_to}], where it found them held already")

    def what_to_write(self,
                      record: AcceleratorPinUndo,
                      reading: Reading[str | None],
                      left_behind: AcceleratorPinUndo | None,
                      /) -> tuple[AcceleratorPinUndo, str]:
        """The change as planned: nothing but a person moves the card."""
        return record, record.pinned_to

    def answered(self, *,
                 half: bool,
                 sync: bool,
                 left_because: str | None,
                 sync_still_suspended: bool,
                 left_to_what_moves_it: bool) -> AcceleratorPinRestored:
        return AcceleratorPinRestored(pin_put_back=half, reconciliation_put_back=sync,
                                      left_because=left_because,
                                      reconciliation_still_suspended=sync_still_suspended)

    def the_change(self, record: AcceleratorPinUndo, /) -> str:
        return f"the pin from {_the_card(record.was_pinned_to)} to [{record.pinned_to}]"

    def named(self, application: str, /) -> str:
        return f"the pin of [{application}]"

    def as_it_reads(self, application: str, reading: Reading[str | None], /) -> str:
        return f"[{application}]'s pods are held to {_the_card(reading.value)}"

    def neither(self, record: AcceleratorPinUndo, /) -> str:
        return (f"neither {_the_card(record.was_pinned_to)} Argus found nor "
                f"{_the_card(record.pinned_to)} it pinned them to")

    def could_not_read(self, application: str, /) -> str:
        return f"could not read which card [{application}] is held to now"

    def could_not_write(self, record: AcceleratorPinUndo, /) -> str:
        return f"[{record.application}] could not be held to [{record.pinned_to}]"


def _refusing_the_plan(said: str, error: DeploymentPlatformError) -> AcceleratorPinRefused:
    """A plan's refusal: a read that failed, with nothing changed before it."""
    return AcceleratorPinRefused(a_platform_refusal(said, error, asked_to_change=False,
                                                    left_behind=None))


def plan_accelerator_pin(application: str,
                         accelerator: str,
                         platform: ArgoCdServer) -> Planned[AcceleratorPinUndo]:
    """The pin of `application`'s pods to `accelerator` to make, worked out and
    dated - and nothing changed.

    Dated by the platform's clock, read before anything it dates. A deployment
    already held to the card raises here, before a claim is written for it.
    """
    try:
        since = platform.now(application)
        was_pinned_to = platform.accelerator_pin_of(application)
    except DeploymentPlatformError as error:
        raise _refusing_the_plan(
            f"could not read which card [{application}] is held to: "
            f"{said_in_its_words(error)}", error
        ) from error

    if not may_ask_for_the_card(accelerator, found=was_pinned_to):
        raise AlreadyPinned(
            an_exhausted_action(
                f"[{application}] is already held to [{accelerator}], so there "
                f"is nothing here for a pin to move"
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
        descriptor=AcceleratorPinUndo(
            application=application,
            was_pinned_to=was_pinned_to,
            pinned_to=accelerator,
            was_reconciling_itself=was_reconciling_itself
        ),
        since=since
    )


def pin_to_accelerator(planned: Planned[AcceleratorPinUndo],
                       platform: ArgoCdServer,
                       mark: Mark) -> AcceleratorPinUndo:
    """Makes the pin `planned` describes (`MarkedChange.make`): the Deployment's
    pods held to its card. A selector somebody took off since is somebody's change
    as much as one somebody moved."""
    return MarkedChange(_PinToACard(), platform).make(planned, mark)


def whether_it_was_made(planned: Planned[AcceleratorPinUndo],
                        platform: ArgoCdServer,
                        action_id: str
                        ) -> Made[AcceleratorPinUndo] | NotMade[AcceleratorPinUndo]:
    """Whether the pin `planned` describes was made under the claim `action_id`
    (`MarkedChange.was_made`)."""
    return MarkedChange(_PinToACard(), platform).was_made(planned, action_id)


def still_argus_s(descriptor: AcceleratorPinUndo,
                  platform: ArgoCdServer,
                  action_id: str) -> ChangeFound:
    """Whether the pin `descriptor` records is still as Argus left it
    (`MarkedChange.still_argus_s`)."""
    return MarkedChange(_PinToACard(), platform).still_argus_s(descriptor, action_id)


def restore_accelerator_pin(descriptor: AcceleratorPinUndo,
                            platform: ArgoCdServer,
                            mark: Mark) -> AcceleratorPinRestored:
    """Puts the pods back where Argus found them and resumes the sync, where both
    are still Argus's (`MarkedChange.put_back`). Where there was no pin, that is
    taking this one off."""
    return MarkedChange(_PinToACard(), platform).put_back(descriptor, mark)


def _the_card(card: str | None) -> str:
    """A card as a sentence names it - including that there was none."""
    return "no card at all" if card is None else f"[{card}]"


class AcceleratorPinsOnArgoCd:
    """The port's `accelerator_pins` on one Argo CD server: each question answered
    by the function of this module that asks the server."""

    def __init__(self, server: ArgoCdServer) -> None:
        self._server = server

    def plan(self, asked: OnAnApplicationsCard, /) -> Planned[AcceleratorPinUndo]:
        return plan_accelerator_pin(asked.application, asked.accelerator, self._server)

    def make(self, planned: Planned[AcceleratorPinUndo], mark: Mark, /) -> AcceleratorPinUndo:
        return pin_to_accelerator(planned, self._server, mark)

    def was_made(self,
                 planned: Planned[AcceleratorPinUndo],
                 action_id: str,
                 /) -> Made[AcceleratorPinUndo] | NotMade[AcceleratorPinUndo]:
        return whether_it_was_made(planned, self._server, action_id)

    def still_argus_s(self, record: AcceleratorPinUndo, action_id: str, /) -> ChangeFound:
        return still_argus_s(record, self._server, action_id)

    def put_back(self, record: AcceleratorPinUndo, mark: Mark, /) -> AcceleratorPinRestored:
        return restore_accelerator_pin(record, self._server, mark)
