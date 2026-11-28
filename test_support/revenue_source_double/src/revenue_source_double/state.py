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
    spelled as Argus spells one."""

    at: datetime
    succeeded: bool
    currency: str
    amount: Decimal
    refunded: Decimal = Decimal(0)


@dataclass(frozen=True)
class RevenueState:
    """Every charge the provider recorded, in the order it recorded them."""

    charges: tuple[HeldCharge, ...]
