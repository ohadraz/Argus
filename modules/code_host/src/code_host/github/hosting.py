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

And that each asks GitHub through the one `RateLimit` its class keeps, so that a
limit told to any of its requests holds them all until it is over - whichever
repository each is about, since the limit is on the token. That is why one of each
serves every repository, and is told which with each call. It holds for one
adapter, and so for one process: the processes that build one do not tell each other,
and each finds a limit out by a request of its own.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from http import HTTPMethod

import httpx2
from core import Sleep, Stopwatch
from evidence_contract import RevisionSource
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
from code_host.github.rate_limits import RateLimit
from code_host.github.retries import HttpGet, HttpPost
from code_host.github.settings import GitHubReadSettings, GitHubSettings
from code_host.port import SourceDifference


class GitHubReads:
    """The reads port, answered by GitHub under one credential, for every
    repository that credential reads.

    `get` and `now` are where a test puts GitHub and the clock a rate limit is
    waited out by; left out, requests go over the network and the wait is real.
    """

    def __init__(self,
                 settings: GitHubReadSettings,
                 get: HttpGet = httpx2.get,
                 now: Stopwatch = time.monotonic) -> None:
        self._settings = settings
        self._get = RateLimit(now).kept_by(HTTPMethod.GET, get)

    def files_at(self, ref: str, /, *, repository: str) -> list[str]:
        """Every file at `ref` (`listing.list_repository_files`)."""
        return listing.list_repository_files(ref, self._settings, self._get,
                                             repository=repository)

    def file_at(self, path: str, ref: str, /, *, repository: str) -> str:
        """What one file says at `ref` (`listing.read_repository_file`)."""
        return listing.read_repository_file(path, ref, self._settings, self._get,
                                            repository=repository)

    def source_at(self, ref: str, /, *, repository: str) -> dict[str, str]:
        """Every readable file at `ref` (`reading.the_source_at`)."""
        return reading.the_source_at(ref, self._settings, self._get, repository=repository)

    def difference_between(self, base: str, head: str, /, *, repository: str) -> SourceDifference:
        """What differs between two commits (`differences.the_difference_between`)."""
        return differences.the_difference_between(base, head, self._settings, self._get,
                                                  repository=repository)

    def paths_changed_between(self,
                              base: str,
                              head: str,
                              /,
                              *,
                              repository: str) -> list[str] | None:
        """Which paths differ between two commits (`comparing.paths_changed_between`)."""
        return comparing.paths_changed_between(base, head, self._settings, self._get,
                                               repository=repository)

    def head_of(self, branch: str, /, *, repository: str) -> str:
        """Where `branch` points (`heads.the_head_of`)."""
        return heads.the_head_of(branch, self._settings, self._get, repository=repository)

    def contains(self, ref: str, revision: str, /, *, repository: str) -> bool:
        """Whether `revision` is in `ref`'s history, a branch or a commit
        (`containing.the_branch_contains`)."""
        return containing.the_branch_contains(ref, revision, self._settings, self._get,
                                              repository=repository)

    def where_to_read(self,
                      repo_url: str,
                      revision: str,
                      path: str | None,
                      /) -> RevisionSource | None:
        """A deployed revision's pages, on github.com (`pages.where_to_read`)."""
        return pages.where_to_read(repo_url, revision, path)


class GitHub:
    """The writes port, answered by GitHub under the token that pushes, for every
    repository that token reaches - and nothing else: it offers no read, so none is
    ever made under that token but what a write itself has to know.

    `get`, `post`, `sleep` and `now` are where a test puts GitHub, the wait between
    tries and the clock a rate limit is waited out by; left out, requests go over the
    network and the waits are real.
    """

    def __init__(self,
                 settings: GitHubSettings,
                 get: HttpGet = httpx2.get,
                 post: HttpPost = httpx2.post,
                 sleep: Sleep = time.sleep,
                 now: Stopwatch = time.monotonic) -> None:
        limit = RateLimit(now)

        self._settings = settings
        self._get = limit.kept_by(HTTPMethod.GET, get)
        self._post = limit.kept_by(HTTPMethod.POST, post)
        self._sleep = sleep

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
                                              self._get, self._post, self._sleep,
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
                                               self._post, self._get, self._sleep,
                                               repository=repository)
