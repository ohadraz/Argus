"""The vector store's reading side: what the worker recalls from, and what the read
tier searches passages in.

Its writing side is `apps.adapters.vector_index`, a module of its own because
neither process may reach one that can write to the store. The two name one
vendor: what one side writes, the other has to find.
"""

from __future__ import annotations

from contextlib import AbstractContextManager

from core.vector_store import VectorSearch
from vector_store_qdrant import QdrantSettings as VectorStoreSettings
from vector_store_qdrant import SearchOpenedOnFirstUse, the_search_at

__all__ = [
    "VectorStoreSettings",
    "a_search_opened_on_first_use",
    "the_search_of"
]


def the_search_of(settings: VectorStoreSettings,
                  *,
                  collection: str) -> AbstractContextManager[VectorSearch]:
    """A client onto the store, searching `collection`, for as long as the block
    runs."""
    return the_search_at(settings.qdrant_url, collection)


def a_search_opened_on_first_use(settings: VectorStoreSettings,
                                 *,
                                 collection: str) -> VectorSearch:
    """A search of `collection` that reaches the store at the first question and not
    before, for a process that may never ask one. Held as long as the process
    runs."""
    return SearchOpenedOnFirstUse(settings.qdrant_url, collection)
