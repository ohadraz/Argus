"""What every process does as it starts: ask for the clock, and wait for the
database it reaches.
"""
import ast
import sys
from collections.abc import Collection, Mapping

from grimp import ImportGraph

from scripts.layering.lists import WAIT_FOR_NO_DATABASE
from scripts.layering.reading import the_name_referred_to, the_trees_of
from scripts.layering.workspace import (
    APPS,
    REPOSITORY,
    WHERE_STARTS_ARE_SHARED,
    is_within,
    the_roots_in,
    the_shipped_modules,
)

# The database's package, and where a root waits for a database that is out of reach
# as it starts.
THE_DATABASE = "postgres"
THE_WAIT_FOR_THE_DATABASE = f"{WHERE_STARTS_ARE_SHARED}.database"

# What each process's root asks for first thing in its entry point: the clock the
# stack runs on, so that a stack configured by half is refused as the process
# starts rather than at the first timestamp a walk writes.
THE_CLOCK = "the_clock"
ENTRY_POINT = "main"


def the_processes_not_waiting_for_the_database(
    graph: ImportGraph,
    waiting_for_none: Collection[str] = frozenset(WAIT_FOR_NO_DATABASE)
) -> list[str]:
    """Every process whose root imports the database's package and not the shared
    wait for it, by the process's name, but for those `waiting_for_none`.

    One left out ends as it starts whenever the database is out of reach, and uses
    up a start that is only given so many times. By process and not by module: the
    worker's root is several, and one of them opens the pools for all.

    What it does not see: whether the wait is called, and over everything the
    process opens. An import nothing uses is `ruff`'s to refuse. Empty where every
    process that reaches the database waits for it.
    """
    return sorted(_the_processes_importing(THE_DATABASE, graph)
                  - _the_processes_importing(THE_WAIT_FOR_THE_DATABASE, graph)
                  - set(waiting_for_none))


def the_stale_waits_for_none(
    graph: ImportGraph,
    waiting_for_none: Collection[str] = frozenset(WAIT_FOR_NO_DATABASE)
) -> list[str]:
    """Every process allowed to wait for no database that waits for one, reaches
    none, or is not there."""
    return sorted(set(waiting_for_none)
                  - set(the_processes_not_waiting_for_the_database(graph, waiting_for_none=())))


def _the_processes_importing(imported: str, graph: ImportGraph) -> set[str]:
    """Every process a module of whose root imports `imported` itself, or a module
    beneath it."""
    return {module.split(".")[1]
            for module in the_roots_in(graph)
            if any(is_within(each, {imported})
                   for each in graph.find_modules_directly_imported_by(module))}


def every_process_waits_for_the_database(graph: ImportGraph) -> None:
    """Refuses a process that does not wait for a database out of reach as it starts,
    and an allowance nothing needs any more."""
    ending = the_processes_not_waiting_for_the_database(graph)
    stale = the_stale_waits_for_none(graph)

    if ending:
        print(
            "these processes reach the database and do not wait for one out of reach as "
            "they start:\n"
            + "\n".join(f"  {APPS}.{process}" for process in ending)
            + f"\nOpen it through `{THE_WAIT_FOR_THE_DATABASE}`, or say in "
              "`WAIT_FOR_NO_DATABASE` in scripts/layering/lists.py why it is not waited for.",
            file=sys.stderr
        )

    if stale:
        print(
            "these processes may wait for no database, and wait for one or reach none:\n"
            + "\n".join(f"  {APPS}.{process}" for process in stale)
            + "\nTake them out of `WAIT_FOR_NO_DATABASE` in scripts/layering/lists.py.",
            file=sys.stderr
        )

    if ending or stale:
        sys.exit(1)


def the_roots_reading_the_clock_late(sources: Mapping[str, str]) -> list[str]:
    """Every root whose entry point does anything before it asks for the clock,
    by module.

    A root is a module under `apps` that defines `main`; its docstring aside,
    the first thing `main` does is call `the_clock`. Empty where every root asks
    first.
    """
    late: list[str] = []

    for module, tree in the_trees_of(
        {module: source for module, source in sources.items() if is_within(module, {APPS})}
    ).items():
        for node in getattr(tree, "body", []):
            if not (isinstance(node, ast.FunctionDef) and node.name == ENTRY_POINT):
                continue

            body = node.body[1:] if ast.get_docstring(node) is not None else node.body
            first = body[0] if body else None

            if not (isinstance(first, ast.Expr) and isinstance(first.value, ast.Call)
                    and the_name_referred_to(first.value.func) == THE_CLOCK):
                late.append(module)

    return sorted(late)


def every_root_reads_the_clock_first() -> None:
    """Refuses a root whose `main` does anything before it asks for the clock."""
    modules = the_shipped_modules()
    late = the_roots_reading_the_clock_late(
        {module: path.read_text(encoding="utf-8")
         for module, path in modules.items() if is_within(module, {APPS})}
    )

    if late:
        print(
            "these roots do something before they ask for the clock:\n"
            + "\n".join(f"  {modules[module].relative_to(REPOSITORY).as_posix()}"
                        for module in late)
            + f"\nCall `{THE_CLOCK}()` first thing in `{ENTRY_POINT}`.",
            file=sys.stderr
        )
        sys.exit(1)
