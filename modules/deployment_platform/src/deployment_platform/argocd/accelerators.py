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

What the repository still declares is a template that lets the pods land on any card:
`marked_change` says why that mitigates without resolving.

A withdrawal puts back only what is still Argus's: `marked_change` says how that is
told, and why the sync is left suspended where it is not. Pods held to no card at all,
where Argus asked for one, are somebody's change like any other.

How Argo CD is asked any of this is the client's (`client.ArgoCdClient`).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Final

from core import said_in_its_words
from mitigation_contract import (
    AcceleratorPinRestored,
    AcceleratorPinUndo,
    ChangeFound,
    ChangeRefused,
    Made,
    NotMade,
    OnAServicesCard,
    Planned,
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
from deployment_platform.policy import may_ask_for_the_card
from deployment_platform.port import Mark
from deployment_platform.refusing import a_platform_refusal

logger = logging.getLogger(__name__)


class AlreadyPinned(ChangeRefused):
    """The deployment is already held to the card it was to be pinned to.

    Nothing would move. Refused as an exhausted action, before anything is changed
    (`an_exhausted_action`).
    """


class AcceleratorPinRefused(ChangeRefused):
    """The platform would not say which card the pods are held to, or would not
    change it."""


class _TheCard:
    """The card the Deployment's pods are held to, read and written - `None` where they
    are held to none, which is a value to put back like any other."""

    def the_place(self, service: str, server: ArgoCdServer, /) -> Place:
        """The Deployment itself, which nothing has to look for."""
        return Place()

    def the_value_at(self,
                     service: str,
                     place: Place,
                     server: ArgoCdServer,
                     /) -> Reading[str | None]:
        return Reading(place=place, value=server.accelerator_pin_of(service))

    def write(self,
              service: str,
              place: Place,
              value: str | None,
              mark: Mark,
              server: ArgoCdServer,
              /) -> datetime | None:
        """Holds the pods to `value`, or takes the pin off where it is `None`. Either
        way every pod is replaced: the card is named in the template they are made
        from."""
        return server.set_accelerator_pin(service, value, mark)


class _WhatAPinDecides:
    """What a pin to a card asked for and found, what it is held to, and what its
    put-back answers."""

    def asked_for(self, record: AcceleratorPinUndo, /) -> str:
        return record.pinned_to

    def found_at(self, record: AcceleratorPinUndo, /) -> str | None:
        return record.was_pinned_to

    def why_the_rule_gives_no_such_plan(self,
                                        record: AcceleratorPinUndo,
                                        reading: Reading[str | None],
                                        /) -> str | None:
        if may_ask_for_the_card(record.pinned_to, found=record.was_pinned_to):
            return None

        return (f"{_named(record.service)} asks to hold its pods to "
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


def _named(service: str) -> str:
    return f"the pin of [{service}]"


def _the_card(card: str | None) -> str:
    """A card as a sentence names it - including that there was none."""
    return "no card at all" if card is None else f"[{card}]"


_WORDS: Final = Words[AcceleratorPinUndo, str | None](
    noun="card",
    half="pin",
    whose_sync="the application ",
    put_back_of="accelerator pin",
    already_made="deployment already pinned to accelerator",
    refused="accelerator pin refused",
    made="deployment pinned to accelerator",
    from_field=None,
    to_field="accelerator",
    the_change=lambda record: (
        f"the pin from {_the_card(record.was_pinned_to)} to [{record.pinned_to}]"
    ),
    named=_named,
    as_it_reads=lambda service, reading: (
        f"[{service}]'s pods are held to {_the_card(reading.value)}"
    ),
    neither=lambda record: (
        f"neither {_the_card(record.was_pinned_to)} Argus found nor "
        f"{_the_card(record.pinned_to)} it pinned them to"
    ),
    could_not_read=lambda service: (
        f"could not read which card [{service}] is held to now"
    ),
    could_not_write=lambda record: (
        f"[{record.service}] could not be held to [{record.pinned_to}]"
    )
)


def _a_pin_to_a_card() -> MarkedKind[AcceleratorPinUndo, AcceleratorPinRestored, str | None]:
    """The pin to a card, as `marked_change` is told of it: the mark is on the
    Deployment."""
    return MarkedKind(
        marked=MarkedObject.DEPLOYMENT,
        logger=logger,
        refusal=AcceleratorPinRefused,
        found_made=Made[AcceleratorPinUndo],
        found_not_made=NotMade[AcceleratorPinUndo],
        words=_WORDS,
        kept=_TheCard(),
        decides=_WhatAPinDecides()
    )


def _refusing_the_plan(said: str, error: DeploymentPlatformError) -> AcceleratorPinRefused:
    """A plan's refusal: a read that failed, with nothing changed before it."""
    return AcceleratorPinRefused(a_platform_refusal(said, error, asked_to_change=False,
                                                    left_behind=None))


def plan_accelerator_pin(service: str,
                         accelerator: str,
                         platform: ArgoCdServer,
                         deployed_as: DeployedAsOf) -> Planned[AcceleratorPinUndo]:
    """The pin of `service`'s pods to `accelerator` to make, worked out and
    dated - and nothing changed.

    Dated by the platform's clock, read before anything it dates. A deployment
    already held to the card raises here, before a claim is written for it.
    """
    try:
        since = platform.now(service)
        was_pinned_to = platform.accelerator_pin_of(service)
    except DeploymentPlatformError as error:
        raise _refusing_the_plan(
            f"could not read which card [{service}] is held to: "
            f"{said_in_its_words(error)}", error
        ) from error

    if not may_ask_for_the_card(accelerator, found=was_pinned_to):
        raise AlreadyPinned(
            an_exhausted_action(
                f"[{service}] is already held to [{accelerator}], so there "
                f"is nothing here for a pin to move"
            )
        )

    try:
        was_reconciling_itself = platform.is_syncing_itself(service)
    except DeploymentPlatformError as error:
        raise _refusing_the_plan(
            f"could not read whether [{service}] syncs itself: "
            f"{said_in_its_words(error)}", error
        ) from error

    return Planned(
        descriptor=AcceleratorPinUndo(
            service=service,
            deployed_as=called_there(service, deployed_as),
            was_pinned_to=was_pinned_to,
            pinned_to=accelerator,
            was_reconciling_itself=was_reconciling_itself
        ),
        since=since
    )


class AcceleratorPinsOnArgoCd:
    """The port's `accelerator_pins` on one Argo CD server: the plan worked out here, and
    the rest what `MarkedChange` answers of every change that carries a mark.
    `deployed_as` says what the server calls each service, for the record of a pin."""

    def __init__(self, server: ArgoCdServer, deployed_as: DeployedAsOf) -> None:
        self._server = server
        self._deployed_as = deployed_as
        self._change = MarkedChange(_a_pin_to_a_card(), server)

    def plan(self, asked: OnAServicesCard, /) -> Planned[AcceleratorPinUndo]:
        return plan_accelerator_pin(asked.service, asked.accelerator, self._server,
                                    self._deployed_as)

    def make(self, planned: Planned[AcceleratorPinUndo], mark: Mark, /) -> AcceleratorPinUndo:
        """Holds the Deployment's pods to the card of `planned` (`MarkedChange.make`). A
        selector somebody took off since is somebody's change as much as one somebody
        moved."""
        return self._change.make(planned, mark)

    def was_made(self,
                 planned: Planned[AcceleratorPinUndo],
                 action_id: str,
                 /) -> Made[AcceleratorPinUndo] | NotMade[AcceleratorPinUndo]:
        return self._change.was_made(planned, action_id)

    def still_argus_s(self, record: AcceleratorPinUndo, action_id: str, /) -> ChangeFound:
        return self._change.still_argus_s(record, action_id)

    def put_back(self, record: AcceleratorPinUndo, mark: Mark, /) -> AcceleratorPinRestored:
        """Puts the pods back where Argus found them and resumes the sync, where both
        are still Argus's (`MarkedChange.put_back`). Where there was no pin, that is
        taking this one off."""
        return self._change.put_back(record, mark)
