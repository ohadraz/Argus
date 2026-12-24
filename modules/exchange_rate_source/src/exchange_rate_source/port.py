"""Reading a day's rates, as a caller holds it.

The port: what every adapter here answers, in Argus's own values. What a table
*is* - `PublishedRates`, and the `RatesUnavailable` that stands for having none
- lives in `incident_cost`, because the repository that holds a table names it
too; what reading one is lives here, beside the adapters that read one.
"""

from __future__ import annotations

from typing import Protocol

from incident_cost import PublishedRates


class ExchangeRateSource(Protocol):
    """The most recent table the source has, quoted against `base`.

    Which adapter answers is the process's root's to choose. Raises
    `RatesUnavailable` where the table could not be read.
    """

    def __call__(self, base: str, /) -> PublishedRates: ...
