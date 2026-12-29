"""The payment provider's port, answered from memory.

Built from a `RevenueState`, and changed by nothing: the port only reads.
Everything it says is what the port promises and the port's suite pins over
both adapters - every charge created inside the window, both ends inclusive,
each as Argus's `Charge`, and `RevenueSourceUnavailable` for a provider
nothing reaches. Where the seed tells services apart, only the charges of the one
asked about, and `RevenueSourceUnavailable` over money that names no service. It
fails whole or not at all: a listing failing part way is a wire question, the
vendor adapter's alone.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from typing import Final

from revenue_source import Charge, RevenueSourceUnavailable

from revenue_source_double.state import HeldCharge, RevenueState

# Money to the minor unit: two decimal places, as every currency the shop is
# paid in has, and as a provider counting in minor units can record.
_A_MINOR_UNIT: Final = Decimal("0.01")


class InMemoryRevenue:
    """A payment provider held in memory, called as the port is: with a
    service and a window.

    `unreachable` builds a provider nothing reaches: every listing is refused.

    Refuses, as it is built, a seed no provider could record: a charge dated
    with no time zone or finer than the second a provider dates to, an amount
    or refund that is negative or finer than a minor unit, a refund larger than
    its charge or off a charge whose money never arrived, and a currency not
    spelled as Argus spells one.
    """

    def __init__(self, state: RevenueState, *, unreachable: bool = False) -> None:
        for charge in state.charges:
            _refuse_what_no_provider_records(charge)

        self._charges = state.charges
        self._told_apart = state.told_apart
        self._unreachable = unreachable

    def __call__(self,
                 service: str,
                 started_at: datetime,
                 ended_at: datetime,
                 /) -> Iterable[Charge]:
        """Every charge created in the window, its ends read to the second they
        fall in - as a provider dating charges to the second reads them - so a
        window starting inside a second includes the charges of that second."""
        if self._unreachable:
            raise RevenueSourceUnavailable("the payment provider is not reachable")

        from_second, to_second = _the_second_of(started_at), _the_second_of(ended_at)

        in_the_window = [charge for charge in self._charges
                         if from_second <= _the_second_of(charge.at) <= to_second]

        if self._told_apart and any(charge.succeeded and charge.service is None
                                    for charge in in_the_window):
            raise RevenueSourceUnavailable("a charge that arrived names no service")

        return [
            Charge(succeeded=charge.succeeded, currency=charge.currency,
                   amount=charge.amount, refunded=charge.refunded)
            for charge in in_the_window
            if not self._told_apart or charge.service == service
        ]


def _the_second_of(moment: datetime) -> int:
    return int(moment.timestamp())


def _refuse_what_no_provider_records(charge: HeldCharge) -> None:
    if charge.at.tzinfo is None or charge.at.microsecond:
        raise ValueError(f"[{charge.at}] is not a moment a provider dates a charge to")

    for figure in (charge.amount, charge.refunded):
        if figure < 0 or figure != figure.quantize(_A_MINOR_UNIT):
            raise ValueError(f"[{figure}] is not an amount a provider records")

    if charge.refunded > charge.amount:
        raise ValueError(f"[{charge.refunded}] refunded off a charge for [{charge.amount}]")

    if charge.refunded and not charge.succeeded:
        raise ValueError(f"[{charge.refunded}] refunded off a charge whose money never arrived")

    if charge.currency != charge.currency.lower():
        raise ValueError(f"[{charge.currency}] is not spelled as Argus spells a currency")
