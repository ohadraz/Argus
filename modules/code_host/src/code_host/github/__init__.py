"""The code host, as GitHub answers for it.

The only place in Argus that knows GitHub's API: its routes, its media type,
how a credential is sent, that a repository comes as a tarball wrapped in a
directory named for the commit, that a listing says it gave up in a flag beside
its entries, that a comparison stops at three hundred files without saying so,
how a commit is built from a tree, and that a pull request is opened as a draft.
Everything above the port asks for what it wants and gets Argus's own values
back.

Built only where a process is wired - the reading adapter in
`apps.adapters.code_host`, for the index and the read server, and the writing one
in the write server's root, `apps.write_mcp` - and handed on typed as a port.

Offered here are the two adapters, the reading one and the one that writes, and
the settings each is built from. And how a request holding the write credential is
headed (`write_headers_for`), for the script that deletes the branches a run left
behind, which no port offers.
"""

from __future__ import annotations

from code_host.github.headers import write_headers_for
from code_host.github.hosting import GitHub, GitHubReads
from code_host.github.settings import (
    GitHubReadSettings,
    GitHubRepositorySettings,
    GitHubSettings,
)

__all__ = [
    "GitHub",
    "GitHubReadSettings",
    "GitHubReads",
    "GitHubRepositorySettings",
    "GitHubSettings",
    "write_headers_for"
]
