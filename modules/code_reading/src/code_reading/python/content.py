"""What the text written for a file is: Python at all, and a word standing in for
the file rather than the file.

Parsing is the whole of the evidence, and it is not enough for both. `PLACEHOLDER`,
offered as the whole new contents of a module, parses: a bare name is valid
Python. What gives it away is that a module somebody wrote always *does*
something - an import, a definition, an assignment. A module that is nothing but
bare expressions is an elision, and a docstring is the one exception, because a
package's own file is often that and nothing else. That is the whole line between
the two, and it is the reason what a module has is asked for, rather than how
short it is: a length is a number somebody would have to defend.
"""

from __future__ import annotations

import ast

from code_reading.python.reading import read


def is_source(content: str) -> bool:
    """Whether `content` is Python, whatever it says."""
    return read(content) is not None


def is_a_placeholder(content: str) -> bool:
    """Whether `content` is a module of nothing but bare expressions - `PLACEHOLDER`,
    `TODO`, `...` - other than strings standing alone.

    One of comments, a docstring where a module was, and nothing at all are each a
    file somebody could mean, and are none. Nor is what cannot be read."""
    file = read(content)

    return (file is not None
            and all(isinstance(statement, ast.Expr) for statement in file.tree.body)
            and not all(_is_a_string(statement) for statement in file.tree.body))


def is_one_bare_word(content: str) -> bool:
    """Whether `content` is one name and nothing else, comments aside.

    For a file that is not Python, where bare expressions say nothing: a list of
    requirements reads as those too, and is a file somebody wrote."""
    file = read(content)

    return (file is not None and len(file.tree.body) == 1
            and isinstance(only := file.tree.body[0], ast.Expr)
            and isinstance(only.value, ast.Name))


def _is_a_string(statement: ast.stmt) -> bool:
    """Whether a statement is a string standing alone, as a docstring does."""
    return (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant)
            and isinstance(statement.value.value, str))
