"""That nothing a caller needs to hand over can be left out with nothing said."""
import ast
import sys
from collections.abc import Collection, Iterator, Mapping

from scripts.layering.lists import LEFT_TO_THE_PORT
from scripts.layering.reading import (
    the_dotted_name_of,
    the_module_at,
    the_name_referred_to,
    the_trees_of,
    the_type_positions_in,
    where_each_name_is_from,
)
from scripts.layering.workspace import APPS, REPOSITORY, is_within, the_shipped_modules

# What binds some of a call's arguments and leaves the rest unchecked: mypy says
# nothing of one it was never given.
PARTIAL = "functools.partial"


def the_defaults_that_do_nothing(sources: Mapping[str, str]) -> list[tuple[str, int, str]]:
    """Every parameter, and every field of a class, that defaults to a function
    which does nothing, as the module, the line and what is defaulted.

    Such a default is a collaborator that can be forgotten with nothing said: a
    publisher nobody hears, a recorder that records nothing. It does nothing if
    its whole body is a constant, an empty value or no statement at all - a
    lambda's, or that of a function of the workspace, followed through whatever
    re-exports it.

    What it does not see: a function that hands its argument back, a class whose
    every method does nothing, and a `None` that the body then takes for one.
    """
    trees = _the_modules_of(sources)

    return sorted(
        (module, line, f"{of}({named}={ast.unparse(default)})")
        for module, tree in trees.items()
        for of, named, line, default in _the_defaults_in(tree)
        if _does_nothing(default if isinstance(default, ast.Lambda)
                         else _the_function_named(default, module, trees))
    )


def the_defaults_a_port_gives(
    sources: Mapping[str, str], allowed: Collection[str] = frozenset(LEFT_TO_THE_PORT)
) -> list[tuple[str, int, str]]:
    """Every parameter a port's method gives a default, as the module, the line
    and the parameter, `allowed` aside - each named by its module and its name
    there.

    A port is a class built on `Protocol`. What it defaults, a caller can leave
    out with neither mypy nor the adapter saying so, `None` as much as a
    function that does nothing.

    What it does not see: a default on a constructor or a plain function, which
    is no port's.
    """
    return sorted(
        (module, line, f"{of}.{named}")
        for module, tree in _the_modules_of(sources).items()
        for port in ast.walk(tree)
        if isinstance(port, ast.ClassDef) and _is_a_protocol(port)
        for method in port.body
        if isinstance(method, ast.FunctionDef | ast.AsyncFunctionDef)
        for of, named, line, _ in _the_parameters_defaulted_by(method, f"{port.name}.{method.name}")
        if f"{module}.{of}.{named}" not in allowed
    )


def the_stale_port_defaults(sources: Mapping[str, str],
                            allowed: Collection[str] = frozenset(LEFT_TO_THE_PORT)) -> list[str]:
    """Every parameter a port may default that is not there, or has no default."""
    defaulted = {f"{module}.{named}"
                 for module, _, named in the_defaults_a_port_gives(sources, ())}

    return sorted(set(allowed) - defaulted)


def the_partials_made_in_a_root(sources: Mapping[str, str]) -> list[tuple[str, int, str]]:
    """Every place a module of `apps` uses `functools.partial`, as the module, the
    line and how it is spelled there.

    mypy says nothing of an argument missing inside a `partial`, and does check the
    call a lambda makes. A root is where every collaborator is handed over, so a port
    forgotten in a `partial` there is a `TypeError` in the middle of an incident, when
    the call is at last made. Used is called, given another name or passed on to be
    called - whatever name it, or `functools`, was imported under - and not named to
    say what something is, in an annotation.

    A `partial` inside a library is not this rule's business: what one binds there is
    the library's own, and no process is put together by it.

    What it does not see: one taken from a module that hands `functools`' on as its
    own. Empty where no module of `apps` uses one.
    """
    found: set[tuple[str, int, str]] = set()

    for module, tree in _the_modules_of(sources).items():
        if not is_within(module, {APPS}):
            continue

        imported = where_each_name_is_from(tree)
        saying_what_it_is = the_type_positions_in(tree)
        offered_by, _, itself = PARTIAL.rpartition(".")

        if _takes_everything_from(offered_by, tree):
            imported[itself] = PARTIAL

        for node in ast.walk(tree):
            if (isinstance(node, ast.Name | ast.Attribute)
                    and id(node) not in saying_what_it_is
                    and (spelled := the_dotted_name_of(node)) is not None):
                head, dot, rest = spelled.partition(".")

                if f"{imported.get(head, head)}{dot}{rest}" == PARTIAL:
                    found.add((module, node.lineno, spelled))

    return sorted(found)


def _takes_everything_from(module: str, tree: ast.AST) -> bool:
    """Whether a module imports every name `module` offers, by a star."""
    return any(isinstance(node, ast.ImportFrom) and node.module == module
               and any(alias.name == "*" for alias in node.names)
               for node in ast.walk(tree))


def _the_modules_of(sources: Mapping[str, str]) -> dict[str, ast.Module]:
    """Each module's syntax tree, but one that does not parse."""
    return {module: tree for module, tree in the_trees_of(sources).items()
            if isinstance(tree, ast.Module)}


def _the_defaults_in(tree: ast.Module) -> Iterator[tuple[str, str, int, ast.expr]]:
    """Every default in a module: what it is of, the parameter or the field, the
    line and the value - a field's written as it is or handed to `field`."""
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            yield from _the_parameters_defaulted_by(node, node.name)
        elif isinstance(node, ast.ClassDef):
            for each in node.body:
                if (isinstance(each, ast.AnnAssign) and isinstance(each.target, ast.Name)
                        and each.value is not None):
                    yield (node.name, each.target.id, each.lineno,
                           _the_default_a_field_is_given(each.value))


def _the_parameters_defaulted_by(
    function: ast.FunctionDef | ast.AsyncFunctionDef, of: str
) -> Iterator[tuple[str, str, int, ast.expr]]:
    """Each parameter of `function` with a default, as `_the_defaults_in` says it."""
    taken = function.args
    by_position = [*taken.posonlyargs, *taken.args]
    defaulted = by_position[len(by_position) - len(taken.defaults):]

    for parameter, default in (*zip(defaulted, taken.defaults, strict=True),
                               *zip(taken.kwonlyargs, taken.kw_defaults, strict=True)):
        if default is not None:
            yield of, parameter.arg, parameter.lineno, default


def _the_default_a_field_is_given(value: ast.expr) -> ast.expr:
    """`heard` for `field(default=heard)`, and any other value as it is."""
    if isinstance(value, ast.Call) and the_name_referred_to(value.func) in {"field", "Field"}:
        return next((said.value for said in value.keywords if said.arg == "default"), value)

    return value


def _the_function_named(expression: ast.expr, module: str, trees: Mapping[str, ast.Module],
                        seen: frozenset[tuple[str, str]] = frozenset()
                        ) -> ast.FunctionDef | None:
    """The function of the workspace an expression in `module` names - defined at
    the top of it, or imported there, followed to where it is defined - or `None`
    where it names no such thing."""
    dotted = the_dotted_name_of(expression)

    if dotted is None or (module, dotted) in seen:
        return None

    tree = trees[module]
    defined = next((node for node in tree.body
                    if isinstance(node, ast.FunctionDef) and node.name == dotted), None)

    if defined is not None:
        return defined

    head, dot, rest = dotted.partition(".")
    path, _, name = f"{where_each_name_is_from(tree).get(head, head)}{dot}{rest}".rpartition(".")
    offered_by = the_module_at(path, trees)

    return (None if offered_by is None
            else _the_function_named(ast.Name(name), offered_by, trees, seen | {(module, dotted)}))


def _does_nothing(function: ast.FunctionDef | ast.Lambda | None) -> bool:
    """Whether a function's whole body is a constant, an empty value or nothing."""
    if function is None:
        return False

    if isinstance(function, ast.Lambda):
        return _is_empty(function.body)

    return all(
        isinstance(statement, ast.Pass)
        or (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant))
        or (isinstance(statement, ast.Return)
            and (statement.value is None or _is_empty(statement.value)))
        for statement in function.body
    )


def _is_empty(value: ast.expr) -> bool:
    """Whether a value is a constant, or a collection of nothing."""
    match value:
        case ast.Constant():
            return True
        case ast.Tuple(elts=[]) | ast.List(elts=[]) | ast.Dict(keys=[]):
            return True
        case ast.Call(func=ast.Name(id="tuple" | "list" | "dict" | "set" | "frozenset"),
                      args=[], keywords=[]):
            return True
        case _:
            return False


def _is_a_protocol(declared: ast.ClassDef) -> bool:
    """Whether a class is built on `Protocol`, subscripted or not."""
    return any(
        the_name_referred_to(base.value if isinstance(base, ast.Subscript) else base)
        == "Protocol"
        for base in declared.bases
    )


def nothing_needed_can_be_left_out() -> None:
    """Refuses what lets a caller forget what it should hand over: a default that does
    nothing, one a port gives, an allowance for a port's that nothing needs any
    more, and a `partial` made in a root. Every one of them is said before the build
    fails.
    """
    modules = the_shipped_modules()
    sources = {module: path.read_text(encoding="utf-8") for module, path in modules.items()}

    def where(found: list[tuple[str, int, str]]) -> str:
        return "\n".join(f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{line} {said}"
                         for module, line, said in found)

    idle = the_defaults_that_do_nothing(sources)
    given = the_defaults_a_port_gives(sources)
    stale = the_stale_port_defaults(sources)
    unchecked = the_partials_made_in_a_root(sources)

    if idle:
        print(f"these {len(idle)} default to a function that does nothing:\n"
              f"{where(idle)}\n"
              "Require it, and let the caller that means nothing say so.",
              file=sys.stderr)

    if given:
        print(f"these {len(given)} are given a default by a port:\n"
              f"{where(given)}\n"
              "Require it, or say in `LEFT_TO_THE_PORT` in scripts/layering/lists.py what "
              "takes its place when it is left out.",
              file=sys.stderr)

    if stale:
        print("these may be given a default by a port, and are given none:\n"
              + "\n".join(f"  {parameter}" for parameter in stale)
              + "\nTake them out of `LEFT_TO_THE_PORT` in scripts/layering/lists.py.",
              file=sys.stderr)

    if unchecked:
        print(f"these {len(unchecked)} make a `partial` in a root:\n"
              f"{where(unchecked)}\n"
              "Write a lambda: mypy checks the call it makes, and says nothing of an argument "
              "a `partial` leaves out.",
              file=sys.stderr)

    if idle or given or stale or unchecked:
        sys.exit(1)
