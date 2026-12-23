"""Download, at build time, the embedding models this image's process loads.

Run once while the image is built, so a demo neither waits on the download as
it starts nor fails to start offline. Which process embeds is not listed here:
an image whose extra installed `embedding_fastembed` embeds, and one without it
has nothing to download. Which models are the configured defaults, read from
the settings that declare them rather than written again here. A deployment that names another
model in its environment downloads that one when it first embeds, as a process
on the host does.
"""

from __future__ import annotations

from importlib import import_module
from importlib.util import find_spec
from typing import Final

# The settings that name a model an embedder of this workspace is built with,
# by the module that declares each and its class there.
_THE_EMBEDDING_MODEL_SETTINGS: Final = (
    ("repository_index.building", "IndexSettings", "repository_index_embedding_model"),
    ("incident_memory.settings", "IncidentMemorySettings", "incident_memory_embedding_model")
)


def main() -> None:
    """Load each configured default model once, which downloads it to fastembed's
    cache (`FASTEMBED_CACHE_PATH`, set by the image)."""
    if find_spec("embedding_fastembed") is None:
        return

    from fastembed import TextEmbedding

    # Each declaring module only where this image installed it: an image that
    # embeds for one corpus need not hold the other's package.
    models = {getattr(import_module(module), declared).model_fields[name].default
              for module, declared, name in _THE_EMBEDDING_MODEL_SETTINGS
              if find_spec(module.partition(".")[0]) is not None}
    for model in sorted(models):
        TextEmbedding(model_name=model)


if __name__ == "__main__":
    main()
