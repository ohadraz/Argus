"""What the shop took over a window, as the payment provider reports it.

Revenue is what was taken *and kept*: charges that succeeded, less what was
refunded. A refund issued while the shop was failing is part of what the
failure cost, and a charge that failed was never revenue at all.

Answered per currency, because a payment provider holds no cross-currency
total and inventing one here would hide the rate it rested on from the
document that has to disclose it.
"""

from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel

from revenue_source.port import Charge, RevenueSource, RevenueSourceUnavailable

logger = logging.getLogger(__name__)


class Takings(BaseModel):
    """What was taken over a window, per currency.

    A mapping rather than an amount, because a shop paid in two currencies has
    two amounts and no total. Empty means nothing was taken - a quiet window,
    which is a fact - and is not the same as the source being unreadable,
    which is `None` from the call that would have produced this.
    """

    amounts: dict[str, Decimal]


def taken_between(service: str,
                  started_at: datetime,
                  ended_at: datetime,
                  charges: RevenueSource) -> Takings | None:
    """What `service` took between two instants, per currency.

    `None` where the provider could not be read at all, or could not say whose some
    of the money is. That distinction is the port's whole purpose: a payment
    provider that is down must not become a postmortem reporting that the incident
    cost nothing.
    """
    taken: dict[str, Decimal] = {}

    # Folded as it arrives rather than collected first. What a listing costs to
    # hold is the window's size, and the window here is the incident's - a busy
    # shop's whole week of takings, to produce this handful of sums. The order
    # it arrives in does not matter, because every charge in the window is
    # summed: this is the consumer that lets the listing state its order rather
    # than guarantee one. The fold is inside the try because a drawn listing
    # fails where it is drawn: the provider going unreadable half way through
    # arrives here, not at the call above it. A part-summed window is still no
    # answer, so it leaves as `None` however far it got.
    #
    # **Do not wrap this in `list(...)`.** It reads as harmless and no test can
    # catch it: what it costs is peak memory, and this function exposes only a
    # total, so collecting the listing first and folding it as it arrives are
    # indistinguishable through the public API. The adapter's own laziness is
    # tested; this half is held by nothing but this comment, and undoing it
    # puts a week of a shop's charges back in memory with every suite green.
    try:
        for charge in charges(service, started_at, ended_at):
            add_to_the_takings(taken, charge)
    except RevenueSourceUnavailable:
        logger.warning("revenue provider unreadable", exc_info=True)
        return None

    return Takings(amounts=taken)


def add_to_the_takings(taken: dict[str, Decimal], charge: Charge) -> None:
    """Adds what the shop kept of `charge` to `taken`, under its currency: its amount
    less what was refunded, and nothing where the money never arrived."""
    if not charge.succeeded:
        return

    kept = charge.amount - charge.refunded
    taken[charge.currency] = taken.get(charge.currency, Decimal(0)) + kept
