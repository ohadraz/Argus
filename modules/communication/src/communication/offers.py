"""What an event does to the offers a chat thread holds.

A fact about the thread, not about the account. The page, the write-up and a
model reading the story say a line the same way whether a chat holds a button
for it or not, so the narration says none of this: the relay works it out from
the event, here, and hands it to the destination beside the line.

Two kinds of offer, retired differently. An offer to resolve stands until the
incident can no longer be resolved, which `mitigated` does not decide - a
person who finishes the job resolves it from there. An offer to withdraw goes
at every ending, since there is no work left to take over once Argus has
stopped. An expiry takes both: the walk carried on without an answer to either,
and the incident can still end either way, by a person writing again or from
anywhere else - only the buttons already posted are done with.
"""

from __future__ import annotations

from typing import Final

from core.models import (
    CHAT_RESOLUTION_OFFER,
    CHAT_WITHDRAWAL_OFFER,
    IncidentStatus,
    Reference,
)
from incident_events import (
    IncidentEvent,
    OfferExpired,
    ResolutionOffered,
    StatusChanged,
    WithdrawalOffered,
)
from pydantic import BaseModel

# Both kinds of offer a thread can hold, as the incident's references name them.
_EVERY_OFFER: Final = frozenset({CHAT_RESOLUTION_OFFER, CHAT_WITHDRAWAL_OFFER})


class OfferFacts(BaseModel):
    """What one event posts in a thread and what it takes away.

    `asks_to_confirm` is the message a person wrote that the event asks them to
    confirm, where it asks - a reference rather than words, because a
    destination that can carry a button makes one of it, and the button has to
    name the one message whose writer may press it; one that cannot simply says
    the line. `offers_to_end_as` is how the incident ends if that person
    presses, which is how a destination knows what to write on the button and
    which endings take it away again.

    `retires` is which kinds of offer the event leaves with nothing to answer,
    named as the incident's references name an offer of that kind - so a
    destination finds the buttons to take away by the name it remembered them
    under.
    """

    asks_to_confirm: Reference | None = None
    offers_to_end_as: IncidentStatus | None = None
    retires: frozenset[str] = frozenset()


def nothing_offered() -> OfferFacts:
    """An event that posts no offer and takes none away - most of them, and
    every line said for a reason other than an event of its own."""
    return OfferFacts()


def the_offers_in(event: IncidentEvent) -> OfferFacts:
    """What `event` does to the incident's offers, worked out from the event
    alone."""
    match event:
        case ResolutionOffered():
            return OfferFacts(asks_to_confirm=event.message,
                              offers_to_end_as=IncidentStatus.RESOLVED)
        case WithdrawalOffered():
            return OfferFacts(asks_to_confirm=event.message,
                              offers_to_end_as=IncidentStatus.WITHDRAWN)
        case OfferExpired():
            return OfferFacts(retires=_EVERY_OFFER)
        case StatusChanged():
            return OfferFacts(retires=_the_offers_an_ending_leaves_unanswerable(event.to_status))
        case _:
            return nothing_offered()


def _the_offers_an_ending_leaves_unanswerable(status: IncidentStatus) -> frozenset[str]:
    """Each kind of offer a move to `status` leaves impossible - a resolution's
    at `resolved`, `withdrawn` and `disproven`, a withdrawal's at those and at
    every other ending too, `mitigated` among them."""
    retired = set()

    if not status.accepts_resolution():
        retired.add(CHAT_RESOLUTION_OFFER)

    if not status.accepts_withdrawal():
        retired.add(CHAT_WITHDRAWAL_OFFER)

    return frozenset(retired)
