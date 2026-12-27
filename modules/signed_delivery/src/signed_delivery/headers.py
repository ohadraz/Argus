"""One header of a delivery, by its name."""

from __future__ import annotations

from collections.abc import Mapping


def the_header(headers: Mapping[str, str], name: str) -> str | None:
    """What the header `name` holds, however the server that received it cased the name,
    or `None` where the delivery carries none.

    HTTP header names are case-insensitive, and a web framework's mapping may hand
    them over lower-cased.
    """
    wanted = name.lower()

    return next((value for key, value in headers.items() if key.lower() == wanted), None)
