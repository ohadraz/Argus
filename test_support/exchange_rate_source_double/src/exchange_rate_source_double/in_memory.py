"""The rate source's port, answered from memory.

Built from a `RatesState`, and changed by nothing: the port only reads.
Everything it says is what the port promises and the port's suite pins over
both adapters - the table against the base asked, its currencies in lower case
and the day it was published, and `ExchangeRateSourceUnavailable` for a base it
does not quote and for a source nothing reaches.
"""

from __future__ import annotations

from exchange_rate_source import ExchangeRateSourceUnavailable
from incident_cost import PublishedRates

from exchange_rate_source_double.state import HeldTable, RatesState


class InMemoryRates:
    """A rate source held in memory, called as the port is: with a base.

    `unreachable` builds a source nothing reaches: every base is refused.

    Refuses, as it is built, a seed no source could publish: two tables for
    one base, a table quoting its own base or one currency twice, a rate that
    is not positive, and a currency not spelled as Argus spells one.
    """

    def __init__(self, state: RatesState, *, unreachable: bool = False) -> None:
        for table in state.tables:
            _refuse_what_no_source_publishes(table)

        bases = [table.base for table in state.tables]

        if len(set(bases)) != len(bases):
            raise ValueError(f"two tables quote one base among {bases}")

        self._published_on = state.published_on
        self._tables = {table.base: table for table in state.tables}
        self._unreachable = unreachable

    def __call__(self, base: str, /) -> PublishedRates:
        if self._unreachable:
            raise ExchangeRateSourceUnavailable("the rate source is not reachable")

        table = self._tables.get(base.lower())

        if table is None:
            raise ExchangeRateSourceUnavailable(f"the rate source quotes nothing against [{base}]")

        return PublishedRates(base=base.lower(),
                              on=self._published_on,
                              per_unit={rate.currency: rate.per_unit for rate in table.rates})


def _refuse_what_no_source_publishes(table: HeldTable) -> None:
    for currency in (table.base, *(rate.currency for rate in table.rates)):
        if currency != currency.lower():
            raise ValueError(f"[{currency}] is not spelled as Argus spells a currency")

    quoted = [rate.currency for rate in table.rates]

    if len(set(quoted)) != len(quoted):
        raise ValueError(f"the table against [{table.base}] quotes a currency twice among {quoted}")

    for rate in table.rates:
        if rate.currency == table.base:
            raise ValueError(f"the table against [{table.base}] quotes its own base")

        if rate.per_unit <= 0:
            raise ValueError(f"[{rate.currency}] is quoted at [{rate.per_unit}], not a rate")
