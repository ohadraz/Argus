"""What one unit of money is worth in another, on the day it was published.

The front door is the port, `ExchangeRateSource`, and the failure it raises,
`ExchangeRateSourceUnavailable`; the adapter, `frankfurter`, is imported by a
process's root by its own name, as every adapter is. What a table *is* -
`PublishedRates` - lives in `incident_cost`, because the repository that holds a
table and the walk that chooses between a held one and a fresh one both name it,
and neither should install an HTTP client to say so.
"""

from __future__ import annotations

from exchange_rate_source.port import ExchangeRateSource, ExchangeRateSourceUnavailable

__all__ = ["ExchangeRateSource", "ExchangeRateSourceUnavailable"]
