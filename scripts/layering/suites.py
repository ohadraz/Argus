"""That the suites keep to the contracts, which see no suite."""
import ast
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from scripts.layering.contracts import AUTONOMY_CONTRACT, the_autonomy_contract
from scripts.layering.reading import the_module_imported_by
from scripts.layering.workspace import (
    MODULES,
    REPOSITORY,
    every_suite_file,
    is_within,
    the_module_named_by,
    the_module_tested_by,
)


def _the_packages_named_by(path: Path) -> list[tuple[int, str]]:
    """The top-level package of everything this file imports, however it does it.

    Both spellings, because both reach: `import investigation_agent` and
    `from investigation_agent.reasoning import ...` are the same edge, and the
    one that actually appeared in this workspace was the second.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return []  # not this guard's complaint; ruff and mypy both say so first

    named: list[tuple[int, str]] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module is not None and not node.level:
            named.append((node.lineno, node.module.partition(".")[0]))
        elif isinstance(node, ast.Import):
            named.extend((node.lineno, alias.name.partition(".")[0])
                         for alias in node.names)

    return named


def the_suites_keep_the_agents_apart(independent: set[str]) -> None:
    """Refuses a suite that borrows from an agent its module does not know.

    The other half of the independence contract, applied where the contract
    cannot see. import-linter analyzes `root_packages`, and a test package is
    not one - so an agent's suite could build its doubles out of a sibling
    agent's code and the contract would hold while the double modelled a shape
    the real collaborator does not have. That is not hypothetical: it is how
    this rule came to be written.

    Only the suites of the independent modules are walked, so `orchestrator`'s
    - which imports four agents legitimately, because delegating to them is
    what it does - is outside this by construction rather than by exemption.
    """
    borrowed = [
        (path, lineno, named, whose)
        for whose in sorted(independent)
        for path in sorted((MODULES / whose / "tests").rglob("*.py"))
        for lineno, named in _the_packages_named_by(path)
        if named in independent - {whose}
    ]

    if borrowed:
        print(
            "these suites reach into an agent their own module does not know:\n"
            + "\n".join(
                f"  {path.relative_to(REPOSITORY).as_posix()}:{lineno} -> {named}"
                f"\n      {whose} is independent of it"
                for path, lineno, named, whose in borrowed
            )
            + "\nWhat two agents both need belongs in the narrowest package"
            " that names its purpose.",
            file=sys.stderr
        )
        sys.exit(1)


def the_suites_reaching_past(contract: Mapping[str, Any],
                             suites: Mapping[str, str]) -> list[tuple[str, int, str]]:
    """Every place a suite imports what a `forbidden` contract forbids it, as
    the suite, the line and the forbidden module.

    `contract` is the contract as `pyproject.toml` declares it, and `suites` each
    suite file's source keyed by its dotted name (`orchestrator_test.walk.test_gating`).
    A suite is held to its own module's allowance, as the rule of the doors holds
    it: `orchestrator_test` to `orchestrator`'s, `apps_test.worker` to
    `apps.worker`'s, since a test of a module does what that module may. A suite
    of no module - the root `tests/`, `scripts/` - has no allowance at all. An
    allowance is an `ignore_imports` line naming the forbidden module, its
    importer read as import-linter reads it: a name is that module alone, `*`
    any one name and `**` any one or more.

    Importing is what import-linter counts as one: `import m`, `from m import x`
    and `from <package of m> import <m's own name>`, of the forbidden module or
    anything beneath it, deferred imports included. A relative spelling is
    resolved against the suite's own name, which is how one is read in the
    source tree too.

    Empty where every suite keeps to the contract.
    """
    forbidden = [str(module) for module in contract.get("forbidden_modules", [])]
    allowed: dict[str, list[re.Pattern[str]]] = {module: [] for module in forbidden}

    for allowance in contract.get("ignore_imports", []):
        importer, _, imported = str(allowance).partition("->")

        if imported.strip() in allowed:
            allowed[imported.strip()].append(_the_importers_matched_by(importer.strip()))

    return sorted({
        (suite, lineno, module)
        for suite, source in suites.items()
        for lineno, named in _the_modules_named_in(source, suite)
        for module in forbidden
        if is_within(named, [module])
        and not any(importers.fullmatch(the_module_tested_by(suite))
                    for importers in allowed[module])
    })


def _the_importers_matched_by(importer: str) -> re.Pattern[str]:
    """An `ignore_imports` importer as import-linter matches it: a name is that
    module alone, `*` stands for any one name and `**` for any one or more."""
    one = r"[^.]+"

    return re.compile(r"\.".join(
        rf"{one}(?:\.{one})*" if part == "**" else one if part == "*" else re.escape(part)
        for part in importer.split(".")
    ))


def _the_modules_named_in(source: str, importer: str) -> list[tuple[int, str]]:
    """Every module this source imports, as the line and the dotted name.

    `from p import x` names both `p` and `p.x`, since `x` may be a module of `p`
    - the spelling import-linter reads as importing it. `importer` is the
    source's dotted name, against which a relative import is resolved.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []  # not this guard's complaint; ruff and mypy both say so first

    named: list[tuple[int, str]] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported = the_module_imported_by(node, importer)
            named.append((node.lineno, imported))
            named.extend((node.lineno, f"{imported}.{alias.name}") for alias in node.names)
        elif isinstance(node, ast.Import):
            named.extend((node.lineno, alias.name) for alias in node.names)

    return named


def the_suites_keep_to_the_autonomy_contract() -> None:
    """Refuses a suite that imports the autonomy policy its module may not.

    The contract's other half, applied where it cannot see: import-linter
    analyzes `root_packages`, and neither a test package nor a double is in it -
    so without this a suite of the web app, or a double, could import
    `mitigation.autonomy` with every contract green. The files are those held to
    the packages' doors.
    """
    paths = {the_module_named_by(path.relative_to(REPOSITORY)): path
             for path in every_suite_file()}
    reached = the_suites_reaching_past(
        the_autonomy_contract(),
        {suite: path.read_text(encoding="utf-8") for suite, path in paths.items()}
    )

    if reached:
        print(
            "these suites import the autonomy policy, which their module may not:\n"
            + "\n".join(
                f"  {paths[suite].relative_to(REPOSITORY).as_posix()}:{lineno} -> {module}"
                for suite, lineno, module in reached
            )
            + f"\nWho may is the contract's [{AUTONOMY_CONTRACT}] allowances.",
            file=sys.stderr
        )
        sys.exit(1)
