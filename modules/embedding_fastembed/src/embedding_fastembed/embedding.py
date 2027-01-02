"""The embedder behind the kernel's `Embedder` port: a fastembed model run in
this process.

It runs here. No key, no network, no bill - and those are the reasons it was
chosen, which is worth saying plainly because retrieval quality is not among
them. What it buys instead is that embedding costs nothing, that an incident
never waits on a vendor, and that nothing external has to be stood in for
before a suite can run.

Which model it is, is the caller's to say. The adapter holds no opinion about
which corpus wants which weights, and a benchmark blaming the model needs each
caller free to name a different one. It is built in `apps` alone, once for every
process that embeds, and handed on as the port.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from core import said_in_its_words
from core.embedding import Embedder, Fits

from embedding_fastembed.failures import ModelNotFetched
from embedding_fastembed.loading import LoadedOnce
from embedding_fastembed.marks import the_marks_of

if TYPE_CHECKING:
    from fastembed import TextEmbedding

# Where fastembed keeps the tokeniser on the model it wraps - not documented,
# so named once, here - and the key `tokenizers` documents the bound under.
_TOKENIZER_ATTRIBUTE: Final = "tokenizer"
_MAX_LENGTH_KEY: Final = "max_length"


def _loaded(model_name: str) -> TextEmbedding:
    """The model, its weights read into this process.

    Imported here because a process that only ever injects an embedder - which
    is most of them, and every unit test - should not pay to import an ONNX
    runtime it will not reach.
    """
    from fastembed import TextEmbedding

    return TextEmbedding(model_name=model_name)


# The one model this process loads, on first use.
_the_model: Final = LoadedOnce(_loaded)


def _fetch(model_name: str) -> None:
    """Puts the model's files on this disk, where they are not there already."""
    from fastembed import TextEmbedding

    TextEmbedding(model_name=model_name, lazy_load=True)


def load(model_name: str, *, fetch: Callable[[str], None] = _fetch) -> None:
    """Has the model ready, so that no text embedded afterwards waits for it or
    fails of it.

    For a process that embeds in a loop: left to the first text, a download that
    fails would be a failure of the loop's work, and a wrong name one found out
    only there.

    Raises `ValueError` for a name the library knows no model by, before anything
    is downloaded, and `ModelNotFetched` where the download failed. Any failure
    of it: with the name known to be right, what is left is the network, the
    host that serves the model, or this disk, and the library says those in as
    many classes as the clients it downloads through. A model that is on the disk
    and will not run is neither, and is raised as it came.
    """
    from fastembed import TextEmbedding

    known = {str(model["model"]).casefold() for model in TextEmbedding.list_supported_models()}

    if model_name.casefold() not in known:
        raise ValueError(f"no embedding model is named [{model_name}]")

    try:
        fetch(model_name)
    except Exception as error:
        raise ModelNotFetched(
            f"could not download the embedding model [{model_name}]: {said_in_its_words(error)}"
        ) from error

    _the_model(model_name)


def an_embedder(model_name: str) -> Embedder:
    """The real embedder, as the port everything above is written against.

    The name is required rather than defaulted, because the adapter does not
    know which corpus is being embedded and each has a setting of its own. A
    root reads its own and passes it here.
    """
    return _Embedding(model_name)


@dataclass(frozen=True)
class _Embedding:
    """The port over the model named, each text handed to it with what the model has
    before a text of its side (`the_marks_of`)."""

    model_name: str

    def passages(self, texts: list[str], /) -> list[list[float]]:
        """One vector per text, in the order they were given.

        The order is the contract. What comes back is paired with what went in
        by position and nothing else, so a model that reordered or dropped one
        would hand every text its neighbour's meaning - which is why the pairing
        is zipped strictly where it happens.
        """
        mark = the_marks_of(self.model_name).passage
        marked = [f"{mark}{text}" for text in texts]

        return [vector.tolist() for vector in _the_model(self.model_name).passage_embed(marked)]

    def question(self, text: str, /) -> list[float]:
        """The vector of one question."""
        mark = the_marks_of(self.model_name).question
        answered, = _the_model(self.model_name).query_embed([f"{mark}{text}"])
        vector: list[float] = answered.tolist()

        return vector


def a_fit_check(model_name: str) -> Fits:
    """Whether each text fits whole in the window `model_name` reads, as the
    port everything above is written against.

    The same cached model the embedder of that name runs, so the window and
    the vectors cannot come from two models.
    """

    def fits(texts: list[str], /) -> list[bool]:
        """One answer per text, in the order they were given.

        Counted one text at a time: `token_count` answers the sum over what
        it is handed. It counts through the tokeniser the model embeds with -
        the one that truncates - so it never says more than the window; a
        text it counts at the window's full length may have been cut, and only
        one counted below it is known whole. The count includes the markers
        the tokeniser adds around a text, as the embedding does, and whatever the
        model has before a passage, so the two compare like for like.
        """
        model = _the_model(model_name)
        mark = the_marks_of(model_name).passage
        counts = [model.token_count(f"{mark}{text}") for text in texts]

        if not counts:
            return []

        window = _the_window_of(model)

        return [count < window for count in counts]

    return fits


def _the_window_of(model: TextEmbedding) -> int:
    """How many tokens the model reads, as its tokeniser truncates to.

    `Tokenizer.truncation` is the `tokenizers` library's documented account of
    that bound; where fastembed keeps its tokeniser (`model.tokenizer`, on the
    model it wraps) is not documented, and is loaded by the first count - so
    this is asked after one. A model with no tokeniser there is refused rather
    than guessed at: a window read off nothing would cut every passage to a
    length no model reads by.
    """
    tokenizer = getattr(model.model, _TOKENIZER_ATTRIBUTE, None)
    truncation = tokenizer.truncation if tokenizer is not None else None

    if not truncation:
        raise ValueError(f"no tokeniser window is known for [{model.model_name}]")

    return int(truncation[_MAX_LENGTH_KEY])
