"""The seam text is turned into vectors through.

Here rather than in either module that uses one. The repository index embeds
passages of source and long-term memory embeds descriptions of incidents; the
two corpora have nothing to do with each other, and what they share is only this
- something that turns what is kept, and what is asked, into vectors that compare.
The embedding port is one of the few primitives every module that embeds needs, and
so the kernel's.

The port alone, and so it installs nothing. The model behind it is
`embedding_fastembed`'s, and a process's root builds it and hands it on - and
the question of whether a text fits the window that model reads (`Fits`), for
the same reason.

And which collection a corpus embedded by a model is kept in (`collection_for`),
for the same reason: every process that writes a corpus and every one that
searches it has to arrive at the same name.
"""

from __future__ import annotations

import re
from hashlib import sha256
from typing import Final, Protocol

# What a recipe keeps in a collection's name: lower-case letters and digits.
# Everything else - the `/` between an organisation and its model, the `.` in a
# version - becomes a `-`, which is narrower than any store asks.
_NOT_KEPT: Final = re.compile(r"[^a-z0-9]+")

# How much of the recipe's digest a name carries: enough that two recipes whose
# names read alike once made a name are still two collections.
_DIGEST_LENGTH: Final = 8

# How much of the recipe a name spells out. A recipe can be long - the index's
# names every directory of the service - and a store refuses a long name; the
# digest, taken over the whole recipe, is what keeps the name exact.
_READABLE_LENGTH: Final = 64


class Embedder(Protocol):
    """What turns text into vectors.

    A seam rather than a call, because the real one loads a model: a unit test
    that reached the default would spend its first second in ONNX and its
    second one deciding what a vector of 384 floats ought to be.

    Two methods, because a text that is kept and a text that is asked are not alike to
    every model: many were trained with a mark before one or before each, and compare
    them badly without it. Which side a text is on is the caller's alone to know, and
    what the model wants done about it the adapter's. A caller that compares like with
    like - one description with another - embeds both as `passages`.

    `passages` takes the whole batch. A single-text signature would make batching the
    caller's problem and, being the easier thing to write, would quietly become
    one call per text.

    What it promises, and the port's suite pins over every adapter:
    - one vector per passage, in the order given, each the vector that text has
      alone - what comes back is paired with what went in by position;
    - every vector one width, a question's and a passage's alike, whatever the
      batch, and of some length - a text
      of no characters, or of blanks alone, included: a vector of no length is
      near nothing, so a blank passage would never be found and a blank
      question would find nothing, with no error either way;
    - the same text the same vector, from any embedder built alike - the read
      server embeds a question with its own embedder, against passages the
      index's embedded;
    - an empty batch, no vectors.
    """

    def passages(self, texts: list[str], /) -> list[list[float]]:
        """The vector of each text that is kept, to be found."""
        ...

    def question(self, text: str, /) -> list[float]:
        """The vector of a text that passages are to be found by."""
        ...


class Fits(Protocol):
    """Whether each text fits whole in the window the embedding model reads.

    A model reads so many tokens of a text and drops the rest without a word,
    so a passage longer than that is embedded by its start alone and found by
    nothing past it. Only the model's own tokeniser can say where that is,
    which is why this is a port beside `Embedder` rather than a count of lines
    or characters: a root builds both from one model, and the window and the
    vectors cannot come from two.

    One answer per text, in the order given, as the embedder answers `passages`: with
    whatever the model has put before one counted too.
    """

    def __call__(self, texts: list[str], /) -> list[bool]: ...


def collection_for(corpus: str, built_with: str) -> str:
    """The collection `corpus` is kept in, as built with `built_with`: the
    embedding model, and whatever else the corpus's points are derived from.

    A vector means something only beside vectors the same model made, so the
    model is part of the name. A collection named for the corpus alone holds
    whatever any model ever wrote into it: a model of the same width mixes its
    vectors with the last one's, and a query is answered from both, wrongly and
    without an error. Named this way, changing what a corpus is built with
    starts a collection of its own, and a reader embeds its question with the
    model that wrote the collection it searches, because it named the
    collection by that model.

    What it was built with made readable and cut short, then its digest, which
    is what keeps two recipes apart whose names read alike once made readable.
    """
    readable = _NOT_KEPT.sub("-", built_with.lower())[:_READABLE_LENGTH].strip("-")
    digest = sha256(built_with.encode()).hexdigest()[:_DIGEST_LENGTH]

    return f"{corpus}__{readable}_{digest}"
