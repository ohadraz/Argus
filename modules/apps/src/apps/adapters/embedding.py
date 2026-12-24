"""What passages, records and questions are embedded with.

One adapter for the processes that write a vector and those that search with one:
a question's vector held against passages another embedder read finds the wrong
ones, and nothing fails. Which model it runs is Argus's own setting, one per
corpus, so there are no settings here.
"""

from __future__ import annotations

from core.embedding import Embedder, Fits
from embedding_fastembed import ModelNotFetched, a_fit_check, an_embedder, load

__all__ = [
    "ModelNotFetched",
    "load_the_model",
    "the_embedder_for",
    "the_fit_check_for"
]


def the_embedder_for(model: str) -> Embedder:
    """What turns text into `model`'s vectors. The model is loaded by the first
    text, so building this reaches nothing."""
    return an_embedder(model)


def load_the_model(model: str) -> None:
    """Has `model` ready before the first text, for a process that embeds in a
    loop. `ModelNotFetched` where it could not be downloaded, and a `ValueError`
    at once where no model has that name."""
    load(model)


def the_fit_check_for(model: str) -> Fits:
    """Whether a text fits whole in the window `model` reads - the model
    `the_embedder_for` that name embeds with, so the two cannot come from two."""
    return a_fit_check(model)
