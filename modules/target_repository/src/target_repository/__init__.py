"""The Target Service's repository, as Argus reads it.

Which branch is the deployed one, which of the repository's directories hold
the service, and which ways its code is searched - one declaration
(`RepositorySettings`), read by Code-Fix in the worker, the index in its own
process, the read tier and the web process, which agree on the repository only
by reading the same one. Beside it, what that declaration means:
`belongs_to_the_service` says which paths are in scope, and `CodeSearch` which
ways of finding code there are. It knows only the kernel, so naming it installs
no database, HTTP client or vector store. A caller names this package and
nothing under it.
"""

from target_repository.code_search import (
    CodeSearch,
)
from target_repository.settings import (
    RepositorySettings,
)
from target_repository.source_scope import (
    SCOPE_SEPARATOR,
    belongs_to_the_service,
    the_prefixes_of,
)

__all__ = [
    "SCOPE_SEPARATOR",
    "CodeSearch",
    "RepositorySettings",
    "belongs_to_the_service",
    "the_prefixes_of"
]
