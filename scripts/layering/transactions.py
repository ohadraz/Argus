"""That a repository leaves the commit to its caller, and that nothing takes a lost
run for a failure.
"""
import ast
import sys
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from scripts.layering.lists import HANDED_ON
from scripts.layering.reading import (
    the_dotted_name_of,
    the_name_referred_to,
    the_trees_of,
    where_each_name_is_from,
)
from scripts.layering.workspace import MODULES, REPOSITORY, the_shipped_modules

# What a run taken back is raised as, and the one module that catches it.
RUN_LOST = "RunLost"
WHERE_A_LOST_RUN_IS_CAUGHT = "orchestrator.worker"

# What catches a lost run without naming it, and every other thing that stops a
# process. A bare `except` is read as the first.
EVERYTHING = frozenset({"BaseException", "BaseExceptionGroup"})

# What a block takes a connection by, or works on one it was handed by - a
# pool's, a process's own, a transaction or a cursor on one - as the last name
# of the call, a leading underscore aside.
HOLDS_A_CONNECTION = frozenset({"at_one_moment", "atomic", "connect", "connect_from_env",
                                "connection", "connections", "cursor", "pipeline",
                                "transaction", "unit_of_work"})

# What repeats a pass for as long as a process lives. Called inside such a block,
# every pass fails as the driver says it: an outage is counted as a fault, and a
# run taken back is tried again.
REPEATS_A_PASS = "pass_forever"

# What catches the driver's refusal of a write whose run was taken back, inside
# such a block: every failure, or a class of the driver's it arrives as. The
# database's own state is in no class Postgres defines, so the driver raises it
# as a plain `DatabaseError`; a pipeline cut short by it raises
# `PipelineAborted`, an `OperationalError`, over it.
EVERY_FAILURE = EVERYTHING | {"Exception", "ExceptionGroup"}
THE_REFUSAL_ARRIVES_AS = frozenset({"psycopg.Error", "psycopg.DatabaseError",
                                    "psycopg.OperationalError", "psycopg.errors.Error",
                                    "psycopg.errors.DatabaseError",
                                    "psycopg.errors.OperationalError",
                                    "psycopg.errors.PipelineAborted"})


def _the_commits_in(path: Path) -> list[int]:
    """The line of every `.commit(` call in this file."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return []  # not this guard's complaint; ruff and mypy both say so first

    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "commit"
    ]


def no_repository_commits() -> None:
    """Refuses a repository function that commits.

    A transaction belongs to whoever opened it (`postgres.unit_of_work`). A
    repository that commits ends its caller's unit part-way through, so a
    failure after it undoes only the half that came later - and inside a
    transaction block the commit is refused outright, so the function can
    never be part of a larger operation at all.
    """
    commits = [
        (path, lineno)
        for path in sorted(MODULES.glob("*/src/**/repository/**/*.py"))
        for lineno in _the_commits_in(path)
    ]

    if commits:
        print(
            "these repository functions commit, which is their caller's to do:\n"
            + "\n".join(
                f"  {path.relative_to(REPOSITORY).as_posix()}:{lineno}"
                for path, lineno in commits
            ),
            file=sys.stderr
        )
        sys.exit(1)


@dataclass(frozen=True)
class _Catch:
    """One `except`, or one `suppress`: what it catches, by dotted name as far as
    the module's imports say it, and where it stands."""

    line: int
    caught: frozenset[str]
    raises_again: bool
    function: str
    holding_a_connection: bool

    def catches(self, names: Collection[str]) -> bool:
        """Whether it catches one of `names`, given by its last name."""
        return any(caught.rpartition(".")[2] in names for caught in self.caught)


def the_lost_runs_caught_outside_the_worker(sources: Mapping[str, str]) -> list[tuple[str, int]]:
    """Every place a module but the worker catches `RunLost` by name - alone, in
    a tuple, under another name or in a `suppress` - as the module and the line.

    A run taken back is answered once, by writing nothing more, and a second
    place that caught it would be a walk going on for a run another claim holds.
    """
    return sorted(
        (module, each.line)
        for module, each in _the_catches_in(sources)
        if module != WHERE_A_LOST_RUN_IS_CAUGHT and each.catches({RUN_LOST})
    )


def what_catches_everything_and_keeps_it(
    sources: Mapping[str, str], allowed: Collection[str] = frozenset(HANDED_ON)
) -> list[tuple[str, int, str]]:
    """Every place that catches everything and does not raise it again, as the
    module, the line and the function, `allowed` aside - each named by its
    module and its name there.

    Everything is `BaseException`, `BaseExceptionGroup` or a bare `except`, and
    raising again is ending in a bare `raise`: a handler that returned before
    reaching it is not seen. Nor is a `return` in a `finally`, which drops
    whatever was on its way through.
    """
    return sorted(
        (module, each.line, each.function)
        for module, each in _the_catches_in(sources)
        if each.catches(EVERYTHING) and not each.raises_again
        and f"{module}.{each.function}" not in allowed
    )


def the_stale_hand_overs(sources: Mapping[str, str],
                         allowed: Collection[str] = frozenset(HANDED_ON)) -> list[str]:
    """Every function allowed to keep what it caught that is not there, or no
    longer catches everything."""
    keeping = {f"{module}.{function}"
               for module, _, function in what_catches_everything_and_keeps_it(sources, ())}

    return sorted(set(allowed) - keeping)


def the_failures_caught_holding_a_connection(
    sources: Mapping[str, str]
) -> list[tuple[str, int]]:
    """Every place that catches every failure, or the driver's refusal by a class
    it arrives as, inside a block that holds a connection, as the module and the
    line - unless it raises it again.

    The refusal becomes `RunLost` as it leaves the block, so a handler inside
    one meets the driver's own error, which is an `Exception`: it would take a
    lost run for a failure and go on. A handler round the whole block is no such
    thing.

    Reads what is written in the block. What is called from there, and catches
    for itself, it does not see.
    """
    return sorted(
        (module, each.line)
        for module, each in _the_catches_in(sources)
        if each.holding_a_connection and not each.raises_again
        and (each.catches(EVERY_FAILURE) or each.caught & THE_REFUSAL_ARRIVES_AS)
    )


def the_loops_inside_a_connection(sources: Mapping[str, str]) -> list[tuple[str, int]]:
    """Every place that repeats a pass inside a block that holds a connection, as
    the module and the line.

    What repeats a pass is `pass_forever`, and every function of the module that
    reaches it, itself or through another of them - which is how each root keeps its
    loop. Named in the block counts, called there or handed on to be: a function's
    body or a lambda's is in the block it is written in.

    What it does not see is a loop that another module keeps in a function of its
    own, a method reached through anything but `self` or `cls`, or a loop given
    another name by an assignment.
    """
    return sorted({
        (module, line)
        for module, tree in the_trees_of(sources).items()
        for line in _the_loops_beneath(tree, _what_repeats_a_pass_in(tree), holding=False)
    })


def _what_repeats_a_pass_in(tree: ast.AST) -> frozenset[str]:
    """The names `tree`'s module repeats a pass by: `pass_forever` under whatever
    name it was imported, and each function there that reaches it."""
    functions = [node for node in ast.walk(tree)
                 if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)]
    repeating = frozenset({REPEATS_A_PASS}) | {
        name for name, origin in where_each_name_is_from(tree).items()
        if origin.rpartition(".")[2] == REPEATS_A_PASS
    }

    while True:
        reaching = repeating | {
            function.name for function in functions
            if any(_repeats_a_pass(node, repeating) for node in ast.walk(function))
        }

        if reaching == repeating:
            return repeating

        repeating = reaching


def _repeats_a_pass(node: ast.AST, repeating: Collection[str]) -> bool:
    """Whether `node` names something that repeats a pass: `pass_forever` on
    anything it is reached through, one of `repeating` by itself, or a method of
    them on the object it is a method of."""
    match node:
        case ast.Attribute(value=ast.Name(id="self" | "cls"), attr=name):
            return name in repeating
        case ast.Attribute(attr=name):
            return name == REPEATS_A_PASS
        case ast.Name(id=name):
            return name in repeating
        case _:
            return False


def _the_loops_beneath(node: ast.AST, repeating: Collection[str], *,
                       holding: bool) -> Iterator[int]:
    """The lines in `node` that name one of `repeating` where a connection is held,
    which it is from the start where `holding`."""
    for child in ast.iter_child_nodes(node):
        held = holding

        if isinstance(child, ast.With | ast.AsyncWith):
            held = holding or any(_takes_a_connection(item.context_expr) for item in child.items)
        elif holding and isinstance(child, ast.expr) and _repeats_a_pass(child, repeating):
            yield child.lineno

        yield from _the_loops_beneath(child, repeating, holding=held)


def _the_catches_in(sources: Mapping[str, str]) -> Iterator[tuple[str, _Catch]]:
    """Every `except` and every `suppress` in these modules, with its module."""
    for module, tree in the_trees_of(sources).items():
        imported = where_each_name_is_from(tree)

        for each in _the_catches_beneath(tree, imported, function="", holding=False):
            yield module, each


def _the_catches_beneath(node: ast.AST, imported: Mapping[str, str], function: str,
                         *, holding: bool) -> Iterator[_Catch]:
    """The catches in `node`, which stands in `function` and, where `holding`,
    in a block that holds a connection. A function defined in such a block runs
    whenever it is called, so it starts holding none."""
    for child in ast.iter_child_nodes(node):
        within, held = function, holding

        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            within, held = f"{function}.{child.name}".lstrip("."), False
        elif isinstance(child, ast.Lambda):
            held = False
        elif isinstance(child, ast.With | ast.AsyncWith):
            suppressed = [_the_classes_named(argument, imported)
                          for item in child.items
                          for argument in _what_it_suppresses(item.context_expr)]

            if suppressed:
                yield _Catch(line=child.lineno, caught=frozenset().union(*suppressed),
                             raises_again=False, function=function,
                             holding_a_connection=holding)

            held = holding or any(_takes_a_connection(item.context_expr) for item in child.items)
        elif isinstance(child, ast.ExceptHandler):
            last = child.body[-1]
            yield _Catch(line=child.lineno, caught=_the_classes_named(child.type, imported),
                         raises_again=isinstance(last, ast.Raise) and last.exc is None,
                         function=function, holding_a_connection=holding)

        yield from _the_catches_beneath(child, imported, within, holding=held)


def _what_it_suppresses(entered: ast.expr) -> list[ast.expr]:
    """The classes a `suppress(...)` is given, and none for any other block."""
    return (entered.args if isinstance(entered, ast.Call)
            and the_name_referred_to(entered.func) == "suppress" else [])


def _takes_a_connection(entered: ast.expr) -> bool:
    """Whether entering this takes a connection or works on one, by the name of
    what is called."""
    if not isinstance(entered, ast.Call):
        return False

    called = the_name_referred_to(entered.func)

    return called is not None and called.lstrip("_") in HOLDS_A_CONNECTION


def _the_classes_named(caught: ast.expr | None, imported: Mapping[str, str]) -> frozenset[str]:
    """The classes an `except` names, each from where the module imported it; a
    bare one names `BaseException`."""
    if caught is None:
        return frozenset({"BaseException"})

    if isinstance(caught, ast.Tuple):
        return frozenset().union(*(_the_classes_named(each, imported) for each in caught.elts))

    named = the_dotted_name_of(caught)

    if named is None:
        return frozenset()

    first, dot, rest = named.partition(".")

    return frozenset({f"{imported.get(first, first)}{dot}{rest}"})


def nothing_takes_a_lost_run_for_a_failure() -> None:
    """Refuses each place that could: a second catch of `RunLost`, a catch of
    everything that keeps it, one of every failure where a connection is held, a
    loop that repeats a pass there, and an allowance nothing needs any more. Every
    one of them is said before the build fails.
    """
    modules = the_shipped_modules()
    sources = {module: path.read_text(encoding="utf-8") for module, path in modules.items()}

    def where(module: str, line: int) -> str:
        return f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{line}"

    caught = the_lost_runs_caught_outside_the_worker(sources)
    kept = what_catches_everything_and_keeps_it(sources)
    stale = the_stale_hand_overs(sources)
    holding = the_failures_caught_holding_a_connection(sources)
    repeated = the_loops_inside_a_connection(sources)

    if caught:
        print(
            f"these catch `{RUN_LOST}`, which `{WHERE_A_LOST_RUN_IS_CAUGHT}` alone answers:\n"
            + "\n".join(where(module, line) for module, line in caught)
            + "\nLet it by: it is no failure, and nothing is written after it.",
            file=sys.stderr
        )

    if kept:
        print(
            "these catch everything and do not raise it again:\n"
            + "\n".join(f"{where(module, line)} in {function or 'the module'}"
                        for module, line, function in kept)
            + "\nCatch `Exception`, end in a bare `raise`, or say in `HANDED_ON` in "
              "scripts/layering/lists.py who raises it instead.",
            file=sys.stderr
        )

    if stale:
        print(
            "these may keep what they catch, and catch everything no more:\n"
            + "\n".join(f"  {function}" for function in stale)
            + "\nTake them out of `HANDED_ON` in scripts/layering/lists.py.",
            file=sys.stderr
        )

    if holding:
        print(
            "these catch the database's refusal of a lost run as a failure, inside a block "
            "that holds a connection:\n"
            + "\n".join(where(module, line) for module, line in holding)
            + "\nCatch it round the block, where it is already `RunLost`, or name the "
              "failure that is meant.",
            file=sys.stderr
        )

    if repeated:
        print(
            "these repeat a pass inside a block that holds a connection, where an outage and a "
            "lost run are both the driver's error:\n"
            + "\n".join(where(module, line) for module, line in repeated)
            + "\nLet the pass take its own connection, and repeat it outside the block.",
            file=sys.stderr
        )

    if caught or kept or stale or holding or repeated:
        sys.exit(1)
