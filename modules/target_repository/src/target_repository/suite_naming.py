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

# What divides a path's parts, and what no part of a repository's path is: empty,
# or a step to here or above.
_SEPARATOR: Final = "/"
_NO_PART_OF_A_PATH: Final = frozenset({"", ".", ".."})

# What another system divides a path's parts with, and no repository does.
_ANOTHER_SEPARATOR: Final = "\\"

# The directory a repository is checked out into. A runner matches where a file is
# on its machine, so there is always one above the repository's root, and a pattern
# may ask for one (`*/checks/*.py`). Spelled as no pattern may be, so that only a
# wildcard is ever matched by it.
_WHERE_IT_IS_CHECKED_OUT: Final = _ANOTHER_SEPARATOR


@dataclass(frozen=True)
class SuiteNaming:
    """The patterns a repository's test files are named by, as its runner is
    configured with them - pytest's `python_files`, for one.

    The first is the one a new test is asked for under (`a_new_test_is_named`),
    so the order is the repository's preference. None at all is refused: nothing
    would ever be a test, and every fix would be sent back for want of one. So is
    one that no file could match - blank, with a space at either end, with a part no
    path has or divided by a backslash - since the tests it was meant to name would
    be taken for code, and nothing would say so.
    """

    patterns: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.patterns:
            raise ValueError("a suite's naming holds at least one pattern, and this holds none")

        for pattern in self.patterns:
            if _matches_nothing(pattern):
                raise ValueError(f"no file in a repository could match the pattern [{pattern}]")

    @property
    def a_new_test_is_named(self) -> str:
        """The pattern whoever writes a new test is told to name its file by."""
        return self.patterns[0]

    def is_a_test_file(self, path: str) -> bool:
        """Whether `path`, from the repository's root, names a file the suite is
        collected from.

        Its case counts whatever the machine, as it does in the repository.
        """
        return any(_matches(path, pattern) for pattern in self.patterns)


def _matches_nothing(pattern: str) -> bool:
    """Whether `pattern` is one no file in a repository could be named by."""
    return (pattern != pattern.strip()
            or _ANOTHER_SEPARATOR in pattern
            or any(part.strip() in _NO_PART_OF_A_PATH for part in pattern.split(_SEPARATOR)))


def _matches(path: str, pattern: str) -> bool:
    """Whether `path` is one `pattern` names, asked as pytest asks it: a pattern
    that holds a directory of the whole path, at whatever depth, and any other of
    the file's name alone."""
    if _SEPARATOR in pattern:
        checked_out = f"{_SEPARATOR}{_WHERE_IT_IS_CHECKED_OUT}{_SEPARATOR}{path}"

        return fnmatchcase(checked_out, f"*{_SEPARATOR}{pattern}")

    return fnmatchcase(path.rsplit(_SEPARATOR, 1)[-1], pattern)
