"""What the read tier's suites hand its tools, shared by every file that needs one."""

from __future__ import annotations

from typing import Final

from target_repository import PYTEST_COLLECTS, SuiteNaming, TargetRepository

PYTEST_S_NAMING: Final = SuiteNaming(PYTEST_COLLECTS)


def a_repository(name: str = "dont-care/repository",
                 source_paths: tuple[str, ...] = (),
                 suite_naming: SuiteNaming = PYTEST_S_NAMING) -> TargetRepository:
    """The repository a service is held in, and the scope it is read under.

    One for both ways of searching it, so a file one channel will not answer
    from is a file the other will not either.

    `source_paths` says which directories hold the service itself. None at all is
    the whole repository, which is right whenever the repository is nothing but
    the service.
    """
    return TargetRepository(name=name,
                            deployed_branch="dont-care-branch",
                            source_paths=source_paths,
                            suite_naming=suite_naming)
