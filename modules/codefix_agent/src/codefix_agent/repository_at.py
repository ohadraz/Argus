"""One service's repository, as it was at one commit.

A fix is worked out over two of these: the commit of the branch every file is
read at, called `read` wherever it is handed on, and the revision running when
the alert fired, called `ran`. Every read takes a service and a commit beside
what it is really about, all of them strings, so held apart they were handed
through every function between the loop and the read, and nothing said which
commit was which. Held as one value, a read names only what it reads.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from fix_contract import CodeOutsideThePatch, SourceSearched

from codefix_agent.retrieval import (
    BranchMembership,
    CodeOutsideReader,
    FileLister,
    FileReader,
    IndexNotice,
    MeaningSearcher,
    SourceSearcher,
)


@dataclass(frozen=True, kw_only=True)
class RepositoryReaders:
    """How a repository is read while a fix is worked out: by the model's tools,
    by what is said before it reads anything, and by what checks the patch it
    submits."""

    search: SourceSearcher
    search_by_meaning: MeaningSearcher
    list_files: FileLister
    read_file: FileReader
    code_outside: CodeOutsideReader
    contains: BranchMembership
    index_notice: IndexNotice


@dataclass(frozen=True)
class RepositoryAt:
    """`service`'s repository at `commit`, asked through `readers`.

    Each question is one read, asked of the service at the commit. A read that
    fails is raised as it came: what a failure means differs by who asked, and
    each of them says it for itself.
    """

    service: str
    commit: str
    readers: RepositoryReaders

    def at(self, commit: str) -> RepositoryAt:
        """The same service's repository at another commit."""
        return replace(self, commit=commit)

    def paths(self) -> list[str]:
        return self.readers.list_files(self.commit, service=self.service)

    def file(self, path: str) -> str:
        return self.readers.read_file(path, self.commit, service=self.service)

    def lines_matching(self, query: str) -> SourceSearched:
        return self.readers.search(query, self.commit, service=self.service)

    def passages_like(self, description: str) -> SourceSearched:
        return self.readers.search_by_meaning(description, self.commit, service=self.service)

    def code_outside(self, patch: dict[str, str]) -> CodeOutsideThePatch:
        """How the code `patch` does not touch uses what it changes."""
        return self.readers.code_outside(patch, self.commit, service=self.service)

    def holds(self, revision: str) -> bool:
        """Whether `revision` is in this commit's history."""
        return self.readers.contains(self.commit, revision, service=self.service)

    def index_notice(self) -> str:
        """What has to be said of the index before its answers are used - empty
        where it describes this commit."""
        return self.readers.index_notice(self.commit, service=self.service)
