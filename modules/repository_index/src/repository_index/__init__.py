"""The repository's source, held as something searchable by meaning.

One module owns the index end to end: what a repository is cut into, how a chunk
becomes a vector, where the vectors live, and what comes back when somebody
describes what they are looking for - all but where a file's definitions are,
which is its language's to say (`code_reading`). Reading and writing it are the same
knowledge seen from two sides, and splitting them would put the collection's
name, the model, and the shape of a chunk in two places that have to agree.

What keeps it honest is a watermark rather than a promise: the index records the
commit its chunks describe, and the difference between that and the commit the
repository is at is the whole mechanism - the work list, the retry, and what a
reader is told when what it searched is not what is deployed.

Offered here are both sides. Writing: `catch_up_every` is one pass at bringing
the index of every declared repository to its deployed commit.
Reading: `nearest` answers with the passages it `Found`, each a `Chunk`, and
`Freshness` says whether they describe what is deployed. And the settings both
are built from.

The watermark is named by its own module, `repository_index.records`, because it
is all of the index the web application may name, and a contract can say so only of a
module.
"""

from __future__ import annotations

from repository_index.building import IndexSettings
from repository_index.chunking import Chunk
from repository_index.every_repository import catch_up_every
from repository_index.freshness import Freshness
from repository_index.store import Found, nearest

__all__ = [
    "Chunk",
    "Found",
    "Freshness",
    "IndexSettings",
    "catch_up_every",
    "nearest"
]
