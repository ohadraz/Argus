from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RevisionThatRan:
    """The revision that was running when the alert fired, as the deployment history
    names it, and the repository it was deployed from, by owner and name - `None`
    where the history knows of none.

    Both, because a revision is a commit of the service's source only where it was
    deployed from there: manifests kept in a repository of their own have commits that
    the source has none of.
    """

    revision: str
    repository: str | None

    def is_a_commit_of(self, repository: str) -> bool:
        """Whether it was deployed from `repository`, named by owner and name in
        whichever case: a code host takes both for one."""
        return self.repository is not None and self.repository.casefold() == repository.casefold()
