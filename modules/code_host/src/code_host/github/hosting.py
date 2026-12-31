"""The code host's ports, as GitHub answers them.

Two classes, one per port, because the two credentials are not
interchangeable. `GitHubReads` holds the read token alone and is the read
tier's and the index's - its settings have no field to put the other in, which
is what keeps `argus-read-mcp` incapable of mutation rather than merely
disinclined (spec §13). `GitHub` holds the token that pushes and is the write
tier's, and offers no read: the only reads made under that token are the ones a
write makes to know where it stands.

Each method is one sentence of wiring. What a request looks like, how its answer
is read and how it fails is the module beside this one that the method names,
and is asserted there; what is asserted here is that each method reaches it,
under the credential its class holds.

And that each asks GitHub through the one `GitHubApi` its class keeps, so that requests
one after another share a connection, and a limit told to any of them holds them all
until it is over - whichever repository each is about, since the limit is on the token.
That is why one of each serves every repository, and is told which with each call. It
holds for one adapter, and so for one process: the processes that build one do not tell
each other, and each finds a limit out by a request of its own.
"""

from __future__ import annotations

import time
from collections.abc import Mapping

import httpx2
from core import Sleep, Stopwatch
from evidence_contract import RevisionPages
from fix_contract import OpenedPullRequest

from code_host.github import (
    branching,
    comparing,
    containing,
    differences,
    heads,
    listing,
    pages,
    pull_requests,
    reading,
)
from code_host.github.api import GitHubApi
from code_host.github.naming import owner_and_name, repository_at
from code_host.github.settings import GitHubReadSettings, GitHubSettings, the_hosts_served
from code_host.port import SourceDifference


class GitHubReads:
    """The reads port, answered by GitHub under one credential, for every
    repository that credential reads.

    `transport` and `now` are where a test puts GitHub and the clock a rate limit is
    waited out by; left out, requests go over the network and the wait is real.
    """

    def __init__(self,
                 settings: GitHubReadSettings,
                 transport: httpx2.BaseTransport | None = None,
                 now: Stopwatch = time.monotonic) -> None:
        self._settings = settings
        self._github = GitHubApi(transport, now)

    def close(self) -> None:
        """Closes the client GitHub is asked through."""
        self._github.close()

    def files_at(self, ref: str, /, *, repository: str) -> list[str]:
        """Every file at `ref` (`listing.list_repository_files`)."""
        return listing.list_repository_files(ref, self._settings, self._github,
                                             repository=repository)

    def file_at(self, path: str, ref: str, /, *, repository: str) -> str:
        """What one file says at `ref` (`listing.read_repository_file`)."""
        return listing.read_repository_file(path, ref, self._settings, self._github,
                                            repository=repository)

    def source_at(self, ref: str, /, *, repository: str) -> dict[str, str]:
        """Every readable file at `ref` (`reading.the_source_at`)."""
        return reading.the_source_at(ref, self._settings, self._github, repository=repository)

    def difference_between(self, base: str, head: str, /, *, repository: str) -> SourceDifference:
        """What differs between two commits (`differences.the_difference_between`)."""
        return differences.the_difference_between(base, head, self._settings, self._github,
                                                  repository=repository)

    def paths_changed_between(self,
                              base: str,
                              head: str,
                              /,
                              *,
                              repository: str) -> list[str] | None:
        """Which paths differ between two commits (`comparing.paths_changed_between`)."""
        return comparing.paths_changed_between(base, head, self._settings, self._github,
                                               repository=repository)

    def head_of(self, branch: str, /, *, repository: str) -> str:
        """Where `branch` points (`heads.the_head_of`)."""
        return heads.the_head_of(branch, self._settings, self._github, repository=repository)

    def looks_an_hour(self) -> int | None:
        """Without a token, GitHub's hourly requests for an address; under one, a
        branch that has not moved is asked after for nothing
        (`heads.the_looks_an_hour`)."""
        return heads.the_looks_an_hour(self._settings)

    def contains(self, ref: str, revision: str, /, *, repository: str) -> bool:
        """Whether `revision` is in `ref`'s history, a branch or a commit
        (`containing.the_branch_contains`)."""
        return containing.the_branch_contains(ref, revision, self._settings, self._github,
                                              repository=repository)

    def name_of(self, repo_url: str, /) -> str:
        """`owner/name`, off any address GitHub clones from."""
        return owner_and_name(repo_url)

    def repository_at(self, repo_url: str, /) -> str | None:
        """`owner/name`, on a host the API asked here answers for
        (`naming.repository_at`)."""
        return repository_at(repo_url, the_hosts_served(self._settings))

    def where_to_read(self,
                      repo_url: str,
                      revision: str,
                      path: str | None,
                      /) -> RevisionPages | None:
        """A deployed revision's pages, on github.com (`pages.where_to_read`)."""
        return pages.where_to_read(repo_url, revision, path)


class GitHub:
    """The writes port, answered by GitHub under the token that pushes, for every
    repository that token reaches - and nothing else: it offers no read, so none is
    ever made under that token but what a write itself has to know.

    `transport`, `sleep` and `now` are where a test puts GitHub, the wait between
    tries and the clock a rate limit is waited out by; left out, requests go over the
    network and the waits are real.
    """

    def __init__(self,
                 settings: GitHubSettings,
                 transport: httpx2.BaseTransport | None = None,
                 sleep: Sleep = time.sleep,
                 now: Stopwatch = time.monotonic) -> None:
        self._settings = settings
        self._github = GitHubApi(transport, now)
        self._sleep = sleep

    def close(self) -> None:
        """Closes the client GitHub is asked through."""
        self._github.close()

    def commit_to_new_branch(self,
                             branch: str,
                             base_commit: str,
                             files: Mapping[str, str],
                             message: str,
                             /,
                             *,
                             repository: str) -> str:
        """The fix as one commit on `base_commit`, on a branch of its own
        (`branching.commit_to_new_branch`)."""
        return branching.commit_to_new_branch(branch, base_commit, files, message,
                                              self._settings,
                                              self._github, self._sleep,
                                              repository=repository)

    def propose(self,
                head: str,
                base: str,
                title: str,
                body: str,
                /,
                *,
                repository: str) -> OpenedPullRequest:
        """A draft pull request from `head` onto `base`
        (`pull_requests.open_pull_request`)."""
        return pull_requests.open_pull_request(head, base, title, body,
                                               self._settings,
                                               self._github, self._sleep,
                                               repository=repository)
