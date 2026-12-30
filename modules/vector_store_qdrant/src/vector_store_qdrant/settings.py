"""Where Qdrant answers, and nothing else."""

from __future__ import annotations

from core import AdapterSettings, AddressStr


class QdrantSettings(AdapterSettings):
    """Where the vector store is: one Qdrant, holding every corpus Argus keeps.

    The repository index and long-term memory are two collections in it, each
    named for what it holds by its own package's settings (`IndexSettings`,
    `IncidentMemorySettings`); which store holds them is this adapter's. Read
    by the root of each process that opens one.

    Localhost by default, which is the developer's compose file; the deployment
    names the service. Qdrant's HTTP port, not its gRPC one - nothing here asks
    for gRPC.
    """

    qdrant_url: AddressStr = "http://localhost:6333"
