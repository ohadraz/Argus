"""Which of a repository's files are tests, by the names its suite is collected
under.

One rule in one place: Code-Fix asks it of a patch it is sent, to know whether
the patch brought its test, and the read tier asks it of a patch whose fields it
reads, because a test's keywords build fixtures rather than write the service's
fields. Two copies of it are two chances to disagree.

By name rather than by place: where a repository keeps its tests is its own
business, and the name is what the runner itself goes by. The patterns are a
value and not a rule written here, because the name is the repository's to
choose too.
"""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Final

# What pytest collects as a test file when nothing tells it otherwise.
PYTEST_COLLECTS: Final = ("test_*.py", "*_test.py")


@dataclass(frozen=True)
class SuiteNaming:
    """The patterns a repository's test files are named by, as its runner is
    configured with them - pytest's `python_files`, for one.

    The first is the one a new test is asked for under (`a_new_test_is_named`),
    so the order is the repository's preference. None at all is refused: nothing
    would ever be a test, and every fix would be sent back for want of one.
    """

    patterns: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.patterns:
            raise ValueError("a suite's naming holds at least one pattern, and this holds none")

    @property
    def a_new_test_is_named(self) -> str:
        """The pattern whoever writes a new test is told to name its file by."""
        return self.patterns[0]

    def is_a_test_file(self, path: str) -> bool:
        """Whether `path` names a file the suite is collected from.

        Its case counts whatever the machine, as it does in the repository.
        """
        name = path.rsplit("/", 1)[-1]

        return any(fnmatchcase(name, pattern) for pattern in self.patterns)
