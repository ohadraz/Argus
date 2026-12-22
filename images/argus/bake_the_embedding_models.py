"""Download, at build time, the embedding models this image's process loads.

Run once while the image is built, so a demo neither waits on the download as
it starts nor fails to start offline. Which process embeds is not listed here:
an image whose extra installed `embedding_fastembed` embeds, and one without it
has nothing to download. Which models are the configured defaults, read from
`core.Settings` rather than written again here. A deployment that names another
model in its environment downloads that one when it first embeds, as a process
on the host does.
"""

from __future__ import annotations

from importlib.util import find_spec
from typing import Final

# The settings that name a model an embedder of this workspace is built with.
_THE_EMBEDDING_MODEL_SETTINGS: Final = (
    "repository_index_embedding_model",
    "incident_memory_embedding_model"
)


def main() -> None:
    """Load each configured default model once, which downloads it to fastembed's
    cache (`FASTEMBED_CACHE_PATH`, set by the image)."""
    if find_spec("embedding_fastembed") is None:
        return

    from core import Settings
    from fastembed import TextEmbedding

    models = {Settings.model_fields[name].default for name in _THE_EMBEDDING_MODEL_SETTINGS}
    for model in sorted(models):
        TextEmbedding(model_name=model)


if __name__ == "__main__":
    main()
