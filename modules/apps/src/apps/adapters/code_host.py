"""The code host's reading side: what the read tier and the index read the services'
repositories through.

Its writing side is not here: the write tier's root alone builds it, under the
credential that pushes.
"""

from __future__ import annotations

from contextlib import AbstractContextManager, closing

from code_host import CodeHostReads
from code_host.github import GitHubReads
from code_host.github import GitHubReadSettings as CodeHostReadSettings

__all__ = [
    "CodeHostReadSettings",
    "the_code_host_read"
]


def the_code_host_read(settings: CodeHostReadSettings) -> AbstractContextManager[CodeHostReads]:
    """The code host, for a process that reads the repositories and changes nothing in
    them, under the read credential alone - for as long as the block runs, and what it
    holds open closed with it."""
    return closing(GitHubReads(settings))
