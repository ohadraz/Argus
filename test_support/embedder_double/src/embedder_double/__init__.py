"""The embedder, held in memory: a double of the port, for suites.

A second adapter of `core.embedding.Embedder`, and never one a process runs: a
vector made in memory would have Argus index a passage, or file an attempt, by a
meaning no model gave it, so it lives where nothing that ships can install it.
It is held to the port by the port's own suite, which runs it beside the
fastembed adapter and asks both the same questions.

`EmbedderState` is the seed - the width every vector has and the vectors it
holds for the texts a suite ranks by, as `HeldVector`s - and `InMemoryEmbedder`
answers the port from it, keeping what it was asked.
"""

from __future__ import annotations

from embedder_double.in_memory import InMemoryEmbedder
from embedder_double.state import EmbedderState, HeldVector

__all__ = [
    "EmbedderState",
    "HeldVector",
    "InMemoryEmbedder"
]
