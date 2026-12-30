"""What an index of the repository is built with.

Everything the stored passages are derived from, apart from the commit: the
repository they are cut from, the model that embedded them, the way a file is
cut and what each passage is embedded under (`CUT`), the bounds a file is cut
by, and the directories that are the service. Change any one and the passages
are different ones - other source, other vectors, other cuts, other files - so
each recipe is a collection of its own (`core.embedding.collection_for`) with a
mark of its own (`records`). The commit is the one thing a collection follows
rather than is named for.

Spelled once, here, because two processes have to arrive at the same recipe
from the same settings: the catch-up loop that builds a collection and the read
server that searches it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from code_reading import Language
from target_repository import the_directories_of

# How `chunking` cuts a file and heads each passage, as one version: a class
# into its methods, every passage within the embedder's window, each embedded
# under its path and name. Bumped by any later change to either - the cut or
# the heading - since a collection holding passages made both ways answers
# from both, and its mark calls it current. Where a language says a definition
# begins and ends is not in it: that is the language's own version (`Language.cut`).
CUT: Final = "cut=3"

# The version a language starts at, which the recipe leaves unsaid: each index built
# before a language said its version was built with this one.
_A_LANGUAGE_S_FIRST_CUT: Final = 1

# What divides the directories of a scope where the recipe spells it. Changed, it
# is another recipe, and every index is built again.
_BETWEEN_DIRECTORIES: Final = ","


def built_with(*,
               repository: str,
               embedding_model: str,
               service_source_paths: tuple[str, ...],
               max_lines: int,
               overlap: int,
               languages: Sequence[Language]) -> str:
    """The recipe these settings build an index with, as one string.

    Readable, because it is what a collection is named for and what its mark
    is filed under, and a person listing either is asking whose source it is,
    by which model and which cut. The repository comes first: a collection's
    name keeps only the start of this, and whose each one is is asked before
    how it was made.

    The scope as the index reads it (`target_repository.the_directories_of`),
    sorted, rather than as it was written: the same directories listed in
    another order, or with a slash at their ends, admit the same files, and spelled
    as written they would be another recipe and a whole index built again.

    A language is named only once it cuts another way than it did at first.
    """
    scope = _BETWEEN_DIRECTORIES.join(sorted(the_directories_of(service_source_paths)))
    cut = " ".join([CUT, *sorted(f"{language.name}={language.cut}" for language in languages
                                 if language.cut != _A_LANGUAGE_S_FIRST_CUT)])

    return (f"{repository} {embedding_model} {cut} lines={max_lines} overlap={overlap} "
            f"scope={scope}")
