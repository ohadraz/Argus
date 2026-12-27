"""The repositories a deployment declares, one entry for each service.

Declared in Argus's own settings and not read from the service register: an entry
says what Argus was given - a repository its tokens reach, and how to read it -
and a register records neither.
"""

from __future__ import annotations

from typing import Annotated, Final, Self

from core import DeclaredSettings
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from target_repository.code_search import CodeSearch
from target_repository.repository import DECLARED_IN, TargetRepository
from target_repository.suite_naming import SuiteNaming

# The two variables the declaration took the place of. Refused where set, never
# read: a setting nobody declares is ignored, so a deployment still using one would
# run on what the declaration says and nothing would say so.
_RETIRED_BRANCH: Final = "DEPLOYED_BRANCH"
_RETIRED_SOURCE_PATHS: Final = "SERVICE_SOURCE_PATHS"

# A name somebody has to have written: never blank, and with no space at either
# end, which would make it another name.
_Name = Annotated[str, StringConstraints(min_length=1, pattern=r"^\S(.*\S)?$")]


class DeclaredRepository(BaseModel):
    """The repository that holds one service, as a deployment writes it down.

    Every key is required and no other is accepted. A key left out would be read as
    something nobody chose, and one misspelled would be ignored: either way the
    service would be read wrongly and nothing would say so.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    # The service, by the name its alerts and its deployments call it.
    service: _Name
    # The repository, in full, as its host names it - `owner/name` on GitHub.
    repository: _Name
    # The branch a fix is cut from and proposed onto - the one that is actually
    # deployed, since a fix against anything else patches a repository nobody
    # is running. So it is also the branch the index describes and the one a
    # push to is a push of what is deployed.
    deployed_branch: _Name
    # Which directories of the repository hold the service itself. None at all is
    # the whole repository, and is right whenever the repository is nothing but
    # the service.
    #
    # The demo's is not: `Argus-Demo-Target-App` ships the shop beside the rig
    # that stages incidents against it, and a fix agent reading the rig is
    # reading how its own incidents are generated.
    source_paths: tuple[str, ...]
    # The patterns its test files are named by, as its runner is configured with
    # them - pytest's `python_files`, for one. The first is what a new test is
    # asked for under.
    test_files: tuple[str, ...]

    @model_validator(mode="after")
    def _describes_a_repository(self) -> Self:
        """Refuses a directory or a pattern that could match nothing, where the
        process starts rather than in the middle of an incident."""
        self.described()

        return self

    def described(self) -> TargetRepository:
        """The repository this entry declares."""
        return TargetRepository(name=self.repository,
                                deployed_branch=self.deployed_branch,
                                source_paths=self.source_paths,
                                suite_naming=SuiteNaming(self.test_files))


class RepositorySettings(DeclaredSettings):
    """The repositories Argus was given, one entry for each service, and the ways
    their code is searched.

    Read by Code-Fix in the worker, the index in its own process, the read and
    the write tier and the webhook process, which agree on them only by reading the
    same declaration. A reader of these is handed what it reads - `of`,
    `repositories` or `code_search` - by its process's root.
    """

    # One entry for each service, as a JSON list. Required, `[]` for none: a
    # deployment that set only the variables this took the place of would otherwise
    # start knowing no repository. The `...` is pydantic's word for required, and is
    # said as a `default` so a type checker reads a call with no argument as what it
    # is: the environment answers.
    target_repositories: tuple[DeclaredRepository, ...] = Field(default=...)
    # Which ways of finding code this deployment has: `grep`, `meaning` or
    # `both`. It decides more than what Code-Fix is offered - `grep` builds no
    # index, opens no vector store and registers no retrieval tool, so a
    # deployment that will not use RAG does none of that work rather than
    # doing it for nobody.
    #
    # `both` is the production setting. The model is handed both tools and
    # picks per question, which is the choice it is best placed to make: a
    # cause with a name is found faster by grep, and one that only has a
    # description is found at all by meaning.
    #
    # The single channels are for the benchmark (§21). Comparing two
    # retrievers means running each alone over the same incidents, which is
    # only a comparison if the choice can be taken away from the model.
    code_search: CodeSearch = Field(default=CodeSearch.BOTH)
    # The two variables the declaration took the place of, read only to be refused.
    retired_branch: str | None = Field(default=None, validation_alias=_RETIRED_BRANCH,
                                       exclude=True)
    retired_source_paths: str | None = Field(default=None,
                                             validation_alias=_RETIRED_SOURCE_PATHS,
                                             exclude=True)

    @model_validator(mode="after")
    def _no_retired_names(self) -> Self:
        """Refuses to start on a variable that is no longer read. Set at all, empty
        included: whatever it holds is not what is read."""
        for retired, held in ((_RETIRED_BRANCH, self.retired_branch),
                              (_RETIRED_SOURCE_PATHS, self.retired_source_paths)):
            if held is not None:
                raise ValueError(f"{retired} is set and is no longer read: each service's "
                                 f"entry in {DECLARED_IN} says it now. Take it out")

        return self

    @model_validator(mode="after")
    def _each_service_and_each_repository_is_one(self) -> Self:
        """Refuses a service declared twice, and a repository declared on two
        branches or under two spellings.

        A service is in one repository, and which of two would be read is nobody's
        to guess. A repository has one row saying what commit it is at
        (`repository_index`), so on two branches each would be brought to the
        other's commit. Its name is compared without its case, as its host compares
        it: under two spellings it would have two rows, and a push would reach one.
        """
        seen: set[str] = set()
        met: dict[str, DeclaredRepository] = {}

        for declared in self.target_repositories:
            if declared.service in seen:
                raise ValueError(f"[{declared.service}] is declared twice, and a service is "
                                 f"held in one repository")

            seen.add(declared.service)
            earlier = met.setdefault(declared.repository.casefold(), declared)

            if earlier.repository != declared.repository:
                raise ValueError(f"[{earlier.repository}] and [{declared.repository}] are one "
                                 f"repository in two spellings")

            if earlier.deployed_branch != declared.deployed_branch:
                raise ValueError(f"[{declared.repository}] is declared on two branches, "
                                 f"[{earlier.deployed_branch}] and [{declared.deployed_branch}], "
                                 f"and one of them is deployed")

        return self

    @property
    def repositories(self) -> tuple[TargetRepository, ...]:
        """Every repository declared, as it is read - each once, where two services
        are read in the same directories of one."""
        return tuple(dict.fromkeys(declared.described()
                                   for declared in self.target_repositories))

    def of(self, service: str, /) -> TargetRepository | None:
        """The repository that holds `service`, or `None` where none was declared
        for it - what a reader is handed as its `RepositoryOf`."""
        return next((declared.described() for declared in self.target_repositories
                     if declared.service == service), None)
