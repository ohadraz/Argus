"""What a rate source holds before anybody asks it anything.

The seed both adapters in the port's suite are built from: the double reads it
directly, and the suite's Frankfurter stand-in serves it in Frankfurter's own
shapes. Every value is frozen and every collection a tuple, so a seed is the
same seed whoever holds it and however many sources are built from it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class HeldRate:
    """How many units of `currency` one unit of the table's base buys."""

    currency: str
    per_unit: Decimal


@dataclass(frozen=True)
class HeldTable:
    """Every rate the source quotes against one base, the base itself not
    among them."""

    base: str
    rates: tuple[HeldRate, ...]


@dataclass(frozen=True)
class RatesState:
    """The day the source last published, and each base it quotes on it.

    Currencies are spelled as Argus spells them, lower case; the source's own
    spelling is its adapter's to translate.
    """

    published_on: date
    tables: tuple[HeldTable, ...]
