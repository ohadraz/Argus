"""What each name in a Python file stands for where it is read: an import, something
else the file binds, or nothing the file binds at all.

A name is looked up as Python looks it up. The innermost function that binds it
anywhere has it, a class's own names are seen only straight inside the class and once
the class has bound them, and what a decorator, a default or an annotation says is
read outside the function it belongs to. In one scope a later binding takes a name
over for whatever follows it, and for a function defined there whichever comes first,
since that runs later.

A binding that may not have run - one under an `if`, a `try` or a loop the reader is
not in - takes nothing over, and the name may be either: `try: from stats import
average` with a stand-in under `except` is the import all the same.
"""

from __future__ import annotations

import ast
from bisect import bisect_right
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final, NamedTuple

from code_reading.python.reading import DEFINITIONS, FUNCTIONS

_COMPREHENSIONS: Final = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)

type _Position = tuple[int, int]


class Imported(NamedTuple):
    """What an import binds a name to: `name`, and `module`, where it is taken from.

    Both by the last part of a dotted path, as a file is known by its own name.
    `module` is `None` for a module imported itself, and for `from . import stats`,
    which names no module."""

    module: str | None
    name: str


@dataclass(eq=False)
class _Block:
    """Statements that run together, and the block they stand in."""

    around: _Block | None = None


class _Binding(NamedTuple):
    """One place a scope binds a name: from where on it holds, in which block, and
    the import it is - `None` for anything else."""

    holds_from: _Position
    block: _Block
    imported: Imported | None


@dataclass(eq=False)
class _Scope:
    """Where names are bound: the module, a function, a class or a comprehension.
    `runs_later` is a function's, whose body runs once what is around it has."""

    around: _Scope | None = None
    runs_later: bool = False
    is_a_class: bool = False
    is_a_comprehension: bool = False
    bindings: dict[str, list[_Binding]] = field(default_factory=dict)
    left_to_the_module: set[str] = field(default_factory=set)


class _Place(NamedTuple):
    """Where a node stands. `binds_from` is where the names it binds hold from, where
    that is not its own end: an assignment binds once its value is worked out."""

    scope: _Scope
    block: _Block
    binds_from: _Position | None = None


def what_each_name_is(tree: ast.Module) -> Mapping[ast.Name, tuple[Imported | None, ...]]:
    """Every name `tree` reads, with each thing it may be there: an import, or `None`
    for anything else the file binds. A name the file does not bind - a builtin - is
    left out."""
    module = _Scope()
    reads: list[tuple[ast.Name, _Place]] = []
    bound: list[tuple[str, _Scope, _Binding]] = []
    to_visit: list[tuple[ast.AST, _Place]] = [(tree, _Place(module, _Block()))]

    # A list and not a recursion: a file may be nested deeper than Python calls.
    while to_visit:
        node, place = to_visit.pop()

        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            reads.append((node, place))
        elif isinstance(node, ast.Global):
            place.scope.left_to_the_module.update(node.names)

        bound.extend(_bound_by(node, place))
        to_visit.extend(_inside(node, place))

    for name, scope, binding in bound:
        if name in scope.left_to_the_module:
            # Whether and when the function runs is not known, so it takes nothing over.
            module.bindings.setdefault(name, []).append(binding._replace(block=_Block()))
        else:
            scope.bindings.setdefault(name, []).append(binding)

    for scope in {module, *(scope for _, scope, _ in bound)}:
        for bindings in scope.bindings.values():
            bindings.sort(key=_where_it_holds_from)

    return {name: standing for name, place in reads
            if (standing := _what_it_may_be(name, place, module)) is not None}


def _bound_by(node: ast.AST, place: _Place) -> Iterator[tuple[str, _Scope, _Binding]]:
    """The names a node itself binds, each with the scope that has it."""
    scope, block, binds_from = place
    holds_from = binds_from or _the_end_of(node)
    names: Mapping[str, Imported | None] = {}

    if isinstance(node, ast.Import):
        # `import shop.stats` gives the file `shop`, and only `as` gives it `stats`.
        names = {alias.asname or alias.name.partition(".")[0]:
                 Imported(None, _the_last_of(alias.name) if alias.asname
                          else alias.name.partition(".")[0])
                 for alias in node.names}
    elif isinstance(node, ast.ImportFrom):
        module = _the_last_of(node.module) if node.module else None
        names = {alias.asname or alias.name: Imported(module, alias.name) for alias in node.names}
    elif isinstance(node, DEFINITIONS):
        names = {node.name: None}
    elif isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
        names = {node.id: None}
    elif isinstance(node, ast.arg):
        names = {node.arg: None}
    elif isinstance(node, ast.ExceptHandler) and node.name:
        names, holds_from = {node.name: None}, (node.lineno, node.col_offset)
    elif isinstance(node, ast.MatchAs | ast.MatchStar) and node.name:
        names = {node.name: None}
    elif isinstance(node, ast.MatchMapping) and node.rest:
        names = {node.rest: None}

    for name, imported in names.items():
        yield name, scope, _Binding(holds_from, block, imported)


def _the_last_of(dotted: str) -> str:
    return dotted.rpartition(".")[2]


def _inside(node: ast.AST, place: _Place) -> Iterator[tuple[ast.AST, _Place]]:
    """The nodes straight inside a node, each with where it stands."""
    scope, block, _ = place
    here = _Place(scope, block)

    if isinstance(node, (*FUNCTIONS, ast.Lambda)):
        within = _Place(_Scope(around=scope, runs_later=True), _Block(block))
        body = node.body if isinstance(node.body, list) else [node.body]
        yield from ((each, within._replace(binds_from=(0, 0))) for each in _parameters(node.args))
        yield from ((each, within) for each in body)
        yield from ((each, here) for each in _said_outside(node))
    elif isinstance(node, ast.ClassDef):
        within = _Place(_Scope(around=scope, is_a_class=True), block)
        yield from ((each, within) for each in node.body)
        yield from ((each, here)
                    for each in [*node.decorator_list, *node.type_params,
                                 *node.bases, *node.keywords])
    elif isinstance(node, _COMPREHENSIONS):
        within = _Place(_Scope(around=scope, is_a_comprehension=True), block)
        first = node.generators[0].iter
        yield first, here
        yield from ((each, within) for each in _children(node) if each is not node.generators[0])
        yield from ((each, within) for each in _children(node.generators[0]) if each is not first)
    elif isinstance(node, ast.NamedExpr):
        # A comprehension hands it to the function around it.
        yield node.target, _Place(_the_first_that_keeps_names(scope), block, _the_end_of(node))
        yield node.value, here
    elif isinstance(node, ast.AnnAssign) and node.value is None:
        # `average: float` gives the name nothing, and only a function keeps it for its own.
        if scope.runs_later or not isinstance(node.target, ast.Name):
            yield node.target, _Place(scope, _Block(), _the_end_of(node))
        yield node.annotation, here
    elif isinstance(node, ast.Assign | ast.AnnAssign | ast.AugAssign):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        yield from ((each, here._replace(binds_from=_the_end_of(node)) if each in targets else here)
                    for each in _children(node))
    elif isinstance(node, ast.For | ast.AsyncFor):
        # What it goes over is read first, and where that is empty nothing is bound.
        within = _Place(scope, _Block(block))
        yield node.target, within._replace(binds_from=_the_end_of(node.iter))
        yield node.iter, here
        yield from ((each, within) for each in node.body)
        yield from ((each, _Place(scope, _Block(block))) for each in node.orelse)
    elif not isinstance(node, ast.arg):
        # An argument's annotation is read outside, with the rest its definition says.
        yield from _in_blocks(node, place)


def _in_blocks(node: ast.AST, place: _Place) -> Iterator[tuple[ast.AST, _Place]]:
    """What is straight inside a node of no scope of its own, each list of statements
    in a block of its own - but for a module's and a `with`'s, which always run - and
    each `except` and `case` in one with the name it binds."""
    always_run = isinstance(node, ast.Module | ast.With | ast.AsyncWith)

    for _, value in ast.iter_fields(node):
        children = value if isinstance(value, list) else [value]
        opens_a_block = not always_run and any(isinstance(each, ast.stmt) for each in children)
        block = _Block(place.block) if opens_a_block else place.block
        yield from (
            (each, place._replace(block=_Block(block)
                                  if isinstance(each, ast.ExceptHandler | ast.match_case)
                                  else block))
            for each in children if isinstance(each, ast.AST)
        )


def _children(node: ast.AST) -> list[ast.AST]:
    return list(ast.iter_child_nodes(node))


def _parameters(arguments: ast.arguments) -> list[ast.arg]:
    return [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs,
            *(each for each in (arguments.vararg, arguments.kwarg) if each is not None)]


def _said_outside(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> list[ast.AST]:
    """What a function's definition says that is read where it is defined: its
    decorators, its type parameters, its defaults and its annotations, which may call a
    function as any other line does - `Annotated[str, Depends(allowed("admin"))]`."""
    defaults = [*node.args.defaults, *node.args.kw_defaults]

    if isinstance(node, ast.Lambda):
        return [each for each in defaults if each is not None]

    annotations = [*(each.annotation for each in _parameters(node.args)), node.returns]

    return [each for each in [*node.decorator_list, *node.type_params, *defaults, *annotations]
            if each is not None]


def _the_first_that_keeps_names(scope: _Scope) -> _Scope:
    while scope.is_a_comprehension and scope.around is not None:
        scope = scope.around

    return scope


def _the_end_of(node: ast.AST) -> _Position:
    """Where a node ends, in the parser's own columns."""
    return getattr(node, "end_lineno", 0), getattr(node, "end_col_offset", 0)


def _what_it_may_be(name: ast.Name,
                    place: _Place,
                    module: _Scope) -> tuple[Imported | None, ...] | None:
    """What one name read at `place` may be - `None` where no scope around it binds it."""
    scope: _Scope | None = place.scope
    runs_later = False
    the_class_s: tuple[Imported | None, ...] = ()

    while scope is not None:
        if name.id in scope.left_to_the_module:
            scope, runs_later = module, True

        # A class's names are its own statements' alone, never its methods'.
        is_seen = not scope.is_a_class or scope is place.scope

        if is_seen and (bindings := scope.bindings.get(name.id)):
            standing, surely = _the_ones_standing(bindings, name, place.block,
                                                  runs_later=runs_later)

            if surely or not scope.is_a_class:
                # One read before any of them is read again as its loop comes round.
                return the_class_s + (standing or tuple(each.imported for each in bindings))

            # Until the class has bound it, Python reads the one outside.
            the_class_s = standing

        runs_later = runs_later or scope.runs_later
        scope = scope.around

    return the_class_s or None


def _the_ones_standing(bindings: Sequence[_Binding],
                       name: ast.Name,
                       block: _Block,
                       *,
                       runs_later: bool) -> tuple[tuple[Imported | None, ...], bool]:
    """What a name may be where it is read, of `bindings` in the order they hold from:
    the last that surely ran and every one after it that may have - and whether one
    surely ran."""
    around = set(_the_blocks_around(block))
    reached = len(bindings) if runs_later else bisect_right(
        bindings, (name.lineno, name.col_offset), key=_where_it_holds_from
    )
    # From the last back: a name given a thousand times over is as quick to read as one.
    last_sure = next((at for at in reversed(range(reached)) if bindings[at].block in around), None)

    return (tuple(binding.imported for binding in bindings[last_sure or 0:reached]),
            last_sure is not None)


def _where_it_holds_from(binding: _Binding) -> _Position:
    return binding.holds_from


def _the_blocks_around(block: _Block | None) -> Iterator[_Block]:
    while block is not None:
        yield block
        block = block.around
