"""The pull request prose names, held to the one the record holds.

The record holds at most one pull request - the draft Code-Fix opened. So any
pull request an answer names is that one, and is written by its name: a number
of its own is one the answer was handed by another run, as a replay's recording
was by the run that recorded it, and a document saying it names a pull request
nobody can open.

Where the record holds none, a pull request the prose names is left as written:
nothing here can say which one it meant.
"""

from __future__ import annotations

import re
from typing import Final

from fix_contract import OpenedPullRequest

# A pull request as prose names it: by Argus's name for it, or in words - each with
# its number, and the number whole.
_BY_NAME: Final = r"\bPR #\d+\b|\b[Pp]ull request #\d+\b"
# And by its address, under the word its host puts before the number.
_BY_ADDRESS: Final = r"https?://[^\s()<>\"']+/{word}/\d+\b"


def the_pull_request_named(prose: str, pull_request: OpenedPullRequest | None) -> str:
    """`prose` with every pull request it names written as the record's, by
    its name - and as it was where the record holds none.

    An address is one of the host's the record's own is at: each host puts a word of
    its own before the number (`/pull/7`, `/merge_requests/7`), and which it is, is
    read off the record's address."""
    if pull_request is None:
        return prose

    return re.sub(f"{_BY_NAME}|{_BY_ADDRESS.format(word=_the_word_in(pull_request.url))}",
                  pull_request.name, prose)


def _the_word_in(address: str) -> str:
    """The part of a pull request's address before its number, as a pattern."""
    return re.escape(address.rstrip("/").split("/")[-2])
