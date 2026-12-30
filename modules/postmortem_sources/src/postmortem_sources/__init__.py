"""What a postmortem asks of the world, answered (spec §7.6).

`the_real_sources` builds the Postmortem Writer's `Sources` from the ports each
provider is reached through - the money, who responded, the service's metrics
and the rule that paged - by `CostSettings`, the currency a cost is stated in
and the working year a salary is quoted against. A source that could not be read
answers that it could not, never that there was nothing.

Four of the ports are asked by the worker itself, with no tool server between, so what
they answer is filed in the replay log here (`Lookups`, and one wrapper for each:
`takings_filed`, `rates_filed`, `bands_filed`, `on_call_filed`).

Which vendor is behind each port is the worker's root's to choose, and only that
root builds this: a walk hands the Postmortem Writer an incident's id and asks
nothing here itself.
"""

from __future__ import annotations

from postmortem_sources.lookups import (
    Lookups,
    bands_filed,
    on_call_filed,
    rates_filed,
    takings_filed,
)
from postmortem_sources.sources import CostSettings, OnCallReads, the_real_sources

__all__ = [
    "CostSettings",
    "Lookups",
    "OnCallReads",
    "bands_filed",
    "on_call_filed",
    "rates_filed",
    "takings_filed",
    "the_real_sources"
]
