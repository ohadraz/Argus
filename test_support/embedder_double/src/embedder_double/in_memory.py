"""The embedder's port, answered from memory.

Built from an `EmbedderState`. Everything it says is what the port promises and
the port's suite pins over both adapters: one vector per passage, in the order
given, each the vector that text has alone; every vector one width and of some
length; the same text the same vector, from any embedder built alike; an empty
batch nothing; and a text of no characters, or of spaces alone, a vector like
any other. A question has the vector it would have as a passage, as with a model
that tells the two apart by nothing.

What it was asked is kept, one batch of passages per call and every question, in the
order they came, because the suites of the port's callers assert on what was embedded,
as what, and how often.
"""

from __future__ import annotations

from hashlib import sha256
from typing import Final

from embedder_double.state import EmbedderState

# How many figures one digest yields: 32 bytes, four to a figure.
_FIGURES_PER_DIGEST: Final = 8
_BYTES_PER_FIGURE: Final = 4

# Half the range of a four-byte figure, which centres it on zero.
_HALF_RANGE: Final = 2 ** 31


class InMemoryEmbedder:
    """An embedder held in memory: `core.embedding.Embedder`.

    Refuses, as it is built, a seed no model could answer from: a width below
    one, a text held twice, a held vector of any width but the seed's, and a
    held vector of no length - which is near nothing, and no model answers a
    text with one.
    """

    def __init__(self, state: EmbedderState) -> None:
        if state.width < 1:
            raise ValueError(f"a width of [{state.width}] holds no figure")

        texts = [held.text for held in state.held]

        if len(set(texts)) != len(texts):
            raise ValueError(f"a text is held twice among {texts}")

        for held in state.held:
            if len(held.vector) != state.width:
                raise ValueError(
                    f"[{held.text}] is held [{len(held.vector)}] wide by an embedder "
                    f"[{state.width}] wide"
                )

            if not any(held.vector):
                raise ValueError(f"[{held.text}] is held a vector of no length")

        self._width = state.width
        self._held = {held.text: held.vector for held in state.held}
        self._asked: list[tuple[str, ...]] = []
        self._questions: list[str] = []

    def passages(self, texts: list[str], /) -> list[list[float]]:
        """One vector per text, in the order they were given."""
        self._asked.append(tuple(texts))

        return [list(self._vector_of(text)) for text in texts]

    def question(self, text: str, /) -> list[float]:
        """The vector of one question."""
        self._questions.append(text)

        return list(self._vector_of(text))

    @property
    def asked(self) -> tuple[tuple[str, ...], ...]:
        """Every batch of passages it was asked to embed, in the order it was asked -
        an empty one among them."""
        return tuple(self._asked)

    @property
    def questions(self) -> tuple[str, ...]:
        """Every question it was asked to embed, in the order it was asked."""
        return tuple(self._questions)

    def _vector_of(self, text: str) -> tuple[float, ...]:
        held = self._held.get(text)

        return held if held is not None else _derived(text, self._width)


def _derived(text: str, width: int) -> tuple[float, ...]:
    """A vector `width` wide that depends on `text` alone.

    Each figure is four bytes of a digest of the text, centred on zero and kept
    off it by half a step, so no figure is nought and no vector is of no length -
    the empty text's included.
    """
    figures: list[float] = []
    block = 0

    while len(figures) < width:
        digest = sha256(block.to_bytes(_BYTES_PER_FIGURE) + text.encode()).digest()

        for start in range(0, _FIGURES_PER_DIGEST * _BYTES_PER_FIGURE, _BYTES_PER_FIGURE):
            raw = int.from_bytes(digest[start:start + _BYTES_PER_FIGURE])
            figures.append((raw + 0.5) / _HALF_RANGE - 1)

        block += 1

    return tuple(figures[:width])
