"""The rate source, held in memory: a double of the port, for suites.

A second adapter of `exchange_rate_source`'s port, and never one a process runs:
a rate read from memory would have Argus convert an incident's cost at a figure
nobody published, so it lives where nothing that ships can install it. It is
held to the port by the port's own suite, which runs it beside the vendor's
adapter over one seed and asks both the same questions.

`RatesState` is the seed - the day the source last published, and one
`HeldTable` per base it quotes - and `InMemoryRates` answers the port from it.
"""

from __future__ import annotations

from exchange_rate_source_double.in_memory import InMemoryRates
from exchange_rate_source_double.state import HeldRate, HeldTable, RatesState

__all__ = [
    "HeldRate",
    "HeldTable",
    "InMemoryRates",
    "RatesState"
]
