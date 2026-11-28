"""The vector store's ports, answered from memory.

Built from a `VectorStoreState`, and changed by what the port writes. Everything
it says is what the ports promise and the port's suite pins over both adapters:
the nearest first, the conditions and the floor applied before the limit, a
condition on a list met by any one of its items, a point kept twice one point,
any form of a UUID one id and answered canonically, a payload kept as the JSON
it is, a vector of no length near nothing, a collection never made ready holding
nothing and forgetting quietly, a vector of another width refused, and every
question of a store nothing reaches unreachable - but keeping or forgetting
nothing, which asks nothing.

Nearness is cosine similarity, as the store's collections are made with.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from core.vector_store import (
    Condition,
    Equals,
    Held,
    Hit,
    Payload,
    StartsWithAnyOf,
    StoredVector,
    VectorQueryRefused,
    VectorStoreUnreachable,
)

from vector_store_double.state import VectorStoreState


@dataclass(frozen=True)
class _Kept:
    """A point as the store keeps it: its vector, and its payload as JSON text,
    so what is read back is the JSON it is and never shares a value with what
    was written or what was read before."""

    vector: tuple[float, ...]
    payload: str

    def read(self) -> Payload:
        loaded: Payload = json.loads(self.payload)

        return loaded


class InMemoryVectorIndex:
    """A vector store's collection held in memory: `VectorIndex`, and so
    `VectorSearch` too.

    `unreachable` builds a store nothing reaches: every question is refused.

    Refuses, as it is built, a seed no store could hold: points with no width,
    a vector of another width, two points under one id, and an id that is not a
    UUID written canonically - which is how a store answers one, so a seed
    written another way is not a store's.
    """

    def __init__(self, state: VectorStoreState, *, unreachable: bool = False) -> None:
        if state.points and state.width is None:
            raise ValueError("a collection holding points has a width")

        ids = [point.id for point in state.points]

        if len(set(ids)) != len(ids):
            raise ValueError(f"two points are held under one id among {ids}")

        for point in state.points:
            if _as_canonical(point.id) != point.id:
                raise ValueError(f"[{point.id}] is not a UUID written canonically")

        self._width = state.width
        self._points: dict[str, _Kept] = {}
        self._unreachable = unreachable

        for point in state.points:
            if len(point.vector) != self._width:
                raise ValueError(
                    f"a vector [{len(point.vector)}] wide in a collection [{self._width}] wide"
                )

            self._points[point.id] = _Kept(vector=point.vector, payload=json.dumps(point.payload))

    def nearest(self,
                vector: Sequence[float],
                /,
                *,
                limit: int,
                where: Sequence[Condition] = (),
                floor: float | None = None) -> list[Hit]:
        self._refuse_when_unreached()

        if self._width is None:
            return []

        self._refuse_another_width(vector)

        scored = [
            Hit(id=point_id, score=_cosine(vector, kept.vector), payload=kept.read())
            for point_id, kept in self._points.items()
            if _meets(kept.read(), where)
        ]

        return sorted(
            (hit for hit in scored if floor is None or hit.score >= floor),
            key=lambda hit: hit.score,
            reverse=True
        )[:limit]

    def ensure(self, *, width: int, indexed_field: str, matched_by_prefix: bool = False) -> None:
        """Makes the collection ready once. A collection already ready keeps the
        width it was made with, as the store keeps its collection's size."""
        self._refuse_when_unreached()

        if self._width is None:
            self._width = width

    def upsert(self, vectors: Sequence[StoredVector], /) -> None:
        if not vectors:
            return

        self._refuse_when_unreached()

        if self._width is None:
            raise VectorQueryRefused("a point is kept in a collection made ready for a width")

        for one in vectors:
            self._refuse_another_width(one.vector)

        kept = {
            self._canonical_or_refused(one.id): _Kept(vector=tuple(one.vector),
                                                      payload=json.dumps(one.payload))
            for one in vectors
        }

        self._points.update(kept)

    def delete(self, ids: Sequence[str], /) -> None:
        if not ids:
            return

        self._refuse_when_unreached()

        if self._width is None:
            return

        forgotten = [self._canonical_or_refused(one) for one in ids]

        for one in forgotten:
            self._points.pop(one, None)

    def held(self, where: Sequence[Condition], /, *, with_payload: bool) -> list[Held]:
        self._refuse_when_unreached()

        return [
            Held(id=point_id, payload=kept.read() if with_payload else {})
            for point_id, kept in self._points.items()
            if _meets(kept.read(), where)
        ]

    def _refuse_when_unreached(self) -> None:
        if self._unreachable:
            raise VectorStoreUnreachable("the store is not reachable")

    def _refuse_another_width(self, vector: Sequence[float]) -> None:
        if len(vector) != self._width:
            raise VectorQueryRefused(
                f"a vector [{len(vector)}] wide asked of a collection [{self._width}] wide"
            )

    @staticmethod
    def _canonical_or_refused(point_id: str) -> str:
        canonical = _as_canonical(point_id)

        if canonical is None:
            raise VectorQueryRefused(f"[{point_id}] is not a UUID")

        return canonical


def _as_canonical(point_id: str) -> str | None:
    """The UUID `point_id` names, written canonically, or `None` where it names
    none. Every form the store reads one in - hyphenated or not, upper case, in
    braces, as a URN - is read the same way here."""
    try:
        return str(UUID(point_id))
    except ValueError:
        return None


def _cosine(one: Sequence[float], other: Sequence[float]) -> float:
    """How near two vectors point, and nothing for a vector of no length - as
    the store scores one."""
    lengths = math.hypot(*one) * math.hypot(*other)

    if not lengths:
        return 0.0

    return math.fsum(a * b for a, b in zip(one, other, strict=True)) / lengths


def _meets(payload: Payload, where: Sequence[Condition]) -> bool:
    return all(_meets_one(payload, condition) for condition in where)


def _meets_one(payload: Payload, condition: Condition) -> bool:
    """Whether the field meets the condition - a list where any one of its
    items does."""
    held = payload.get(condition.field)
    items = held if isinstance(held, list) else [held]

    match condition:
        case Equals(value=value):
            return value in items
        case StartsWithAnyOf(prefixes=prefixes):
            return any(isinstance(item, str) and item.startswith(prefixes) for item in items)
