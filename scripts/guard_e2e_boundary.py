#!/usr/bin/env python3
"""
Fails if any test under modules/*/tests/ or test_support/*/tests/ carries the
`e2e` pytest marker, or if any test in the repository, root tests/ included,
does not carry exactly one tier's marker.

e2e tests need the full docker-compose stack, which only `uv run python -m nox -s e2e` brings
up - and only for the root `tests/e2e/` directory. And a push selects each
module's tests by tier, so one with no tier is passed over without a word.
pytest itself refuses a misspelled marker (`--strict-markers`); a missing one,
or two, only this sees. It reads the tests written in a test file, at module
level or in a `Test*` class. See CLAUDE.md's pytest markers convention.
"""
import ast
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

REPO_ROOT = Path(__file__).resolve().parent.parent

E2E = "e2e"

# What pytest collects tests from, by its own default.
TEST_FILES = ("test_*.py", "*_test.py")


class MarkedTest(NamedTuple):
    """One test, and every mark that reaches it."""

    name: str
    line: int
    marks: frozenset[str]


def _mark_name(expr: ast.expr) -> str | None:
    """If `expr` is `pytest.mark.<name>` or `mark.<name>` (bare or called), return `<name>`."""
    target = expr.func if isinstance(expr, ast.Call) else expr
    if not isinstance(target, ast.Attribute):
        return None
    base = target.value
    is_pytest_mark = isinstance(base, ast.Attribute) and base.attr == "mark"
    is_bare_mark = isinstance(base, ast.Name) and base.id == "mark"
    return target.attr if (is_pytest_mark or is_bare_mark) else None


def _names_of(marks: list[ast.expr]) -> frozenset[str]:
    return frozenset(name for mark in marks if (name := _mark_name(mark)) is not None)


def _marks_assigned_in(body: list[ast.stmt]) -> frozenset[str]:
    """The marks a `pytestmark` in this module or class body puts on its tests."""
    assigned: frozenset[str] = frozenset()

    for node in body:
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        if any(isinstance(target, ast.Name) and target.id == "pytestmark" for target in targets):
            marks = value.elts if isinstance(value, ast.List | ast.Tuple) else [value]
            assigned |= _names_of(marks)

    return assigned


def _tests_in(body: list[ast.stmt], inherited: frozenset[str]) -> Iterator[MarkedTest]:
    """Every test in a module's or a class's body, a class's marks being its tests' too."""
    reaching = inherited | _marks_assigned_in(body)

    for node in body:
        if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            yield from _tests_in(node.body, reaching | _names_of(node.decorator_list))
        elif (isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
              and node.name.startswith("test")):
            yield MarkedTest(node.name, node.lineno, reaching | _names_of(node.decorator_list))


def tests_in(test_file: Path) -> list[MarkedTest]:
    """Every test `test_file` holds, with the marks on it, its class and its module."""
    tree = ast.parse(test_file.read_text(encoding="utf-8"), filename=str(test_file))

    return list(_tests_in(tree.body, frozenset()))


def the_tiers() -> frozenset[str]:
    """The markers the root pyproject.toml declares, which are the tiers."""
    config = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    declared = config["tool"]["pytest"]["ini_options"]["markers"]

    return frozenset(marker.split(":")[0].strip() for marker in declared)


def _test_files_under(tree: Path) -> set[Path]:
    """Every file under `tree` pytest collects, once each."""
    return {test_file for named in TEST_FILES for test_file in tree.glob(f"**/{named}")}


def main() -> None:
    tiers = the_tiers()
    in_members = [
        test_file
        for members in ("modules", "test_support")
        for tests in (REPO_ROOT / members).glob("*/tests")
        for test_file in sorted(_test_files_under(tests))
    ]
    at_the_root = sorted(_test_files_under(REPO_ROOT / "tests"))
    found = {test_file: tests_in(test_file) for test_file in in_members + at_the_root}

    misplaced = [
        f"{test_file.relative_to(REPO_ROOT)}:{test.line}"
        for test_file in in_members
        for test in found[test_file]
        if E2E in test.marks
    ]
    not_in_one_tier = [
        f"{test_file.relative_to(REPO_ROOT)}:{test.line} {test.name}: "
        f"{', '.join(sorted(test.marks & tiers)) or 'none'}"
        for test_file, tests in found.items()
        for test in tests
        if len(test.marks & tiers) != 1
    ]

    if misplaced:
        print(
            "e2e-marked tests found inside a module's tests/ - not allowed.\n"
            "Only `uv run python -m nox -s e2e` brings up docker-compose, "
            "and only for root tests/e2e/.\n"
            "Move these to tests/e2e/ instead:\n" + "\n".join(f"  {v}" for v in misplaced),
            file=sys.stderr
        )
    if not_in_one_tier:
        print(
            "Every test carries exactly one tier's marker "
            f"({', '.join(sorted(tiers))}), and these do not:\n"
            + "\n".join(f"  {v}" for v in not_in_one_tier),
            file=sys.stderr
        )
    if misplaced or not_in_one_tier:
        sys.exit(1)

    print(f"{sum(len(tests) for tests in found.values())} tests, each in one tier.")


if __name__ == "__main__":
    main()
