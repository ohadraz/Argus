"""Reading a day's rates, as a caller holds it.

The port: what every adapter here answers, in Argus's own values. What a table
*is* - `PublishedRates`, and the `RatesUnavailable` that stands for having none
- lives in `incident_cost`, because the repository that holds a table names it
too; what reading one is lives here, beside the adapters that read one.
"""

from __future__ import annotations

from collections.abc import Callable

from incident_cost import PublishedRates

# The most recent table the source has, quoted against the base it is handed,
# or `RatesUnavailable` where it could not be read. Which adapter answers is the
# process's root's to choose.
type PublishedRatesRead = Callable[[str], PublishedRates]
