"""What an embedder answers before anybody asks it anything.

The seed the double is built from: the width every vector it answers has, and
the vectors it holds for the texts a suite wants to rank by. A model holds no
seed - it answers every text from its weights - so only the double is built
from one. Every value is frozen and every collection a tuple, so a seed is the
same seed however many embedders are built from it.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class HeldVector:
    """One text, and the vector the double answers it with."""

    text: str
    vector: tuple[float, ...]


@dataclass(frozen=True)
class EmbedderState:
    """The width of every vector, and the vectors held for particular texts.

    A text it holds is answered with its vector; any other with one derived from
    the text alone, so a suite seeds the vectors whose nearness it asserts on and
    leaves every other text to the double.
    """

    width: int
    held: tuple[HeldVector, ...] = ()
