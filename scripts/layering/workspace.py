"""Where the workspace keeps what the rules read - its packages, its suites and
its processes' roots - and how each is named.
"""
import re
from collections.abc import Iterable
from pathlib import Path, PurePath

from grimp import ImportGraph

REPOSITORY = Path(__file__).resolve().parent.parent.parent
MODULES = REPOSITORY / "modules"

KERNEL = "core"

# What a module's suite package is named after it: `orchestrator_test` is
# `orchestrator`'s.
SUITE_SUFFIX = "_test"

# The package every process's root lives in, its configuration, and how a
# workspace package is named as a distribution.
APPS = "apps"
APPS_CONFIGURATION = MODULES / APPS / "pyproject.toml"
WORKSPACE_DISTRIBUTION = "argus-"

# Where the adapter that several roots build is chosen, once for all of them. In
# the roots' package and no root: it is no process, has no extra, and runs in
# whichever process imports it.
WHERE_ADAPTERS_ARE_CHOSEN = f"{APPS}.adapters"

# Where what several processes do alike as they start is, once for all of them. No
# root either, for the same reasons, and it chooses no vendor.
WHERE_STARTS_ARE_SHARED = f"{APPS}.starting"

# The two of them: what is beneath `apps` and is no process's root.
WHERE_ROOTS_SHARE = frozenset({WHERE_ADAPTERS_ARE_CHOSEN, WHERE_STARTS_ARE_SHARED})

# The last part of a port's dotted name - `deployment_platform.port` - which is
# what every module outside its package reads, and so where a vendor's shape
# would travel past the adapter without any vendor's name to give it away.
PORT = "port"


def the_module_named_by(path: PurePath) -> str:
    """The dotted name a file the suite rules read is imported as, by its path
    from the repository's root: from its package's root under `<module>/tests/`
    or `test_support/<module>/src/`, and from the repository's for the root
    `tests/` and `scripts/`."""
    whose = _whose_file(path)
    parts = path.parts if whose is None else whose[1]

    return ".".join([*parts[:-1], PurePath(parts[-1]).stem])


def _whose_file(path: PurePath) -> tuple[str, tuple[str, ...]] | None:
    """The module a file belongs to and its path beneath that module's package
    root, or `None` for a file of no module's."""
    parts = path.parts

    if len(parts) > 3 and (parts[0], parts[2]) in (("modules", "tests"),
                                                    ("test_support", "tests"),
                                                    ("test_support", "src")):
        return parts[1], parts[3:]

    return None


def every_suite_file() -> list[Path]:
    """Every file that does not ship and is held to the packages' doors.

    `scripts/` and the doubles' and testkits' own code in `test_support/` are
    here too. Neither is a suite, but both are trees import-linter never sees -
    `root_packages` names no package of `test_support/` - and a rule that held
    everywhere except where nothing checks is the rule already described in
    `CLAUDE.md` and not enforced.
    """
    return [
        path
        for path in [
            *sorted((REPOSITORY / "tests").rglob("*.py")),
            *sorted((REPOSITORY / "scripts").rglob("*.py")),
            *sorted(REPOSITORY.glob("modules/*/tests/**/*.py")),
            *sorted(REPOSITORY.glob("test_support/*/tests/**/*.py")),
            *sorted(REPOSITORY.glob("test_support/*/src/**/*.py"))
        ]
    ]


def the_module_tested_by(suite: str) -> str:
    """The module a suite file stands beside: `apps_test.worker.test_assembling`
    for `apps.worker.test_assembling`, and a file of no module's suite as itself."""
    package, dot, rest = suite.partition(".")

    return f"{package.removesuffix(SUITE_SUFFIX)}{dot}{rest}"


def is_within(module: str, packages: Iterable[str]) -> bool:
    """Whether `module` is one of `packages` or anything beneath one."""
    return any(module == package or module.startswith(f"{package}.") for package in packages)


def the_shipped_modules() -> dict[str, Path]:
    """Every module that ships, by its dotted name: the source trees under
    `modules/`, and not their suites - a suite builds admissions to hand the
    code it tests, and ships nothing."""
    return {
        ".".join(path.relative_to(MODULES / path.relative_to(MODULES).parts[0] / "src")
                 .with_suffix("").parts): path
        for path in sorted(MODULES.glob("*/src/**/*.py"))
    }


def the_distribution_named_by(requirement: str) -> str:
    """The distribution a requirement installs, without its extras, version or
    marker."""
    return re.split(r"[\[<>=!~;\s]", requirement.strip(), maxsplit=1)[0]


def the_roots_in(graph: ImportGraph) -> set[str]:
    """Every module of a process's root: those beneath `apps`, but for what roots
    share, which is no process."""
    beneath = graph.find_descendants(APPS) if APPS in graph.modules else set()

    return {module for module in beneath
            if not is_within(module, WHERE_ROOTS_SHARE)}
