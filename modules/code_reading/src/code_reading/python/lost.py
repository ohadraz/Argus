"""What a replaced Python file no longer holds, read off its tree and the tree of
what is sent in its place.

A patch is whole files, and one sent with its code left out is valid Python that
deletes what it leaves out, be it a whole function, a function's body or a few
lines behind a comment that says they are unchanged: nothing in the patch shows
it, and the file it replaces does. The lines are found by what is missing where a
comment or a bare `...` now stands, and never by what the comment says.

A definition here is one the module or a class makes, under an `if` or a `try`
included: which branch runs is not something the text says. What a function
defines inside itself is its body.
"""

from __future__ import annotations

import ast
import io
import tokenize
from collections.abc import Iterator, Sequence
from difflib import SequenceMatcher
from typing import Final, NamedTuple

from code_reading.python.reading import (
    DEFINITIONS,
    FUNCTIONS,
    ADefinition,
    AFunction,
    Read,
    read,
    the_lines_of,
    where_it_starts,
)

# A package's own file, whose imports are what the package offers.
_A_PACKAGE_S_FILE: Final = "__init__.py"
# What the name of a test starts with, for pytest and unittest alike.
_A_TEST_STARTS_WITH: Final = "test"
# How a function still named, whose body is what was left out, is said.
_ITS_BODY: Final = "{name} (its body)"
# What stands for code nobody wrote out, where it is a line of its own.
_AN_ELLIPSIS: Final = "..."
# How a definition that lost some of its lines that way is said, and such lines where they
# stood in none.
_PART_OF_ITS_BODY: Final = "{name} (part of its body)"
_OUTSIDE_ANY_DEFINITION: Final = "some of the code outside its functions and classes"


def what_it_lost(path: str, *, held: str, sent: str, is_a_test: bool) -> list[str] | None:
    """What the file `held` at `path` no longer holds as `sent`: the names it no
    longer defines, then the functions left with no body, then what lost some of its
    lines behind a comment, each in the order the file held them. Empty where it lost
    nothing, and `None` where either text cannot be read.

    A test file is held to how many tests it has (`is_a_test`), and its helpers are
    its own business. `path` says whether it is a package's own file, which is read
    for what it imports."""
    before, after = read(held), read(sent)

    if before is None or after is None:
        return None

    lost = (_the_tests_lost(before.tree, after.tree) if is_a_test
            else _the_names_lost(before.tree, after.tree, path))
    emptied = _the_functions_emptied(before.tree, after.tree)

    return [*lost, *(_ITS_BODY.format(name=name) for name in emptied),
            *_what_lost_lines_to_a_stand_in(before, after, said=emptied)]


def _the_names_lost(before: ast.Module, after: ast.Module, path: str) -> list[str]:
    """What `before` defines whose name `after` does not bind at all - a class
    alone where the whole of it is gone, without its methods.

    Bound in any way counts as still there: a function that moved to another
    module and is imported back is one its callers still find. An import is not
    itself something a module defines, except in a package's own file, which is
    read for what it imports."""
    bound = set(_names_bound_in(after.body, imports=True, attributes=True))
    defined = dict.fromkeys(_names_bound_in(
        before.body, imports=path.rsplit("/", 1)[-1] == _A_PACKAGE_S_FILE, attributes=False
    ))
    lost = [name for name in defined if name not in bound]

    return [name for name in lost if name.rpartition(".")[0] not in lost]


def _the_tests_lost(before: ast.Module, after: ast.Module) -> list[str]:
    """The tests `before` holds and `after` does not, where `after` holds fewer -
    none where it holds as many: a renamed test is not a lost one."""
    had, has = _tests_in(before), _tests_in(after)

    return [name for name in had if name not in has] if len(has) < len(had) else []


def _the_functions_emptied(before: ast.Module, after: ast.Module) -> list[str]:
    """Each function and method that did something in `before` and in `after` is
    its name alone. Whatever the count of tests, in a test file: a test with no
    body passes. One that was a stub already lost nothing."""
    did, does = _which_functions_do_something(before), _which_functions_do_something(after)

    return [name for name, something in did.items() if something and does.get(name) is False]


def _what_lost_lines_to_a_stand_in(before: Read,
                                   after: Read,
                                   *,
                                   said: Sequence[str]) -> list[str]:
    """Each function and class of `before` some of whose lines are gone from `after`
    where a comment or a bare `...` now stands, but for those `said` already to be left
    with no body - and the file's own lines, said as the file's.

    Line by line over the whole file: a changed stretch whose new side holds one of
    the two, and less code than its old side. So a comment beside a fixed line, a
    removal with no comment, and a line replaced by one with a comment over it are
    none. A rewrite meant to be shorter, with a comment in it, is one, and costs the
    model a turn to say so. A comment over a line that was kept, with a line below
    that one gone, is none either: it is what an ordinary fix looks like.

    One no longer defined is not named here: it is a name lost, or in a test file a
    test renamed."""
    old, new = _lines_of(before.text), _lines_of(after.text)
    spans = list(_definitions_in(before.tree.body))
    still_defined = {name for name, _ in _definitions_in(after.tree.body)}
    lost: dict[str, None] = {}

    for tag, start, end, new_start, new_end in SequenceMatcher(
        None, [line.text for line in old], [line.text for line in new], autojunk=False
    ).get_opcodes():
        was, now = old[start:end], new[new_start:new_end]

        if (tag == "equal" or not any(line.stands_for_code for line in now)
                or _lines_of_code(was) <= _lines_of_code(now)):
            continue

        for number, line in enumerate(was, start=start + 1):
            if not line.is_code:
                continue

            name = _the_definition_at(number, spans)

            if name is None:
                lost[_OUTSIDE_ANY_DEFINITION] = None
            elif name in still_defined and name not in said:
                lost[_PART_OF_ITS_BODY.format(name=name)] = None

    return list(lost)


class _Line(NamedTuple):
    """One line of a file, stripped, and whether it is one of the two that code left
    out leaves in its place: a comment and nothing else, or a bare `...`."""

    text: str
    stands_for_code: bool

    @property
    def is_code(self) -> bool:
        return bool(self.text) and not self.stands_for_code


def _lines_of(source: str) -> list[_Line]:
    """A file's lines. Which are comments, or a bare `...`, is the tokeniser's to say:
    a line of a string can open with a `#` too, or be three dots."""
    # Cut once for both, so that a number means one line to each.
    lines = the_lines_of(source)
    stand_for_code = {token.start[0]
                      for token in tokenize.generate_tokens(io.StringIO("\n".join(lines)).readline)
                      if (token.type == tokenize.COMMENT
                          and not token.line[:token.start[1]].strip())
                      or (token.string == _AN_ELLIPSIS and token.line.strip() == _AN_ELLIPSIS)}

    return [_Line(line.strip(), number in stand_for_code)
            for number, line in enumerate(lines, start=1)]


def _lines_of_code(lines: Sequence[_Line]) -> int:
    return sum(line.is_code for line in lines)


def _the_definition_at(number: int,
                       definitions: Sequence[tuple[str, ADefinition]]) -> str | None:
    """The innermost of `definitions` that line `number` stands in, or `None` where
    it stands in none."""
    return next((name for name, definition in reversed(definitions)
                 if where_it_starts(definition) <= number <= (definition.end_lineno or 0)), None)


def _which_functions_do_something(tree: ast.Module) -> dict[str, bool]:
    """Each function a module defines, a method as `Class.method`, and whether
    any definition of it has a body. Any, since one name may have several: each
    overload's is a stub, and a property's setter has the getter's name."""
    doing: dict[str, bool] = {}

    for name, function in _functions_in(tree.body):
        doing[name] = doing.get(name, False) or _does_something(function)

    return doing


def _functions_in(statements: Sequence[ast.stmt],
                  within: str = "") -> Iterator[tuple[str, AFunction]]:
    """Each function `statements` define, with its name, under an `if` or a `try`
    included. What a function defines inside itself is its body."""
    for name, definition in _definitions_in(statements, within):
        if isinstance(definition, FUNCTIONS):
            yield name, definition


def _definitions_in(statements: Sequence[ast.stmt],
                    within: str = "") -> Iterator[tuple[str, ADefinition]]:
    """Each function and class `statements` define, with its name, a class before
    what its body defines - under an `if` or a `try` included. What a function defines
    inside itself is its body."""
    for within_it, statement in _statements_of(statements, within):
        if isinstance(statement, DEFINITIONS):
            yield f"{within_it}{statement.name}", statement


def _does_something(function: AFunction) -> bool:
    """Whether a function's body holds anything but a docstring, `...` or `pass`."""
    return not all(isinstance(statement, ast.Pass)
                   or (isinstance(statement, ast.Expr)
                       and isinstance(statement.value, ast.Constant))
                   for statement in function.body)


def _tests_in(tree: ast.Module) -> list[str]:
    """Each test a file holds, a class's as `Class.test`."""
    return [name for name in dict.fromkeys(
        _names_bound_in(tree.body, imports=False, attributes=False)
    ) if name.rpartition(".")[2].startswith(_A_TEST_STARTS_WITH)]


def _names_bound_in(statements: Sequence[ast.stmt],
                    *,
                    imports: bool,
                    attributes: bool) -> Iterator[str]:
    """Each name `statements` bind: a function, a class and what its body binds
    as `Class.name`, and a top-level name assigned. With `imports`, what an
    import binds too, and with `attributes`, what a class's body assigns.

    A name bound under an `if` or a `try` is bound: which branch runs is not
    something the text says."""
    for within, statement in _statements_of(statements):
        if isinstance(statement, DEFINITIONS):
            yield f"{within}{statement.name}"
        elif isinstance(statement, ast.Import | ast.ImportFrom):
            if imports:
                yield from (f"{within}{alias.asname or alias.name.split('.')[0]}"
                            for alias in statement.names)
        elif (isinstance(statement, ast.Assign | ast.AnnAssign | ast.TypeAlias)
              and (attributes or not within)):
            yield from (f"{within}{name}" for name in _names_assigned_by(statement))


def _statements_of(statements: Sequence[ast.stmt],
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


def _names_assigned_by(statement: ast.Assign | ast.AnnAssign | ast.TypeAlias) -> list[str]:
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
