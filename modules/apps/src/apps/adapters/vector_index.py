"""The vector store's writing side, for the two processes that fill a store: the
deliverer and the index's catch-up. No other root may import this, which an
import-linter contract holds.

Its reading side is `apps.adapters.vector_search`. The two name one vendor: what
one side writes, the other has to find.
"""

from __future__ import annotations

from contextlib import AbstractContextManager

from core.vector_store import VectorIndex
from vector_store_qdrant import QdrantSettings as VectorStoreSettings
from vector_store_qdrant.indexing import the_index_at

__all__ = [
    "VectorStoreSettings",
    "the_index_of"
]


def the_index_of(settings: VectorStoreSettings,
                 *,
                 collection: str) -> AbstractContextManager[VectorIndex]:
    """A client onto the store, filling `collection`, for as long as the block
    runs."""
    return the_index_at(settings.qdrant_url, collection)
