"""The fastembed adapter for the kernel's `Embedder` and `Fits` ports, built in
`apps` and by nothing else."""

from embedding_fastembed.embedding import a_fit_check, an_embedder, load
from embedding_fastembed.failures import ModelNotFetched

__all__ = [
    "ModelNotFetched",
    "a_fit_check",
    "an_embedder",
    "load"
]
