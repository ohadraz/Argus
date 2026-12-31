"""The definitions of a Python file, as everything here that compares two texts of one
walks them.

One under an `if` or a `try` is a definition of the module or the class all the same:
which branch runs is not something the text says. What a function defines inside itself
is its body.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator, Sequence

from code_reading.python.reading import DEFINITIONS, FUNCTIONS, ADefinition


def definitions_in(statements: Sequence[ast.stmt],
                    within: str = "") -> Iterator[tuple[str, ADefinition]]:
    """Each function and class `statements` define, with its name, a class before
    what its body defines - under an `if` or a `try` included. What a function defines
    inside itself is its body."""
    for within_it, statement in statements_of(statements, within):
        if isinstance(statement, DEFINITIONS):
            yield f"{within_it}{statement.name}", statement


def statements_of(statements: Sequence[ast.stmt],
                   within: str = "") -> Iterator[tuple[str, ast.stmt]]:
    """Each of `statements` and every statement inside it, in the order the text has
    them, each with the class it is in as a name in it opens - "Ledger.", and nothing
    outside any. What a function holds is its body, and is not walked.

    With a stack of its own: each `elif` is a level deeper than the one before it, and
    the parser reads more of them than Python calls deep."""
    to_walk = [(within, statement) for statement in reversed(statements)]

    while to_walk:
        around, statement = to_walk.pop()
        yield around, statement

        if isinstance(statement, ast.ClassDef):
            around, inside = f"{around}{statement.name}.", statement.body
        elif isinstance(statement, FUNCTIONS):
            continue
        else:
            inside = _statements_inside(statement)

        to_walk += [(around, each) for each in reversed(inside)]


def names_assigned_by(statement: ast.Assign | ast.AnnAssign | ast.TypeAlias) -> list[str]:
    """Each plain name an assignment gives a value or a type, unpacked ones
    included."""
    targets = (statement.targets if isinstance(statement, ast.Assign)
               else [statement.name if isinstance(statement, ast.TypeAlias) else statement.target])

    return [node.id for target in targets for node in ast.walk(target)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)]


def _statements_inside(statement: ast.stmt) -> list[ast.stmt]:
    """The statements a compound statement holds, every branch of it - none for
    a simple one."""
    inside: list[ast.stmt] = []

    for child in ast.iter_child_nodes(statement):
        if isinstance(child, ast.stmt):
            inside.append(child)
        elif isinstance(child, ast.ExceptHandler | ast.match_case):
            inside.extend(child.body)

    return inside
