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

# A pull request as prose names it: by Argus's name for it, in words, or by its
# address - each with its number, and the number whole.
_A_PULL_REQUEST: Final = re.compile(
    r"\bPR #\d+\b|\b[Pp]ull request #\d+\b|https?://[^\s()<>\"']+/pull/\d+\b")


def the_pull_request_named(prose: str, pull_request: OpenedPullRequest | None) -> str:
    """`prose` with every pull request it names written as the record's, by
    its name - and as it was where the record holds none."""
    if pull_request is None:
        return prose

    return _A_PULL_REQUEST.sub(pull_request.name, prose)
