"""Where a deployed revision can be read, as a person opens it.

A deployment platform names the repository it synced from by the address it
clones, which is not the address a reader opens. On GitHub the two are close:
the clone address over HTTPS, less its `.git` - and the commit and the
directory at that commit are pages under it. A host whose pages this does not
know gets no addresses at all, rather than ones that lead nowhere. A file at that
commit is a page under it too, its path after the address its files open at.

The repository is named by owner and name (`code_host.github.naming`).
"""

from __future__ import annotations

from typing import Final

from evidence_contract import RevisionPages

from code_host.github.naming import repository_at
from code_host.github.settings import GITHUB_S_OWN_HOSTS

# Where GitHub serves its repositories' pages, whichever of its hosts one is cloned from.
_GITHUB_PAGES: Final = "https://github.com"


def where_to_read(repo_url: str, revision: str, path: str | None) -> RevisionPages | None:
    """The repository, the commit, its files and the directory at that commit
    as their pages - or `None` for a repository on a host whose pages are not
    known, a company's own GitHub among them."""
    repository = repository_at(repo_url, GITHUB_S_OWN_HOSTS)

    if repository is None:
        return None

    repository_address = f"{_GITHUB_PAGES}/{repository}"
    directory = path.strip("/") if path else None

    return RevisionPages(
        repository_address=repository_address,
        revision_address=f"{repository_address}/commit/{revision}",
        files_address=f"{repository_address}/blob/{revision}",
        directory_address=(f"{repository_address}/tree/{revision}/{directory}"
                           if directory else None)
    )
