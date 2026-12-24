"""How a path in a repository is spelled, for the rules that are handed one by
whoever configured this deployment.

A pattern test files are named by and a directory that holds the service are both
written by hand, and both fail the same way: spelled as no path is, they match
nothing, and what they were meant to name is passed over in silence.
"""

from __future__ import annotations

from typing import Final

# What divides a path's parts, and what no part of a repository's path is: empty,
# or a step to here or above.
SEPARATOR: Final = "/"
_NO_PART_OF_A_PATH: Final = frozenset({"", ".", ".."})

# What another system divides a path's parts with, and no repository does.
ANOTHER_SEPARATOR: Final = "\\"


def is_spelled_as_no_path_is(spelled: str) -> bool:
    """Whether `spelled`, read from a repository's root, is what no path in it
    could be: blank, with a space at either end, with a part no path has, or
    divided by a backslash."""
    return (spelled != spelled.strip()
            or ANOTHER_SEPARATOR in spelled
            or any(part.strip() in _NO_PART_OF_A_PATH for part in spelled.split(SEPARATOR)))
