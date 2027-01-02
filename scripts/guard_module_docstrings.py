#!/usr/bin/env python3
"""
Fails if a module's prose sits below its imports instead of above them.

A string on its own line is a docstring only as the *first* statement in the
file. Written after the imports it is a no-op expression: `__doc__` is `None`,
and `help()`, pydoc, and every editor hover show a module that says nothing
about itself. The prose reads correctly in the file and is invisible everywhere
else, which is the worst way for documentation to be wrong.

Narrow on purpose. This asks only whether a file that *has* written its prose
put it where anything can read it - it never asks for prose that was not
written. Ruff's D100 is the other question, and the wrong one here: most
modules in this repo are a type or two whose own docstrings say everything,
and demanding a header on each would buy filler.

It also prints how many of the modules' functions carry a docstring that is long
and longer than their code, and never fails on it. A long docstring is not wrong by
itself, but a count going up is rules being written where the spec should hold them.
"""
import ast
import subprocess
import sys
from pathlib import Path
from typing import Final

A_LONG_DOCSTRING: Final = 15


def stray_string_lines(source_file: Path) -> list[int]:
    """Returns the lines of `source_file` holding a string that says nothing.

    A free-standing string anywhere in the module body, except the docstring
    itself. A file that already has a docstring and a second string later is
    reported too: that second one is a section note, and a note belongs in a
    comment where it cannot be mistaken for the module's description.
    """
    tree = ast.parse(source_file.read_text(encoding="utf-8"), filename=str(source_file))
    has_docstring = ast.get_docstring(tree) is not None

    return [
        node.lineno
        for index, node in enumerate(tree.body)
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
        and not (has_docstring and index == 0)
    ]


def the_repositorys_python_files(repo_root: Path) -> list[Path]:
    """Every Python file the repository holds or is about to: tracked, or
    untracked and not ignored - as git sees them, so an ignored folder of
    someone's local copies (a virtualenv, a reviewer's captures of another
    repository) is never read as this repository's code. A tracked file
    deleted from the working tree is left out: there is nothing to read."""
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", "*.py"],
        cwd=repo_root, capture_output=True, text=True, check=True
    ).stdout

    return sorted(repo_root / name for name in set(listed.split("\0"))
                  if name and (repo_root / name).is_file())


def docstrings_longer_than_their_code(source_file: Path) -> int:
    """How many functions in `source_file` have a docstring of `A_LONG_DOCSTRING` lines
    or more that is longer than their code. Blank lines and comments are not code, and
    neither is the signature."""
    text = source_file.read_text(encoding="utf-8")
    lines = text.splitlines()
    functions = [node for node in ast.walk(ast.parse(text, filename=str(source_file)))
                 if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                 and ast.get_docstring(node) is not None]

    return sum(
        A_LONG_DOCSTRING <= _lines_of(function.body[0]) > _lines_of_code(function, lines)
        for function in functions
    )


def _lines_of(node: ast.stmt) -> int:
    return (node.end_lineno or node.lineno) - node.lineno + 1


def _lines_of_code(function: ast.FunctionDef | ast.AsyncFunctionDef, lines: list[str]) -> int:
    body = lines[function.body[0].end_lineno:function.end_lineno]

    return sum(1 for line in body if line.strip() and not line.lstrip().startswith("#"))


def _is_a_modules_source(source_file: Path, repo_root: Path) -> bool:
    parts = source_file.relative_to(repo_root).parts

    return parts[0] == "modules" and parts[2:3] == ("src",)


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    source_files = the_repositorys_python_files(repo_root)

    print(
        f"Functions whose docstring is {A_LONG_DOCSTRING} lines or more and longer than "
        "their code: "
        + str(sum(docstrings_longer_than_their_code(source_file) for source_file in source_files
                  if _is_a_modules_source(source_file, repo_root)))
    )

    violations = [
        f"{source_file.relative_to(repo_root).as_posix()}:{lineno}"
        for source_file in source_files
        for lineno in stray_string_lines(source_file)
    ]

    if violations:
        print(
            "Module prose found below the imports, where nothing can read it.\n"
            "A string is a docstring only as the file's first statement; "
            "anywhere else `__doc__` stays None.\n"
            "Move it to the top of the file, or make it a # comment if it is a "
            "note rather than the module's description:\n"
            + "\n".join(f"  {violation}" for violation in violations),
            file=sys.stderr
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
