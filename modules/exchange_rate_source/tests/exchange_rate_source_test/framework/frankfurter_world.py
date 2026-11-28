"""A Frankfurter, in-process, answering one `RatesState` in Frankfurter's shapes.

The port's suite runs the Frankfurter adapter against this through its `asking`
seam, beside the in-memory double built from the same seed; the wire suite
writes the provider's body through `a_published_table`. Every word of
Frankfurter's the adapter reads is imported from it, so the two cannot spell
one differently; the words it never reads are declared here, once.

How a seed is said: `/v1/latest?base=X` answers the table held for X - its
currencies and base upper case, as Frankfurter writes them, and an amount of
one - and a base no table is held for is a 404, as Frankfurter answers one.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Any, Final

import httpx2
from exchange_rate_source.frankfurter import (
    BASE,
    PUBLISHED_ON,
    RATES,
    THE_LATEST_RATES,
    Asking,
)
from exchange_rate_source_double import RatesState

# Words of Frankfurter's answer the adapter never reads. The response's base is
# a field of its own, apart from the query's `BASE`, though Frankfurter spells
# both alike.
AMOUNT: Final = "amount"
ANSWERED_BASE: Final = "base"

# What one table is quoted per: a unit of its base.
ONE_UNIT: Final = 1.0

NOT_FOUND: Final = 404


def a_published_table(base: str,
                      on: date,
                      rates: Mapping[str, Decimal]) -> dict[str, Any]:
    """One table as Frankfurter writes it: currencies upper case, an ISO day,
    the base echoed back, and each rate a JSON number."""
    return {
        AMOUNT: ONE_UNIT,
        ANSWERED_BASE: base.upper(),
        PUBLISHED_ON: on.isoformat(),
        RATES: {currency.upper(): float(rate) for currency, rate in rates.items()}
    }


def frankfurter_holding(state: RatesState) -> Asking:
    """An `asking` with `httpx2.get`'s shape, answered from the seed."""
    tables = {table.base: table for table in state.tables}

    def asking(url: str, *, params: Mapping[str, str], **dont_care: Any) -> httpx2.Response:
        request = httpx2.Request("GET", url, params=dict(params))
        table = tables.get(params[BASE].lower())

        if not url.endswith(THE_LATEST_RATES) or table is None:
            return httpx2.Response(NOT_FOUND, request=request)

        return httpx2.Response(
            200,
            request=request,
            json=a_published_table(table.base, state.published_on,
                                   {rate.currency: rate.per_unit for rate in table.rates})
        )

    return asking


def frankfurter_nothing_reaches() -> Asking:
    """An `asking` whose every request is refused at the connection."""
    def asking(url: str, **dont_care: Any) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=httpx2.Request("GET", url))

    return asking
