"""How the Python outside a patch uses what the patch changes, said by the syntax
tree rather than by a model.

What the patch changes is read off the patch against the file it replaces: a
definition that differs, and a field a changed function now writes -
by keyword or by assignment - where it wrote nothing or something else before. A
field it writes as it did is not a change, however much else the function's
text moved. A function the patch adds is not a change either: nothing outside
the patch was written against it, and a test the patch adds builds its fixtures
by keyword - read as fields the patch writes, those buried the rows that
mattered. A changed function in a test file writes none either, for the same
reason: its keywords build fixtures. A file the tree cannot parse says nothing it
could be wrong about, so it is passed over rather than guessed at.

A definition here is one another file can use, wherever the module or a class of it
makes it (`walking`): a module's function and the constants it sets, a class's methods,
and what the class itself sets - a field and its default, a member of an enumeration.

A module's own is found where a file uses what it imported for it (`names`), from a
module whose path the import gives: `from billing.stats import average` is no use of
`shop/stats.py`. Each use of a function is said as what it is: called, by its own name,
by another the file gives it or through its module; passed on as a value, which whoever
is handed it calls; or reached by its name as text, `getattr(stats, "average")`. One
only looked at, `if average is None`, is not used, and a constant only looked at is:
a line that compares it goes by what it says. A class whose `__init__` changed is found
where it is called.

A class's own is found through an object, and nothing in the text says whose `average`
an object's is: a method where one of its name is called, and a property, a field or a
member where one of its name is read, as a field the patch writes is.

What is not found, so that no row is no proof that nobody uses it: a name worked out
when the code runs, `getattr(stats, name)`; a name as text anywhere but in `getattr`, so
neither `monkeypatch.setattr(stats, "average", ...)` nor `patch("shop.stats.average")`;
a function called through something of its own, `average.delay(1)`; one a framework
calls, since a rule for each framework is a task without an end; one that reaches
the file some other way than by the module defining it - `import *`, a package that
imports it and is imported for it, or a dotted path, `import shop.stats` and then
`shop.stats.average(...)`; a class whose `__init__` changed handed on for something else
to call, or called by a class made from it; a call that leaves out a field whose default
changed; and a use of a function that did not change and goes by a constant that did.
And one import can give the path of two files, `from stats import average` beside
`shop/stats.py` and `billing/stats.py`: it is taken for either.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from typing import Final, NamedTuple

from code_reading.language import Use
from code_reading.python.names import Imported, what_each_name_is
from code_reading.python.reading import (
    DEFINITIONS,
    FUNCTIONS,
    AFunction,
    Read,
    read,
    the_lines_of,
)
from code_reading.python.walking import definitions_in, names_assigned_by, statements_of

# What the name of a module's file ends in, which its importers leave out.
_A_MODULE_S_ENDING: Final = ".py"
# A package's own file, which its importers know by the package's name.
_A_PACKAGE_S_FILE: Final = "__init__.py"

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

# What goes one way or another by its `test`.
_TURN_ON_A_TEST: Final = (ast.If, ast.While, ast.IfExp, ast.Assert)

# The builtin that reaches a name by its text.
_REACHES_BY_TEXT: Final = "getattr"

# The method that runs where a class is called.
_BUILDS_ONE: Final = "__init__"

# What a method is decorated with where it is read and not called, by itself or as an
# attribute: `functools.cached_property`, and `total.setter` of a property.
_MAKES_A_PROPERTY: Final = frozenset({"property", "cached_property", "setter", "getter",
                                      "deleter"})

type Parents = dict[ast.AST, ast.AST]
type Names = Mapping[ast.Name, Sequence[Imported | None]]


class _OfAModule(NamedTuple):
    """Something a module defines: the module, by the path of its file with dots, and
    the name it has there."""

    module: str
    name: str


class _Changes(NamedTuple):
    """What a patch changes that code outside it can use.

    By name alone, what is reached through an object: `fields`, those its changed code
    now writes differently and every property, field and member whose own definition it
    changes, and `methods`. By where they are defined, what is imported: `functions`,
    `constants`, and `classes`, those whose `__init__` it changes."""

    fields: set[str]
    methods: set[str]
    functions: set[_OfAModule]
    constants: set[_OfAModule]
    classes: set[_OfAModule]

    @property
    def imported(self) -> set[_OfAModule]:
        return self.functions | self.constants | self.classes


class _Reader(NamedTuple):
    """A file outside the patch, as what it imports is told apart: what each name in it
    may be, and the package the file is in, by its path with dots."""

    names: Names
    package: str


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
    """Everything the patch changes, of the files it replaces, that a file outside it
    can use."""
    changes = _Changes(fields=set(), methods=set(), functions=set(), constants=set(),
                       classes=set())

    for path, text in patch.items():
        after = read(text)
        before = read(source.get(path, ""))

        if after is None or before is None:
            continue

        module = _with_dots(path)
        its_functions, its_functions_before = _module_functions(after), _module_functions(before)
        defined_before = _defined_by(before)

        for name, now in _defined_by(after).items():
            was = defined_before.get(name)

            if was is None or [*map(_spelled, was)] == [*map(_spelled, now)]:
                continue

            _note(changes, module, name, [*was, *now], is_in_a_test=is_a_test(path))

            # A test builds its fixtures by keyword, and a test the patch
            # changes is no more a writer of the service's fields than one
            # it adds: read as fields, its keywords listed every read of the
            # same names across the service.
            if is_a_test(path):
                continue

            wrote = _fields_written_by(_the_functions_of(was), its_functions_before, classes)
            changes.fields.update(
                field for field, value
                in _fields_written_by(_the_functions_of(now), its_functions, classes).items()
                if wrote.get(field) != value
            )

    return changes


def _note(changes: _Changes,
          module: str,
          name: str,
          definitions: Sequence[ast.stmt],
          *,
          is_in_a_test: bool) -> None:
    """Adds one changed definition of `module` to `changes`, by how a file outside it
    would reach it. `definitions` are what the name was given before and is given now,
    and it is reached as any of them is: a method made a property breaks who calls it."""
    around, _, own = name.rpartition(".")
    functions = _the_functions_of(definitions)

    if not around:
        (changes.functions if functions else changes.constants).add(_OfAModule(module, own))
        return

    if own == _BUILDS_ONE and "." not in around:
        changes.classes.add(_OfAModule(module, around))

    if any(not _is_a_property(function) for function in functions):
        # A call names the method alone: nothing in the text says whose it is.
        changes.methods.add(own)

    # A test's own classes are read by nothing in the service, whose fields share their
    # names.
    if not is_in_a_test and (len(functions) < len(definitions)
                             or any(map(_is_a_property, functions))):
        changes.fields.add(own)


def _with_dots(path: str) -> str:
    """A file's path as an import would give the whole of it: a package's own file is
    the package."""
    return path.removesuffix(f"/{_A_PACKAGE_S_FILE}").removesuffix(
        _A_MODULE_S_ENDING).replace("/", ".")


def _defined_by(file: Read) -> dict[str, list[ast.stmt]]:
    """Each function and each name set by a module or by a class of it, with every
    statement that defines it: one may stand on either branch of an `if`, and a
    property's setter has the property's name. What a class defines is as `Class.name`,
    since two classes of one file may each have one of a name. A class itself is what it
    defines."""
    defined: dict[str, list[ast.stmt]] = {}

    for within, statement in statements_of(file.tree.body):
        if isinstance(statement, FUNCTIONS):
            defined.setdefault(f"{within}{statement.name}", []).append(statement)
        elif isinstance(statement, ast.Assign | ast.AnnAssign):
            for name in names_assigned_by(statement):
                defined.setdefault(f"{within}{name}", []).append(statement)

    return defined


def _the_functions_of(definitions: Iterable[ast.stmt]) -> list[AFunction]:
    return [each for each in definitions if isinstance(each, FUNCTIONS)]


def _is_a_property(function: AFunction) -> bool:
    return any(_named(decorator) in _MAKES_A_PROPERTY for decorator in function.decorator_list)


def _spelled(tree: ast.AST) -> str:
    """A tree as text, the same for two that say the same and different for any others.

    `ast.dump` says as much and calls itself for each level, so three hundred `elif`s,
    which the parser reads, are too deep for it."""
    said: list[str] = []
    to_say: list[object] = [tree]

    while to_say:
        each = to_say.pop()

        if isinstance(each, ast.AST):
            parts = [part for _, part in ast.iter_fields(each)]
            said.append(type(each).__name__)
            to_say.extend(reversed(parts))
        elif isinstance(each, list):
            said.append(f"[{len(each)}]")
            to_say.extend(reversed(each))
        else:
            said.append(repr(each))

    return " ".join(said)


def _module_functions(file: Read) -> dict[str, list[AFunction]]:
    """Each function a module defines, by name, with every definition of it."""
    defined: dict[str, list[AFunction]] = {}

    for name, definition in definitions_in(file.tree.body):
        if isinstance(definition, FUNCTIONS) and "." not in name:
            defined.setdefault(name, []).append(definition)

    return defined


def _fields_written_by(definitions: Sequence[AFunction],
                       its_file: Mapping[str, Sequence[AFunction]],
                       classes: set[str]) -> dict[str, str]:
    """Each field a function writes, by any of its `definitions` - as a keyword to a
    call building an object, or an attribute it assigns - with what it writes there,
    as the tree spells it, and what every function of its own file it calls writes.

    A keyword is a field only where the call builds something: a class the
    source defines, or a copy of an object (`replace`). `key=` to `sorted` is
    no field of anything. And a function of its own file it hands the work to
    writes for it: a fix that made the changed function delegate wrote the
    field all the same, one call down. Where two of them write one field, the
    later is what is written: whoever hands the work on, over what it hands it to.
    """
    written: dict[str, str] = {}

    for each in reversed(_with_what_it_calls(definitions, its_file)):
        written |= _fields_it_writes_itself(each, classes)

    return written


def _with_what_it_calls(definitions: Sequence[AFunction],
                        its_file: Mapping[str, Sequence[AFunction]]) -> list[AFunction]:
    """The function and every function of its own file it hands work to, however many
    calls down, each once: a caller before what it calls, and of two it calls the later
    first.

    Each once, because functions that call one another make as many paths as there are
    ways through them, and what one writes is the same on every path."""
    found: dict[AFunction, None] = {}
    to_follow = [*definitions]

    while to_follow:
        each = to_follow.pop()

        if each in found:
            continue

        found[each] = None
        to_follow += [called for node in ast.walk(each)
                      if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                      for called in its_file.get(node.func.id, ())]

    return list(found)


def _fields_it_writes_itself(function: ast.AST, classes: set[str]) -> dict[str, str]:
    """Each field a function writes in its own lines, with what it writes there.

    A field given a local is written as all the local is given: a fix that moves
    a value into a local to use it twice writes the same thing it wrote before,
    and one that changes what is added to a local in a loop does not. Only where
    the value is the local itself: one inside a longer expression, or added to
    the field (`+=`), is its name."""
    given = _the_values_given_to(function)
    written: dict[str, str] = {}

    for node in ast.walk(function):
        if isinstance(node, ast.Call) and _called(node) in classes | _BUILDS_A_COPY:
            written |= {keyword.arg: _as_written(keyword.value, given)
                        for keyword in node.keywords if keyword.arg is not None}
        elif isinstance(node, ast.Assign | ast.AugAssign | ast.AnnAssign) and node.value:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]

            for target in targets:
                if isinstance(target, ast.Attribute):
                    written[target.attr] = (
                        _spelled(node) if isinstance(node, ast.AugAssign)
                        else f"{_spelled(target)} = {_as_written(node.value, given)}"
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
        return " ".join(_spelled(each) for each in given[value.id])

    return _spelled(value)


def _uses_in(path: str, file: Read, changes: _Changes) -> Iterator[Use]:
    """Each line of one untouched file that reads a changed field or constant or uses a
    changed function."""
    text, tree = file
    parents: Parents = {child: node for node in ast.walk(tree)
                        for child in ast.iter_child_nodes(node)}
    lines = the_lines_of(text)
    # However a file reaches what a module defines, its text holds the thing's own name.
    names = what_each_name_is(tree) if any(each.name in text for each in changes.imported) else {}
    reader = _Reader(names, _with_dots(path.rpartition("/")[0]))
    returns = _what_each_one_line_function_returns(file)

    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute | ast.Name)
                and (read_here := _the_figure_read(node, parents, changes, reader)) is not None):
            yield Use(name=read_here, path=path, line=node.lineno,
                      function=_the_function_around(node, parents),
                      does=_what_it_does(node, parents, text, lines, returns),
                      set_against_a_call=_is_set_against_a_call(node, parents, returns))
        elif isinstance(node, ast.expr) and (
            used := _how_a_changed_one_is_used(node, parents, changes, reader)
        ):
            name, how = used
            yield Use(name=name, path=path, line=node.lineno,
                      function=_the_function_around(node, parents),
                      does=f"{how}: {lines[node.lineno - 1].strip()}")


def _the_figure_read(node: ast.Attribute | ast.Name,
                     parents: Parents,
                     changes: _Changes,
                     reader: _Reader) -> str | None:
    """The changed field or constant a node is, by its own name - `None` where it is
    none, or is a method made a property that the line still calls: that is said as the
    call it is."""
    if isinstance(node, ast.Attribute) and node.attr in changes.fields:
        parent = parents.get(node)
        is_called = isinstance(parent, ast.Call) and parent.func is node

        return None if is_called and node.attr in changes.methods else node.attr

    return _the_changed_one(node, changes.constants, reader)


def _how_a_changed_one_is_used(node: ast.expr,
                               parents: Parents,
                               changes: _Changes,
                               reader: _Reader) -> tuple[str, str] | None:
    """The changed function or method a node uses, by its own name, and how it uses
    it - `None` where it uses none.

    A call is said at the call, and a function's name anywhere else hands it on. Not
    where something of the function's own is read, `average.cache_clear()`, or where it
    is only looked at, `by is average`: that is no use of what it works out."""
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute) and node.func.attr in changes.methods:
            return node.func.attr, "calls it"

        if (reached := _the_changed_one_by_text(node, changes, reader)) is not None:
            return reached, "reaches it by its name as text"

        return _said_of(node.func, "calls it", changes.functions | changes.classes, reader)

    if not (isinstance(node, ast.Name | ast.Attribute) and isinstance(node.ctx, ast.Load)):
        return None

    parent = parents.get(node)

    if (isinstance(parent, ast.Attribute) or (isinstance(parent, ast.Call) and parent.func is node)
            or _is_only_looked_at(node, parents)):
        return None

    decorates = isinstance(parent, DEFINITIONS) and node in parent.decorator_list

    return _said_of(node, "calls it" if decorates else "passes it on as a value",
                    changes.functions, reader)


def _is_only_looked_at(node: ast.expr, parents: Parents) -> bool:
    """Whether what an expression is decides something and goes no further: it is
    compared, negated, or what a condition turns on, `and` and `or` read through."""
    looked_at: ast.AST = node
    parent = parents.get(node)

    while isinstance(parent, ast.BoolOp):
        looked_at, parent = parent, parents.get(parent)

    return (isinstance(parent, ast.Compare)
            or (isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.Not))
            or (isinstance(parent, _TURN_ON_A_TEST) and parent.test is looked_at)
            or (isinstance(parent, ast.comprehension) and looked_at in parent.ifs)
            or (isinstance(parent, ast.match_case) and parent.guard is looked_at))


def _said_of(expression: ast.expr,
             how: str,
             changed: Iterable[_OfAModule],
             reader: _Reader) -> tuple[str, str] | None:
    """The one of `changed` an expression is, with how it is used and any other name it
    is used by - `None` where it is none."""
    name = _the_changed_one(expression, changed, reader)

    if name is None:
        return None

    if isinstance(expression, ast.Name) and expression.id != name:
        return name, f"{how} by its other name, {expression.id}"

    return name, how


def _the_changed_one(expression: ast.expr,
                     changed: Iterable[_OfAModule],
                     reader: _Reader) -> str | None:
    """The one of `changed` an expression is, by its own name - `None` where it is none.

    It is one by what its file imported: its own name or another from the module
    defining it, or that module by whatever name. A file's own function of the same
    name - a test's helper beside the changed one in another test - is not it, and
    `cache.average` is whatever the cache's is."""
    if isinstance(expression, ast.Name):
        return next((each.name for imported in reader.names.get(expression, ())
                     if imported is not None and (imported.module or imported.level)
                     for each in changed
                     if each.name == imported.name
                     and _is_the_module(each.module, imported.module or "", imported.level,
                                        reader)),
                    None)

    if isinstance(expression, ast.Attribute):
        return _the_changed_one_in(expression.value, expression.attr, changed, reader)

    return None


def _the_changed_one_by_text(call: ast.Call, changes: _Changes, reader: _Reader) -> str | None:
    """The changed one a `getattr` names in quotes, of the module defining it -
    `None` for any other call, one of a `getattr` the file binds itself included."""
    if not (isinstance(call.func, ast.Name) and call.func.id == _REACHES_BY_TEXT
            and call.func not in reader.names and len(call.args) > 1):
        return None

    through, name = call.args[0], call.args[1]

    if not (isinstance(name, ast.Constant) and isinstance(name.value, str)):
        return None

    return _the_changed_one_in(through, name.value, changes.imported, reader)


def _the_changed_one_in(module: ast.expr,
                        name: str,
                        changed: Iterable[_OfAModule],
                        reader: _Reader) -> str | None:
    """`name`, where an expression is the name of a module whose `name` is one of
    `changed`."""
    if not isinstance(module, ast.Name):
        return None

    for imported in reader.names.get(module, ()):
        if imported is None:
            continue

        said = ".".join(part for part in (imported.module, imported.name) if part)

        if any(each.name == name and _is_the_module(each.module, said, imported.level, reader)
               for each in changed):
            return name

    return None


def _is_the_module(module: str, said: str, level: int, reader: _Reader) -> bool:
    """Whether an import that gives the path `said`, after `level` dots, is of `module`.

    A relative one starts at the file's own package and is the whole path. An absolute
    one starts at a directory the text does not name, so it is the end of the path, all
    of it: `shop.stats` is `src/shop/stats.py` and not `src/billing/stats.py`."""
    if level:
        packages = reader.package.split(".") if reader.package else []
        its_own = [*packages[:len(packages) - level + 1], *filter(None, [said])]
        return module == ".".join(its_own)

    return f".{module}".endswith(f".{said}")


def _called(call: ast.Call) -> str | None:
    """The name a call calls, by itself or as an attribute."""
    return _named(call.func)


def _named(expression: ast.expr) -> str | None:
    """The last name of an expression that is a name, by itself or as an attribute."""
    if isinstance(expression, ast.Name):
        return expression.id

    if isinstance(expression, ast.Attribute):
        return expression.attr

    return None


def _what_each_one_line_function_returns(file: Read) -> dict[str, str]:
    """Each function a module defines once whose whole body is one `return`, by name,
    with the expression it returns as the source spells it, on one line.

    The source's text rather than the tree's rendering of it: the tree puts a
    lone generator argument in a second pair of brackets the source never had."""
    return {name: _on_one_line(ast.get_source_segment(file.text, body[0].value) or "")
            for name, definitions in _module_functions(file).items()
            if len(definitions) == 1
            and len(body := definitions[0].body) == 1
            and isinstance(body[0], ast.Return) and body[0].value is not None}


def _on_one_line(source: str) -> str:
    """Source text with each run of whitespace one space, and none just inside
    a bracket."""
    spaced = " ".join(source.split())

    return re.sub(r"\s+([)\]}])", r"\1", re.sub(r"([(\[{])\s+", r"\1", spaced))


def _what_it_does(node: ast.Attribute | ast.Name,
                  parents: Parents,
                  text: str,
                  lines: list[str],
                  returns: Mapping[str, str]) -> str:
    """What the expression a field or a constant sits in does with it.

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


def _the_operand_it_is_set_against(node: ast.expr, parents: Parents) -> ast.expr | None:
    """What a field is compared with, or worked out with, on its line - `None`
    where the expression it sits in is neither."""
    parent = parents.get(node)

    if isinstance(parent, ast.Compare):
        return parent.comparators[0] if parent.left is node else parent.left

    if isinstance(parent, ast.BinOp) and type(parent.op) in _VERBS:
        return parent.right if parent.left is node else parent.left

    return None


def _is_set_against_a_call(node: ast.expr,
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
