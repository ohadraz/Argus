"""One repository, as Argus reads it.

What the read tier, the index and the push endpoint each have to know of the
same repository, as one value: a process that was handed the branch of one and
the directories of another would read neither, and nothing would say so.

The ways its code is searched are not here (`CodeSearch`): that is a choice the
deployment makes for all it reads, and no property of a repository.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from target_repository.suite_naming import SuiteNaming


@dataclass(frozen=True, kw_only=True)
class TargetRepository:
    """A repository Argus reads: its `name`, in full, as its host names it; the
    branch that is deployed; the directories that hold the service, comma
    separated, or empty for the whole of it (`belongs_to_the_service`); and what
    its test files are named by.

    Built by a process's root, from the settings that declare each part
    (`RepositorySettings.the_repository`), and handed to whatever reads it.
    """

    name: str
    deployed_branch: str
    source_paths: str
    suite_naming: SuiteNaming


class RepositoryOf(Protocol):
    """Which repository holds a service, by the name the service is known by.

    What a tier's tools are handed in place of a repository: an incident is on a
    service, so a service is what a caller has to say, and each tier answers from
    what its own root declared.
    """

    def __call__(self, service: str, /) -> TargetRepository: ...
