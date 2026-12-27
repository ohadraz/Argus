"""What a job title is worth, in Argus's own terms.

The port, a band and the failure to read one. No vendor's field names, no wire
shapes, nothing that changes when the HR system does - a title, three figures and a
currency are what the rest of Argus asks about, and they are all that lives
here.

Translating some vendor's document into these is an adapter's work, and the
adapter is the only thing that ever knows which vendor it was.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Protocol

from pydantic import BaseModel


class PayBandSourceUnavailable(Exception):
    """The HR source gave no answer, whatever the reason.

    A refusal is among its causes - no credential held, or one the source turns
    away - beside a source nothing reaches and an answer that cannot be read. So
    it never says that asking again would fare better, and no loop may wait it
    out.

    Raised by the adapter, which is where a vendor's failures are known by
    their own names. Everything above answers in this vocabulary instead, so
    the vendor's client stops at the module that imports it.

    An exception rather than an empty mapping, because "no bands are
    configured" and "nobody could say" are different answers, and only the
    first is a fact about the organisation.
    """


class PayBand(BaseModel):
    """What one compensation level pays a year.

    Three figures rather than one: a band is a range, and a midpoint published
    alone claims a precision the source does not have. The currency travels
    with them because a figure without one is not a figure.

    `Decimal`, because these are money and they are added up.
    """

    minimum: Decimal
    midpoint: Decimal
    maximum: Decimal
    currency: str


# What every adapter here answers: each job title the source prices, against
# the band of the level it sits on. A mapping rather than a lookup function,
# because the sources publish their whole structure at once and the caller
# prices several titles from one read.
type PayBandsByTitle = Mapping[str, PayBand]


class PayBandSource(Protocol):
    """Every band the HR source publishes, by the job title it prices.

    A caller holds an adapter already bound to where the source is and what it is
    asked with; which one is the process's root's to choose. Raises
    `PayBandSourceUnavailable` where the source could not be read.
    """

    def __call__(self) -> PayBandsByTitle: ...
