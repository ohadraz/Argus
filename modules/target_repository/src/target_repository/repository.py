"""One repository, as Argus reads it.

What the read tier, the index and the push endpoint each have to know of the
same repository, as one value: a process that was handed the branch of one and
the directories of another would read neither, and nothing would say so.

The ways its code is searched are not here (`CodeSearch`): that is a choice the
deployment makes for all it reads, and no property of a repository.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Protocol

from target_repository.source_scope import refuse_a_directory_nothing_is_in
from target_repository.suite_naming import SuiteNaming

# The variable the repositories are declared in (`RepositorySettings`).
DECLARED_IN: Final = "TARGET_REPOSITORIES"


@dataclass(frozen=True, kw_only=True)
class TargetRepository:
    """A repository Argus reads: its `name`, in full, as its host names it; the
    branch that is deployed; the directories that hold the service, or none for
    the whole of it (`belongs_to_the_service`); and what its test files are named
    by.

    Built from what a deployment declares (`RepositorySettings.of`), and handed to
    whatever reads it. A directory no file could be in is refused: the service it
    was meant to name would never be read, and nothing would say so.
    """

    name: str
    deployed_branch: str
    source_paths: tuple[str, ...]
    suite_naming: SuiteNaming

    def __post_init__(self) -> None:
        for directory in self.source_paths:
            refuse_a_directory_nothing_is_in(directory)


class RepositoryOf(Protocol):
    """Which repository holds a service, by the name the service is known by - or
    `None`, where Argus was given none for it.

    What Code-Fix and each tier's tools are handed in place of a repository: an
    incident is on a service, so a service is what a caller has to say, and each
    answers from what its own root declared.
    """

    def __call__(self, service: str, /) -> TargetRepository | None: ...


class NoRepositoryDeclared(Exception):
    """The process asked about a service has no entry for it in its declaration.

    Of that process alone: each reads the declaration in its own environment, and
    another may hold the entry. Nothing was asked of any repository, and asking
    again answers the same until somebody corrects it.
    """


def the_repository_holding(service: str, repository_of: RepositoryOf) -> TargetRepository:
    """The repository that holds `service`, for a caller that can do nothing
    without one.

    Raises `NoRepositoryDeclared` where there is none, rather than reading another
    service's repository in its place.
    """
    repository = repository_of(service)

    if repository is None:
        raise NoRepositoryDeclared(f"the process that was asked has no entry for {service} in "
                                   f"its {DECLARED_IN}")

    return repository
