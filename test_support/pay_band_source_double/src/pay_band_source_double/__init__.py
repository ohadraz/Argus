"""The HR source, held in memory: a double of the port, for suites.

A second adapter of `pay_band_source`'s port, and never one a process runs: a
band read from memory would have Argus price a response at pay nobody set, so
it lives where nothing that ships can install it. It is held to the port by the
port's own suite, which runs it beside the vendor's adapter over one seed and
asks both the same questions.

`PayBandsState` is the seed - each level the source prices, as a `HeldLevel`:
its band and the titles on it, in the order the source lists them - and
`InMemoryPayBands` answers the port from it.
"""

from __future__ import annotations

from pay_band_source_double.in_memory import InMemoryPayBands
from pay_band_source_double.state import HeldLevel, PayBandsState

__all__ = [
    "HeldLevel",
    "InMemoryPayBands",
    "PayBandsState"
]
