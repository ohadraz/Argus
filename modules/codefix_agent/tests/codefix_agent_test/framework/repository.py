"""The repository a service is held in, as Code-Fix reads it.

One file, one branch and one commit of it, named the same in the loop's tests
and the opening message's - and the commit the fix is read at beside the
revision that ran, which are never the same one.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TypedDict, Unpack
from unittest.mock import Mock, create_autospec

from codefix_agent.repository_at import RepositoryAt, RepositoryReaders
from codefix_agent.retrieval import (
    BranchMembership,
    CodeOutsideReader,
    FileLister,
    FileReader,
    IndexNotice,
    MeaningSearcher,
    SourceSearcher,
)
from fix_contract import RevisionThatRan
from target_repository import PYTEST_COLLECTS, SuiteNaming, TargetRepository

SOME_PATH = "src/io_shop/spend_summary.py"
# The repository a service is held in, and what ran of it when the alert fired.
SOME_REPOSITORY = "some-owner/io-shop"
SOME_REVISION_THAT_RAN = "53f02e9f6cb774f7f5869637bcc879941dcbc82d"
WHAT_RAN = RevisionThatRan(revision=SOME_REVISION_THAT_RAN, repository=SOME_REPOSITORY)
# The branch a fix is cut from and proposed onto, as a deployment names it.
SOME_DEPLOYED_BRANCH = "main"
# Where the branch a fix is cut from points, as the read tier answers it.
SOME_HEAD_OF_THE_BRANCH = "8c1d4b07a2e95f3360d1c4e8b7a9f20e51d6c3a4"


def some_repository(base_branch: str = SOME_DEPLOYED_BRANCH,
                    named_by: tuple[str, ...] = PYTEST_COLLECTS,
                    name: str = SOME_REPOSITORY,
                    source_paths: tuple[str, ...] = ()) -> TargetRepository:
    """The repository a service is held in, as a fix reads it: the branch it is cut
    from, what its test files are named by, and which of its directories are the
    service - none named, unless a case is about them."""
    return TargetRepository(name=name,
                            deployed_branch=base_branch,
                            source_paths=source_paths,
                            suite_naming=SuiteNaming(named_by))


class ReadersGiven(TypedDict, total=False):
    """Any of a repository's readers, named by a case that has it asked."""

    search: SourceSearcher
    search_by_meaning: MeaningSearcher
    list_files: FileLister
    read_file: FileReader
    code_outside: CodeOutsideReader
    contains: BranchMembership
    index_notice: IndexNotice


def a_repository_at(commit: str, *, service: str,
                    **given: Unpack[ReadersGiven]) -> RepositoryAt:
    """`service`'s repository at `commit`, asked through the readers `given` - and
    through no other: one a case does not give fails it if it is asked."""
    readers = RepositoryReaders(search=_never_asked(SourceSearcher),
                                search_by_meaning=_never_asked(MeaningSearcher),
                                list_files=_never_asked(FileLister),
                                read_file=_never_asked(FileReader),
                                code_outside=_never_asked(CodeOutsideReader),
                                contains=_never_asked(BranchMembership),
                                index_notice=_never_asked(IndexNotice))

    return RepositoryAt(service, commit, replace(readers, **given))


def _never_asked(reader: type) -> Mock:
    asked: Mock = create_autospec(
        reader, instance=True,
        side_effect=AssertionError(f"Expected no {reader.__name__} asked, and one was."))

    return asked
