"""What one unit of money is worth in another, on the day it was published.

The front door is the port, `PublishedRatesRead`; the adapter, `frankfurter`, is
imported by a process's root by its own name, as every adapter is. What a table
*is* - `PublishedRates`, and the `RatesUnavailable` that stands for having none
- lives in `core.models.rates`, because the repository that holds a table and
the walk that chooses between a held one and a fresh one both name it, and
neither should install an HTTP client to say so.
"""

from __future__ import annotations

from exchange_rate_source.rates import PublishedRatesRead

__all__ = ["PublishedRatesRead"]
