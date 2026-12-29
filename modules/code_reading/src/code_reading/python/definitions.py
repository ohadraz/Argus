"""What a Python file defines: where each definition is, and what it is called.

Two readings, and they stay two. A file is cut at the definitions directly in the
module or in a class: a function's own stay inside it, since an inner helper read
alone is a helper with no caller, and one under an `if` stays with the lines
around it. A name is looked for at any depth: whoever names an inner helper names
code of that file all the same.
"""

from __future__ import annotations

import ast
from collections.abc import Sequence

from code_reading.language import Definition
from code_reading.python.reading import DEFINITIONS, ADefinition, read, where_it_starts


def definitions_directly_in(source: str) -> list[Definition] | None:
    """Every function and class directly in the module, in its order, a class with
    those directly in it - `None` where `source` cannot be read.

    `None` rather than an empty list, because the two mean opposite things: a module
    with no definitions in it, and a text that is no module."""
    file = read(source)

    return None if file is None else _directly_in(file.tree.body)


def names_defined_in(source: str) -> list[str] | None:
    """The name of every function and class `source` defines, at any depth, once
    each and unqualified - `None` where it cannot be read."""
    file = read(source)

    return None if file is None else list(dict.fromkeys(
        node.name for node in ast.walk(file.tree) if isinstance(node, DEFINITIONS)
    ))


def _directly_in(body: Sequence[ast.stmt], qualifier: str = "") -> list[Definition]:
    return [_a_definition_of(node, qualifier) for node in body if isinstance(node, DEFINITIONS)]


def _a_definition_of(node: ADefinition, qualifier: str) -> Definition:
    """A definition with its span, its qualified name and its signature: from its
    first decorator through the line before its body - the whole of its first line
    where the body shares it.

    The body begins at its first statement's own first line, decorators included: a
    class opening with `@property` would otherwise carry the decorator in its
    signature, as though the class were that property."""
    name = f"{qualifier}{node.name}"
    opening = node.body[0]
    body_starts = where_it_starts(opening) if isinstance(opening, DEFINITIONS) else opening.lineno

    return Definition(
        name=name,
        first_line=where_it_starts(node),
        last_line=node.end_lineno or node.lineno,
        signature_last_line=max(body_starts - 1, node.lineno),
        within=tuple(_directly_in(node.body, f"{name}.")) if isinstance(node, ast.ClassDef) else ()
    )
