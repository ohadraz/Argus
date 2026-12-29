"""What a payment provider took, as Argus needs it: the port, in Argus's own words.

One charge, the listing of them, and the failure to read it. What a window's
charges come to is worked out above this (`takings`), and never asked of a
provider.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from pydantic import BaseModel


class RevenueSourceUnavailable(Exception):
    """The payment provider gave no answer, whatever the reason.

    A refusal is among its causes - no credential held, or one the provider turns
    away - beside a provider nothing reaches and an answer that cannot be read. So
    it never says that asking again would fare better, and no loop may wait it
    out.

    Raised by whatever fetches the listing, which is where a vendor's failures
    are known by their own names. Everything above the fetch answers in this
    vocabulary instead, so a provider's SDK stops at the one function that
    imports it.

    An exception rather than an empty listing, because the whole purpose of
    this port is that "nothing was taken" and "nobody could say" are different
    answers - and an empty listing already means the first.
    """


class Charge(BaseModel):
    """One charge, in Argus's own terms rather than a provider's.

    Whether the money arrived is a fact, not a status string: `succeeded` is
    false for a charge that failed and for one still pending alike, because
    neither is money the shop has. Amounts are money - major units - rather
    than the minor units a provider counts in, and `refunded` is what went
    back off this charge.

    An object rather than the mapping a provider answers with, so that a field
    a listing failed to report is refused where the listing is read, not found
    missing three modules later by whatever was about to add it up.
    """

    succeeded: bool
    currency: str
    amount: Decimal
    refunded: Decimal = Decimal(0)


class RevenueSource(Protocol):
    """Every charge recorded between two instants.

    Whatever reads a provider satisfies this, and does so in Argus's vocabulary -
    no vendor's object, and no mapping of its field names, reaches anything above
    the adapter that built it.

    Asked for one service's charges, by the name its alerts call it. Where the
    provider tells one service's from another's, another's are left out. Where it
    does not, every charge is the one service's.

    Raises `RevenueSourceUnavailable` where the provider could not be read, at the call or
    while the listing is drawn: an adapter may fetch it a page at a time. And where it
    tells services apart and money that arrived is nobody's to say whose: left out, it
    would make the takings too small, and counted, too large.
    """

    def __call__(self,
                 service: str,
                 started_at: datetime,
                 ended_at: datetime,
                 /) -> Iterable[Charge]: ...
