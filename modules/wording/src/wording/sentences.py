"""A saying's first letter, where a sentence opens with it and where one goes on.

An action is kept as its line opens - "Reverted the feature flag checkout-v2" - and is
said after who did it as well as on its own. Only the first letter differs, and the rest
is as it was handed over: a name in it is spelled as whoever named it spelled it.
"""

from __future__ import annotations


def as_a_sentence_opens(said: str) -> str:
    """`said` with its first letter raised, the rest of it untouched - and nothing
    where it says nothing."""
    return said[:1].upper() + said[1:]


def as_a_sentence_goes_on(said: str) -> str:
    """`said` with its first letter lowered, the rest of it untouched - and nothing
    where it says nothing.

    Whatever it opens with: a caller whose saying may open with a name or an acronym,
    which is spelled one way wherever it stands, asks that first.
    """
    return said[:1].lower() + said[1:]
