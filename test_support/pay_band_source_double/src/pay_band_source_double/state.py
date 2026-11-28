"""What an HR source holds before anybody asks it anything.

The seed both adapters in the port's suite are built from: the double reads it
directly, and the suite's BambooHR stand-in serves it in BambooHR's own shapes.
Every value is frozen and every collection a tuple, so a seed is the same seed
whoever holds it and however many sources are built from it.
"""

from __future__ import annotations

from dataclasses import dataclass

from pay_band_source import PayBand


@dataclass(frozen=True)
class HeldLevel:
    """One level the source prices: its band, and the titles that sit on it."""

    band: PayBand
    titles: tuple[str, ...]


@dataclass(frozen=True)
class PayBandsState:
    """Every level the source prices, in the order it lists them - which is the
    order a title listed on two of them is priced by."""

    levels: tuple[HeldLevel, ...]
