"""A level said in its unit, where the rule's panel or its metric's name says
one: the number as `wording` says a level, and the unit around it.

Two units are percentages: a share of one, which is said moved two places so it
reads as the alert that pages on it reads, and a percentage already. Any other
is written after the number by its symbol; none is no unit, never a guess at
one.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Final

from evidence_contract import Unit
from wording import said_as_a_level, said_exactly

_PERCENT_SIGN: Final = "%"
_A_HUNDRED: Final = Decimal(100)

# How each unit that is not a percentage is written after a number, and a space.
_SYMBOLS: Final = {
    Unit.MILLISECONDS: "ms",
    Unit.SECONDS: "s",
    Unit.BYTES: "bytes"
}

# A level above the calm before it, where nobody can say how high it goes on
# its own: said one way by the brief and the page, since "no rise" is a claim
# and a figure of one reads as harm.
NOT_TOLD_APART: Final = "can't be told apart from its normal variation"


def said_as_a_share(rate: float) -> str:
    """A share of requests as the percentage it is, to one place - the error
    rate's own way, and a series that is the error rate's too, so one figure
    is never written two ways on one page."""
    exact = Decimal(str(rate))
    if not exact.is_finite():
        return f"{said_exactly(exact)}{_PERCENT_SIGN}"

    return f"{rate:.1%}"


def said_as_a_confidence(confidence: float) -> str:
    """A ranking's confidence to two places, as the postmortem's table says it
    - one form wherever a candidate's confidence is shown, so the dashboard
    and the document it links to never say one ranking two ways."""
    return f"{confidence:.2f}"


def level_said_in(level: float, unit: Unit | None) -> str:
    """A level to three figures, in its unit - a share of one as the
    percentage it is, scaled exactly before it is cut."""
    return _in(unit, level, said_as_a_level)


def level_given_in(level: float, unit: Unit | None) -> str:
    """A level as measured, in its unit: reformatted, never rounded - a share
    of one moves its point two places and loses no digit."""
    return _in(unit, level, said_exactly)


def _in(unit: Unit | None, level: float, as_a_number: Callable[[Decimal], str]) -> str:
    """`level` in its unit, the number written by `as_a_number`: a share of one is moved
    its two places before it is written, so that nothing cut is moved."""
    exact = Decimal(str(level))

    if unit is Unit.SHARE_OF_ONE:
        return f"{as_a_number(exact * _A_HUNDRED)}{_PERCENT_SIGN}"

    if unit is None:
        return as_a_number(exact)

    if unit is Unit.PERCENT:
        return f"{as_a_number(exact)}{_PERCENT_SIGN}"

    return f"{as_a_number(exact)} {_SYMBOLS[unit]}"
