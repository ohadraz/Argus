"""The Target Service's repository, as Argus reads it.

Which branch is the deployed one, which of the repository's directories hold
the service, and which ways its code is searched - one declaration
(`RepositorySettings`), read by Code-Fix in the worker, the index in its own
process, the read and the write tier and the web process, which agree on the
repository only by reading the same one. Beside it, what that declaration means:
`belongs_to_the_service` says which paths are in scope, and `CodeSearch` which
ways of finding code there are. `SuiteNaming` says which of its files are tests,
and `TargetRepository` is one repository with all of that said of it - which
`RepositoryOf` answers with, for a service.
The package knows only the kernel, so depending on it installs no database, HTTP
client or vector store. A caller names this package and nothing under it.
"""

from target_repository.code_search import (
    CodeSearch,
)
from target_repository.repository import (
    RepositoryOf,
    TargetRepository,
)
from target_repository.settings import (
    RepositorySettings,
)
from target_repository.source_scope import (
    SCOPE_SEPARATOR,
    belongs_to_the_service,
    the_prefixes_of,
)
from target_repository.suite_naming import (
    PYTEST_COLLECTS,
    SuiteNaming,
)

__all__ = [
    "PYTEST_COLLECTS",
    "SCOPE_SEPARATOR",
    "CodeSearch",
    "RepositoryOf",
    "RepositorySettings",
    "SuiteNaming",
    "TargetRepository",
    "belongs_to_the_service",
    "the_prefixes_of"
]
