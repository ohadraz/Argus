"""The vector store's one adapter, named for the vendor that answers today.

Two modules, split where the ports are split, and the settings both are built
from. `searching` answers `VectorSearch` and is the only part of this package
the worker may reach; `indexing` answers `VectorIndex` and is built only for the
processes that fill a corpus; `settings` is where the store is, which each root
reads. The layering guard holds the split: recall's read is the one way a walk
reaches the vendor's client, and the writing side is a module no walk may import.

Offered here are the reading side and the settings (`QdrantSettings`). The
writing side is imported by module path, by the one module that builds it for the
deliverer and the index (`apps.adapters.vector_index`), so naming this package
never reaches it.
"""

from __future__ import annotations

from vector_store_qdrant.searching import QdrantSearch, SearchOpenedOnFirstUse, the_search_at
from vector_store_qdrant.settings import QdrantSettings

__all__ = [
    "QdrantSearch",
    "QdrantSettings",
    "SearchOpenedOnFirstUse",
    "the_search_at"
]
