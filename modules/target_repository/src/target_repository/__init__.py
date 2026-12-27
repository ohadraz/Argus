"""The repositories that hold the services Argus is on call for, as it reads them.

Which repository holds a service, which branch of it is deployed, which of its
directories are the service, what its tests are named by, and which ways code is
searched - one declaration (`RepositorySettings`), read by Code-Fix in the worker,
the index in its own process, the read and the write tier and the webhook process,
which agree on a repository only by reading the same one. Beside it, what that
declaration means: `TargetRepository` is one repository with all of that said of
it, which `RepositoryOf` answers with for a service, or with none;
`belongs_to_the_service` says which paths are in scope, `SuiteNaming` which files
are tests, and `CodeSearch` which ways of finding code there are.
`the_repository_holding` is for a caller that can do nothing without a repository,
and raises `NoRepositoryDeclared` where Argus was given none.
The package knows only the kernel, so depending on it installs no database, HTTP
client or vector store. A caller names this package and nothing under it.
"""

from target_repository.code_search import (
    CodeSearch,
)
from target_repository.repository import (
    DECLARED_IN,
    NoRepositoryDeclared,
    RepositoryOf,
    TargetRepository,
    the_repository_holding,
)
from target_repository.settings import (
    DeclaredRepository,
    RepositorySettings,
)
from target_repository.source_scope import (
    belongs_to_the_service,
    the_directories_of,
    the_prefixes_of,
)
from target_repository.suite_naming import (
    PYTEST_COLLECTS,
    SuiteNaming,
)

__all__ = [
    "DECLARED_IN",
    "PYTEST_COLLECTS",
    "CodeSearch",
    "DeclaredRepository",
    "NoRepositoryDeclared",
    "RepositoryOf",
    "RepositorySettings",
    "SuiteNaming",
    "TargetRepository",
    "belongs_to_the_service",
    "the_directories_of",
    "the_prefixes_of",
    "the_repository_holding"
]
