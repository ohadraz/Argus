"""What a vector store holds before anybody asks it anything.

The seed both adapters in the port's suite are built from: the double reads it
directly, and the suite writes it into the Qdrant it runs beside. Every value is
frozen and every sequence of points or figures a tuple; a payload is a mapping,
which a store keeps as the JSON it is rather than by reference, so a seed is the
same seed whoever holds it and however many stores are built from it.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.vector_store import Payload


@dataclass(frozen=True)
class HeldPoint:
    """One point the store keeps: its id, its vector and what it carries."""

    id: str
    vector: tuple[float, ...]
    payload: Payload


@dataclass(frozen=True)
class VectorStoreState:
    """The collection's width and the points it keeps.

    A width of `None` is a collection never made ready: it holds nothing,
    finds nothing, and takes the width of whatever is first made ready in it.
    """

    width: int | None
    points: tuple[HeldPoint, ...] = ()
