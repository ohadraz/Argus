"""The repository a service is held in, as Code-Fix reads it.

One file, one branch and one commit of it, named the same in the loop's tests
and the opening message's - and the commit the fix is read at beside the
revision that ran, which are never the same one.
"""

from __future__ import annotations

from target_repository import PYTEST_COLLECTS, SuiteNaming, TargetRepository

SOME_PATH = "src/io_shop/spend_summary.py"
SOME_REVISION_THAT_RAN = "53f02e9f6cb774f7f5869637bcc879941dcbc82d"
# The branch a fix is cut from and proposed onto, as a deployment names it.
SOME_DEPLOYED_BRANCH = "main"
# Where the branch a fix is cut from points, as the read tier answers it.
SOME_HEAD_OF_THE_BRANCH = "8c1d4b07a2e95f3360d1c4e8b7a9f20e51d6c3a4"


def some_repository(base_branch: str = SOME_DEPLOYED_BRANCH,
                    named_by: tuple[str, ...] = PYTEST_COLLECTS,
                    name: str = "dont-care/repository",
                    source_paths: tuple[str, ...] = ()) -> TargetRepository:
    """The repository a service is held in, as a fix reads it: the branch it is cut
    from, what its test files are named by, and which of its directories are the
    service - none named, unless a case is about them."""
    return TargetRepository(name=name,
                            deployed_branch=base_branch,
                            source_paths=source_paths,
                            suite_naming=SuiteNaming(named_by))
