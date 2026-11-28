"""The payment provider, held in memory: a double of the port, for suites.

A second adapter of `revenue_source`'s port, and never one a process runs: a
charge read from memory would have Argus cost an incident against takings
nobody took, so it lives where nothing that ships can install it. It is held to
the port by the port's own suite, which runs it beside the vendor's adapter
over one seed and asks both the same questions.

`RevenueState` is the seed - every charge the provider recorded, as a
`HeldCharge` - and `InMemoryRevenue` answers the port from it.
"""

from __future__ import annotations

from revenue_source_double.in_memory import InMemoryRevenue
from revenue_source_double.state import HeldCharge, RevenueState

__all__ = [
    "HeldCharge",
    "InMemoryRevenue",
    "RevenueState"
]
