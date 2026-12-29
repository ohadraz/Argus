"""What a payment provider holds before anybody asks it anything.

The seed both adapters in the port's suite are built from: the double reads it
directly, and the suite's Stripe stand-in serves it in Stripe's own shapes.
Every value is frozen and every collection a tuple, so a seed is the same seed
whoever holds it and however many providers are built from it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True)
class HeldCharge:
    """One charge the provider recorded: when, whether the money arrived, and
    what it was for and had refunded off it, in major units of a currency
    spelled as Argus spells one. And which service took it, where it says."""

    at: datetime
    succeeded: bool
    currency: str
    amount: Decimal
    refunded: Decimal = Decimal(0)
    service: str | None = None


@dataclass(frozen=True)
class RevenueState:
    """Every charge the provider recorded, in the order it recorded them.

    `told_apart` is a provider asked for one service's: it leaves out the charges that
    name another, and cannot answer over one that arrived and names none. Without it,
    every charge is whichever service's it is asked about.
    """

    charges: tuple[HeldCharge, ...]
    told_apart: bool = False
