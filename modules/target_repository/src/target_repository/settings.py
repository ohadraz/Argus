from __future__ import annotations

from core import DeclaredSettings
from pydantic import Field

from target_repository.code_search import CodeSearch
from target_repository.repository import TargetRepository
from target_repository.suite_naming import SuiteNaming


class RepositorySettings(DeclaredSettings):
    """The Target Service's repository as Argus reads it: the branch that is
    deployed, the directories that hold the service and the ways its code is
    searched.

    Read by Code-Fix in the worker, the index in its own process, the read and
    the write tier and the web process, which agree on them only by reading the
    same declaration. A reader of these is handed this class, by its process's root,
    as a parameter of whatever uses it. Which repository it is, on whichever
    host, is that host's adapter's to declare.
    """

    # The branch a fix is cut from and proposed onto - the one that is actually
    # deployed, since a fix against anything else patches a repository nobody
    # is running. So it is also the branch the index describes and the one a
    # push to is a push of what is deployed.
    deployed_branch: str = Field(default="main")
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
    # Which directories of the service's repository hold the service itself, comma
    # separated. Empty is the whole repository, and is right whenever the
    # repository is nothing but the service.
    #
    # The demo's is not: `Argus-Demo-Target-App` ships the shop beside the rig
    # that stages incidents against it, and a fix agent reading the rig is
    # reading how its own incidents are generated. A real deployment points
    # Argus at a service repository and leaves this empty.
    service_source_paths: str = Field(default="")

    @property
    def searches_by_meaning(self) -> bool:
        """Whether this deployment keeps an index and offers a search by
        meaning - `meaning` or `both`."""
        return self.code_search is not CodeSearch.GREP

    def the_repository(self, *, name: str, suite_naming: SuiteNaming) -> TargetRepository:
        """The repository these settings describe. `name` is its host's adapter's
        to declare and `suite_naming` the root's to choose, so both are handed
        over."""
        return TargetRepository(name=name,
                                deployed_branch=self.deployed_branch,
                                source_paths=self.service_source_paths,
                                suite_naming=suite_naming)
