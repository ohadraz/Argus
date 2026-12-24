"""Reading a day's rates, as a caller holds it.

The port: what every adapter here answers, in Argus's own values. What a table
*is* - `PublishedRates` - lives in `incident_cost`, because the repository that
holds a table names it too; what reading one is, and what it is to have read
none, lives here, beside the adapters that read one.
"""

from __future__ import annotations

from typing import Protocol

from incident_cost import PublishedRates


class ExchangeRateSourceUnavailable(Exception):
    """The rate source gave no table, whatever the reason.

    A refusal is among its causes - a base the source does not quote is one -
    beside a source nothing reaches and an answer that cannot be read. So it never
    says that asking again would fare better, and no loop may wait it out.

    Raised by the adapter, which is where a provider's own failures are known by
    their names. Everything above answers in this vocabulary instead, so an HTTP
    client stops at the module that imports it.

    An exception rather than an empty table, because an empty table would read
    as "every currency is worth nothing" - and a conversion at that rate is
    the kind of silent wrong figure this whole channel exists to avoid.
    """


class ExchangeRateSource(Protocol):
    """The most recent table the source has, quoted against `base`.

    Which adapter answers is the process's root's to choose. Raises
    `ExchangeRateSourceUnavailable` where the table could not be read.
    """

    def __call__(self, base: str, /) -> PublishedRates: ...
