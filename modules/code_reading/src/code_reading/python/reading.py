"""A Python file's text and its tree, and which texts have none.

The one place a text is parsed, so that every role says the same of the same
file: what one of them cannot read, none can.
"""

from __future__ import annotations

import ast
import io
from typing import Final, NamedTuple

# How a file some editors write opens: a mark that says how it is encoded and is no
# part of what it says. A file that opens with one is Python, and its text is not.
_A_BYTE_ORDER_MARK: Final = "\ufeff"

# Every way the parser says a text is not one it can read: not Python, not text it
# can encode, and nested deeper than it follows, which it says in two ways.
_CANNOT_BE_READ: Final = (SyntaxError, ValueError, RecursionError, MemoryError)

FUNCTIONS: Final = (ast.FunctionDef, ast.AsyncFunctionDef)
DEFINITIONS: Final = (*FUNCTIONS, ast.ClassDef)

type AFunction = ast.FunctionDef | ast.AsyncFunctionDef
type ADefinition = AFunction | ast.ClassDef


class Read(NamedTuple):
    """A file that was read: its text less a byte-order mark, which is the text
    every position in `tree` counts in, and its tree."""

    text: str
    tree: ast.Module


def read(source: str) -> Read | None:
    """`source` as Python reads it - `None` where it cannot be read, for whatever
    reason the parser gives."""
    text = source.removeprefix(_A_BYTE_ORDER_MARK)

    try:
        return Read(text, ast.parse(text))
    except _CANNOT_BE_READ:
        return None


def the_lines_of(text: str) -> list[str]:
    """A text's lines as the parser counts them, each less its end.

    `str.splitlines` counts others: a form feed between two functions ends a line
    there and none here, so every number after it would name the wrong one."""
    return [line.removesuffix("\n") for line in io.StringIO(text, newline=None)]


def where_it_starts(definition: ADefinition) -> int:
    """The first line of a definition, its decorators included.

    `ast` puts `lineno` on the `def` or the `class`, so the obvious reading silently
    drops whatever is above it - and a route or a fixture cut away from what
    registers it no longer says what it is for."""
    return min([definition.lineno, *(decorator.lineno for decorator in definition.decorator_list)])
