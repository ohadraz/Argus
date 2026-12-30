"""How an address a deployment configured is said, in a log or in a failure."""

from __future__ import annotations

import re
from typing import Final

# What an address begins with: a scheme, in the characters one is written in.
_ITS_SCHEME: Final = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://")

# What ends the host of an address, and the user and the password before it.
_WHERE_THE_HOST_ENDS: Final = re.compile(r"[/?#]")


def without_a_password(address: str, *, configured_in: str) -> str:
    """`address` without the user and the password it may carry, and without its query,
    where a Redis client reads a password too. One that carries none of these is answered
    as it was written.

    `configured_in` is the setting the address came from, and is said in its place where
    a password cannot be told from the rest of it: one with a slash in it ends the host
    early, and an address with no scheme has no host at all.
    """
    if "@" not in address and "?" not in address:
        return address

    scheme = _ITS_SCHEME.match(address)

    if scheme is None:
        return f"what {configured_in} says"

    rest = address[scheme.end():]
    ends = _WHERE_THE_HOST_ENDS.search(rest)
    host_ends_at = ends.start() if ends is not None else len(rest)
    host, after = rest[:host_ends_at].rpartition("@")[2], rest[host_ends_at:]

    if "@" in after:
        return f"what {configured_in} says"

    return f"{scheme.group()}{host}{after.partition('?')[0]}"
