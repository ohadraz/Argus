"""What the shop took, read from the payment provider.

A port, `RevenueSource`, and the adapter behind it. It answers one question -
what was taken between two instants - and answers it in the currencies the
provider was paid in. `postmortem_sources` answers `incident_cost`'s `Revenue`
over it.

The provider is reached through its own SDK rather than a hand-built request,
aimed by configuration at whichever host is to answer: the arrangement the
Anthropic adapter has with its double, and for the same reason - an adapter
exercised only against a fake written by the same hand proves the fake.
"""

from revenue_source.port import (
    Charge,
    RevenueSource,
    RevenueSourceUnavailable,
)
from revenue_source.takings import (
    Takings,
    add_to_the_takings,
    taken_between,
)

__all__ = [
    "Charge",
    "RevenueSource",
    "RevenueSourceUnavailable",
    "Takings",
    "add_to_the_takings",
    "taken_between"
]
