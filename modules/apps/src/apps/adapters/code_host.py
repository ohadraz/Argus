"""The code host's reading side: what the read tier and the index read the service's
repository through, and which repository that is.

Its writing side is not here: the write tier's root alone builds it, under the
credential that pushes.
"""

from __future__ import annotations

from code_host import CodeHostReads
from code_host.github import GitHubReads
from code_host.github import GitHubReadSettings as CodeHostReadSettings
from code_host.github import GitHubRepositorySettings as CodeHostRepositorySettings

__all__ = [
    "CodeHostReadSettings",
    "CodeHostRepositorySettings",
    "the_code_host_read",
    "the_repository_named_in"
]


def the_code_host_read(settings: CodeHostReadSettings) -> CodeHostReads:
    """The code host, for a process that reads the repository and changes nothing in
    it, under the read credential alone."""
    return GitHubReads(settings)


def the_repository_named_in(settings: CodeHostRepositorySettings) -> str:
    """The repository `settings` name, in full, as the code host spells it. Every
    root that builds a `TargetRepository` names it by this: what the tiers read and
    write, what the index's record is kept under and what a push must be news of
    are one name. Read without a credential."""
    return settings.github_repository
