"""How the Python outside a patch uses what the patch changes, said by the syntax
tree rather than by a model.

What the patch changes is read off the patch against the file it replaces: a
function whose definition differs, and a field a changed function now writes -
by keyword or by assignment - where it wrote nothing or something else before. A
field it writes as it did is not a change, however much else the function's
text moved. A function the patch adds is not a change either: nothing outside
the patch was written against it, and a test the patch adds builds its fixtures
by keyword - read as fields the patch writes, those buried the rows that
mattered. A changed function in a test file writes none either, for the same
reason: its keywords build fixtures. A file the tree cannot parse says nothing it
could be wrong about, so it is passed over rather than guessed at.

A definition here is one another file can call: a module's own function, by its
name or through the module, and a method of any of its classes, through an object.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Final, NamedTuple

from code_reading.language import Use
from code_reading.python.reading import FUNCTIONS, Read, read

# What the name of a module's file ends in, which its importers leave out.
_A_MODULE_S_ENDING: Final = ".py"

# What an arithmetic line does with a value, said as the operation. An operator
# not here is said as the line it sits in.
_VERBS: Final[dict[type[ast.operator], str]] = {
    ast.FloorDiv: "divides",
    ast.Div: "divides",
    ast.Add: "adds",
    ast.Sub: "subtracts",
    ast.Mult: "multiplies"
}

# The calls that build a copy of an object, whose keywords are its fields as a
# class's are.
_BUILDS_A_COPY: Final = frozenset({"replace", "_replace"})

type Parents = dict[ast.AST, ast.AST]


class _Changes(NamedTuple):
    """What a patch changes that code outside it can use: the fields its
    changed code now writes differently, each module-level function whose
    definition it changes with the module defining it, and each method."""

    fields: set[str]
    functions: dict[str, str]
    methods: set[str]


def uses_outside(source: Mapping[str, str],
                 patch: Mapping[str, str],
                 is_a_test: Callable[[str], bool]) -> list[Use]:
    """Every use, in the files of `source` that `patch` does not touch, of what it
    changes in the ones it replaces, file by file in the order of their paths. Both
    are Python alone. `is_a_test` says which of the patch's files are tests, whose
    keywords write no field."""
    outside = {path: file for path, text in sorted(source.items())
               if path not in patch and (file := read(text)) is not None}
    classes = {node.name
               for file in [*outside.values(), *filter(None, map(read, patch.values()))]
               for node in ast.walk(file.tree) if isinstance(node, ast.ClassDef)}
    changes = _what_it_changes(source, patch, classes, is_a_test)

    return [use for path, file in outside.items() for use in _uses_in(path, file, changes)]


def _what_it_changes(source: Mapping[str, str],
                     patch: Mapping[str, str],
                     classes: set[str],
                     is_a_test: Callable[[str], bool]) -> _Changes:
    """The fields the patch's changed functions now write differently, and the
    functions and methods whose definitions it changes."""
    changes = _Changes(fields=set(), functions={}, methods=set())

    for path, text in patch.items():
        after = read(text)

        if after is None:
            continue

        before = read(source.get(path, ""))
        module = path.rsplit("/", 1)[-1].removesuffix(_A_MODULE_S_ENDING)

        for are_methods, defined_now, defined_before in (
            (False, _module_functions(after), _module_functions(before)),
            (True, _methods(after), _methods(before))
        ):
            for name, function in defined_now.items():
                was = defined_before.get(name)

                if was is None or ast.dump(was) == ast.dump(function):
                    continue

                if are_methods:
                    changes.methods.add(name)
                else:
                    changes.functions[name] = module

                # A test builds its fixtures by keyword, and a test the patch
                # changes is no more a writer of the service's fields than one
                # it adds: read as fields, its keywords listed every read of the
                # same names across the service.
                if is_a_test(path):
                    continue

                wrote = _fields_written_by(was, _module_functions(before), classes)
                changes.fields.update(
                    field for field, value
                    in _fields_written_by(function, _module_functions(after), classes).items()
                    if wrote.get(field) != value
                )

    return changes


def _module_functions(file: Read | None) -> dict[str, ast.AST]:
    """Each function a module defines at its top level, by name."""
    if file is None:
        return {}

    return {node.name: node for node in file.tree.body if isinstance(node, FUNCTIONS)}


def _methods(file: Read | None) -> dict[str, ast.AST]:
    """Each method a module's classes define, by name."""
    if file is None:
        return {}

    return {node.name: node
            for cls in ast.walk(file.tree) if isinstance(cls, ast.ClassDef)
            for node in cls.body if isinstance(node, FUNCTIONS)}


def _fields_written_by(function: ast.AST,
                       its_file: Mapping[str, ast.AST],
                       classes: set[str],
                       seen: frozenset[str] = frozenset()) -> dict[str, str]:
    """Each field a function writes - as a keyword to a call building an
    object, or an attribute it assigns - with what it writes there, as the tree
    spells it, and what every function of its own file it calls writes.

    A keyword is a field only where the call builds something: a class the
    source defines, or a copy of an object (`replace`). `key=` to `sorted` is
    no field of anything. And a function of its own file it hands the work to
    writes for it: a fix that made the changed function delegate wrote the
    field all the same, one call down.

    A field given a local is written as all the local is given: a fix that moves
    a value into a local to use it twice writes the same thing it wrote before,
    and one that changes what is added to a local in a loop does not. Only where
    the value is the local itself: one inside a longer expression, or added to
    the field (`+=`), is its name."""
    given = _the_values_given_to(function)
    written: dict[str, str] = {}

    for node in ast.walk(function):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in its_file and node.func.id not in seen):
            written |= _fields_written_by(its_file[node.func.id], its_file, classes,
                                          seen | {node.func.id})

    for node in ast.walk(function):
        if isinstance(node, ast.Call) and _called(node) in classes | _BUILDS_A_COPY:
            written |= {keyword.arg: _as_written(keyword.value, given)
                        for keyword in node.keywords if keyword.arg is not None}
        elif isinstance(node, ast.Assign | ast.AugAssign | ast.AnnAssign) and node.value:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]

            for target in targets:
                if isinstance(target, ast.Attribute):
                    written[target.attr] = (
                        ast.dump(node) if isinstance(node, ast.AugAssign)
                        else f"{ast.dump(target)} = {_as_written(node.value, given)}"
                    )

    return written


def _the_values_given_to(function: ast.AST) -> dict[str, list[ast.AST]]:
    """Each plain name a function assigns, with every value it is assigned and
    every statement that adds to it."""
    given: dict[str, list[ast.AST]] = {}

    for node in ast.walk(function):
        if isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]

            for target in targets:
                if isinstance(target, ast.Name):
                    given.setdefault(target.id, []).append(node.value)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            given.setdefault(node.target.id, []).append(node)

    return given


def _as_written(value: ast.expr, given: Mapping[str, Sequence[ast.AST]]) -> str:
    """A value as the tree spells it - and where it is a local's name, all the
    local is given in its place."""
    if isinstance(value, ast.Name) and value.id in given:
        return " ".join(ast.dump(each) for each in given[value.id])

    return ast.dump(value)


def _uses_in(path: str, file: Read, changes: _Changes) -> Iterator[Use]:
    """Each line of one untouched file that reads a changed field or calls a
    changed function."""
    text, tree = file
    parents: Parents = {child: node for node in ast.walk(tree)
                        for child in ast.iter_child_nodes(node)}
    lines = text.splitlines()
    modules = _modules_imported_by(tree)
    names_from = _the_module_each_name_is_imported_from(tree)
    returns = _what_each_one_line_function_returns(file)

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in changes.fields:
            yield Use(name=node.attr, path=path, line=node.lineno,
                      function=_the_function_around(node, parents),
                      does=_what_it_does(node, parents, text, lines, returns),
                      set_against_a_call=_is_set_against_a_call(node, parents, returns))
        elif isinstance(node, ast.Call) and (
            called := _a_changed_call(node, changes, modules, names_from)
        ):
            yield Use(name=called, path=path, line=node.lineno,
                      function=_the_function_around(node, parents),
                      does=f"calls it: {lines[node.lineno - 1].strip()}")


def _a_changed_call(call: ast.Call,
                    changes: _Changes,
                    modules: Mapping[str, str],
                    names_from: Mapping[str, str]) -> str | None:
    """The changed function or method a call calls - `None` where it calls none.

    A module's function is called by its own name, where the file imported it
    from that module, or through its module by whatever name the file imported
    that module as; a method, through an object. `cache.average(...)` calls whatever the
    cache's `average` is, and is not the changed function of a module that
    defines one."""
    if isinstance(call.func, ast.Name):
        # By its name only where its file imported that name from the module
        # defining it: a file's own function of the same name - a test's helper
        # beside the changed one in another test - is not it.
        name = call.func.id
        return (name if name in changes.functions
                and names_from.get(name) == changes.functions[name] else None)

    if not isinstance(call.func, ast.Attribute):
        return None

    name = call.func.attr

    if name in changes.methods:
        return name

    through = call.func.value
    if (name in changes.functions and isinstance(through, ast.Name)
            and modules.get(through.id) == changes.functions[name]):
        return name

    return None


def _the_module_each_name_is_imported_from(tree: ast.Module) -> dict[str, str]:
    """Each name a file imports from a module, with the module, by the last
    part of its dotted name - as a changed function's module is known."""
    return {alias.asname or alias.name: node.module.rsplit(".", 1)[-1]
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
            for alias in node.names}


def _modules_imported_by(tree: ast.Module) -> dict[str, str]:
    """Each name a module imports another module as, with the module it is."""
    imported: dict[str, str] = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported |= {alias.asname or alias.name: alias.name for alias in node.names}
        elif isinstance(node, ast.Import):
            imported |= {alias.asname or alias.name: alias.name.rsplit(".", 1)[-1]
                         for alias in node.names}

    return imported


def _called(call: ast.Call) -> str | None:
    """The name a call calls, by itself or as an attribute."""
    if isinstance(call.func, ast.Name):
        return call.func.id

    if isinstance(call.func, ast.Attribute):
        return call.func.attr

    return None


def _what_each_one_line_function_returns(file: Read) -> dict[str, str]:
    """Each function a module defines at its top level whose whole body is one
    `return`, by name, with the expression it returns as the source spells it,
    on one line.

    The source's text rather than the tree's rendering of it: the tree puts a
    lone generator argument in a second pair of brackets the source never had."""
    return {name: _on_one_line(ast.get_source_segment(file.text, body[0].value) or "")
            for name, function in _module_functions(file).items()
            if isinstance(function, FUNCTIONS)
            and len(body := function.body) == 1
            and isinstance(body[0], ast.Return) and body[0].value is not None}


def _on_one_line(source: str) -> str:
    """Source text with each run of whitespace one space, and none just inside
    a bracket."""
    spaced = " ".join(source.split())

    return re.sub(r"\s+([)\]}])", r"\1", re.sub(r"([(\[{])\s+", r"\1", spaced))


def _what_it_does(node: ast.Attribute,
                  parents: Parents,
                  text: str,
                  lines: list[str],
                  returns: Mapping[str, str]) -> str:
    """What the expression a field sits in does with it.

    A comparison is said as one, whichever side the field is on: a line that
    reads a figure to check it is the line a model counted among the ones that
    trust it. And where what the field is set against is a call of a function
    of its own file that only returns, what that returns is said too: a row
    saying only that the reconciliation compares the figure with a call was
    still counted among the readers that take it as the month's."""
    parent = parents.get(node)
    line = lines[node.lineno - 1].strip()
    other = _the_operand_it_is_set_against(node, parents)

    if isinstance(node.ctx, ast.Store):
        return f"sets it: {line}"

    if isinstance(parent, ast.Compare) and other is not None:
        return (f"compares it with {ast.get_source_segment(text, other)}"
                f"{_what_it_returns(other, text, returns)}")

    if isinstance(parent, ast.BinOp) and other is not None:
        return (f"{_VERBS[type(parent.op)]} with it: {ast.get_source_segment(text, parent)}"
                f"{_what_it_returns(other, text, returns)}")

    if isinstance(parent, ast.Return):
        return "returns it"

    if isinstance(parent, ast.keyword) and isinstance(call := parents.get(parent), ast.Call):
        return f"passes it to {ast.get_source_segment(text, call.func)} as {parent.arg}"

    if isinstance(parent, ast.Call) and node in parent.args:
        return f"passes it to {ast.get_source_segment(text, parent.func)}"

    return f"reads it: {line}"


def _the_operand_it_is_set_against(node: ast.Attribute, parents: Parents) -> ast.expr | None:
    """What a field is compared with, or worked out with, on its line - `None`
    where the expression it sits in is neither."""
    parent = parents.get(node)

    if isinstance(parent, ast.Compare):
        return parent.comparators[0] if parent.left is node else parent.left

    if isinstance(parent, ast.BinOp) and type(parent.op) in _VERBS:
        return parent.right if parent.left is node else parent.left

    return None


def _is_set_against_a_call(node: ast.Attribute,
                           parents: Parents,
                           returns: Mapping[str, str]) -> bool:
    """Whether a field is compared with, or subtracted from or by, a call of a
    function of its file that only returns - the line checking the field
    against what that function works out. Dividing or multiplying by one uses
    the field, as any reader does."""
    parent = parents.get(node)
    checks = isinstance(parent, ast.Compare) or (isinstance(parent, ast.BinOp)
                                                 and isinstance(parent.op, ast.Sub))

    return checks and _the_function_that_only_returns_it_calls(
        _the_operand_it_is_set_against(node, parents), returns) is not None


def _the_function_that_only_returns_it_calls(operand: ast.expr | None,
                                             returns: Mapping[str, str]) -> str | None:
    """The function of its file that only returns an operand calls - `None`
    where it is no call of one."""
    if (isinstance(operand, ast.Call) and isinstance(operand.func, ast.Name)
            and operand.func.id in returns):
        return operand.func.id

    return None


def _what_it_returns(operand: ast.expr, text: str, returns: Mapping[str, str]) -> str:
    """", where <the call> returns <what it returns>" for a call of a function
    of the file that only returns - nothing for any other operand."""
    called = _the_function_that_only_returns_it_calls(operand, returns)
    if called is None:
        return ""

    return f", where {ast.get_source_segment(text, operand)} returns {returns[called]}"


def _the_function_around(node: ast.AST, parents: Parents) -> str | None:
    """The innermost function a node sits in - `None` at a module's top level."""
    parent = parents.get(node)
    while parent is not None:
        if isinstance(parent, FUNCTIONS):
            return parent.name
        parent = parents.get(parent)

    return None
