"""One field of a vendor's answer, read as the text its vendor documents."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def text_under(answered: Mapping[str, Any], field: str) -> str:
    """The text `answered` holds under `field`, by the vendor's own name for it.

    For an adapter that reads a field where it stands rather than through a model
    of the answer. Raises `KeyError` where the field is missing and `TypeError`
    where it holds anything but text, a null among them: turned into text, a null
    is the word `None`, which names a channel, a commit or a file like any other.

    Neither says what was held instead, only the field and the kind of thing it
    was: an answer can hold what no log should.
    """
    value = answered[field]

    if not isinstance(value, str):
        raise TypeError(f"[{field}] is {type(value).__name__}, not text")

    return value
