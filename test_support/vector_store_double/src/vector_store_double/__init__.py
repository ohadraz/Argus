"""The vector store, held in memory: a double of the ports, for suites.

A second adapter of `core.vector_store`'s ports, and never one a process runs: a
passage or an earlier incident found in memory would have Argus answer from a
corpus nobody built, so it lives where nothing that ships can install it. It is
held to the ports by the port's own suite, which runs it beside the vendor's
adapter over one seed and asks both the same questions.

`VectorStoreState` is the seed - the collection's width and the points it keeps,
as `HeldPoint`s - and `InMemoryVectorIndex` answers `VectorIndex`, and so
`VectorSearch`, from it.
"""

from __future__ import annotations

from vector_store_double.in_memory import InMemoryVectorIndex
from vector_store_double.state import HeldPoint, VectorStoreState

__all__ = [
    "HeldPoint",
    "InMemoryVectorIndex",
    "VectorStoreState"
]
