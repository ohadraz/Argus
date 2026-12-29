"""The repositories a deployment declares, for the cases about how many services it
watches."""

from __future__ import annotations

from argus_testkit import as_handed
from target_repository import CodeSearch, DeclaredRepository, RepositorySettings

SOME_SERVICE = "kukibuki-service"
SOME_OTHER_SERVICE = "shuki-service"


def declaring(*services: str,
              searching: CodeSearch = CodeSearch.BOTH) -> RepositorySettings:
    """A deployment that declares these services, each in a repository of its own,
    and searches their code this way."""
    return as_handed(RepositorySettings)(code_search=searching, target_repositories=tuple(
        DeclaredRepository(service=service, repository=f"some-owner/{service}",
                           deployed_branch="main", source_paths=(),
                           test_files=("test_*.py",))
        for service in services
    ))
