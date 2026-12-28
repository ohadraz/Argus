"""Several names in one sentence, joined as a person joins them.

Here because the page, the briefs, the pull request and an answer in the thread
each say such a list, and it reads the same wherever it is said.
"""

from __future__ import annotations

from collections.abc import Sequence


def said_as_a_list(names: Sequence[str], *, joined_by: str = "and") -> str:
    """The names as a sentence lists them - "a", "a and b", "a, b and c" - each as
    it was handed over, the last joined by `joined_by`.

    `names` is never empty: a sentence with nothing to list is one its caller
    does not say, so an empty one raises `IndexError` rather than leaving a gap
    in the sentence.
    """
    before, last = names[:-1], names[-1]

    return f"{', '.join(before)} {joined_by} {last}" if before else last
