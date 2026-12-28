"""A level said as a person says it: to three figures, and never fewer than
its whole part has - or said exactly, where a figure must not be cut.

One rule in one place, because the postmortem's prose and its impact cards
each write the series a paging rule watches, and a level written two ways is
two figures to a reader comparing them. The unit a level is in is said around
these, by whoever knows one.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Final

# How many figures a level is written to, as a reader compares two.
_LEVEL_FIGURES: Final = 3

# A reading that is no number, as Prometheus writes one: its arithmetic is IEEE
# 754's, so 0 / 0 answers NaN and 3 / 0 answers +Inf.
_POSITIVE_INFINITY: Final = "+Inf"
_NEGATIVE_INFINITY: Final = "-Inf"
_NOT_A_NUMBER: Final = "NaN"


def said_as_a_level(level: float | Decimal) -> str:
    """A level to three figures, the way a reader compares two levels - and
    never fewer than its whole part has, since "1230" reads as an exact count.
    Never in exponent form. A reading that is no number is said as Prometheus
    writes it, since there are no figures to cut."""
    exact = level if isinstance(level, Decimal) else Decimal(str(level))

    if exact == 0:
        return "0"

    if not exact.is_finite():
        return said_exactly(exact)

    places = max(_LEVEL_FIGURES - exact.adjusted() - 1, 0)

    return said_exactly(exact.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def said_exactly(exact: Decimal) -> str:
    """Every digit it has: never in exponent form, and with no trailing zeros -
    and a reading that is no number as Prometheus writes it, never as
    `Infinity`."""
    if exact.is_nan():
        return _NOT_A_NUMBER

    if exact.is_infinite():
        return _POSITIVE_INFINITY if exact > 0 else _NEGATIVE_INFINITY

    return f"{exact.normalize():f}"
