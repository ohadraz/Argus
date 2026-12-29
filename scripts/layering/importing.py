"""What importing a module runs, and that no contract is passed by a package's front
that runs what the contract forbids.
"""
from collections.abc import Collection, Iterable, Mapping
from fnmatch import fnmatchcase
from typing import Any

from grimp import ImportGraph

from scripts.layering.contracts import the_contracts, the_modules_the_contracts_see
from scripts.layering.workspace import is_within

FORBIDDEN_CONTRACT = "forbidden"
ANY_NAME = "*"


def what_importing_runs(module: str, graph: ImportGraph, *,
                        within: Collection[str]) -> dict[str, str]:
    """Every module of the packages `within` that importing `module` runs, however
    many of them away, and each package one sits in, which runs before it - each with
    the module that brought it. What is reached only through a module outside them is
    not followed."""
    ran: dict[str, str] = {}
    waiting = [module]

    while waiting:
        importer = waiting.pop()

        for imported in graph.find_modules_directly_imported_by(importer):
            for each in _it_and_the_packages_it_sits_in(imported):
                if is_within(each, within) and each not in ran:
                    ran[each] = importer
                    waiting.append(each)

    return ran


def what_a_front_runs_past_its_contract(
    graph: ImportGraph,
    contracts: Iterable[Mapping[str, Any]],
    workspace: Collection[str]
) -> list[tuple[str, str]]:
    """Every contract that forbids an import and relaxes nothing, held to what
    importing its sources runs: its name, and the chain from a source to the module it
    forbids, as text.

    Import-linter reads the imports a module writes, and importing any module of a
    package runs the package's `__init__` first, the module's own package among them.
    So a contract can be kept while the process it is about loads what it forbids. One
    that ignores an import, or allows an indirect one, has said already that
    its sources may run more than they name, and is left alone. Empty where no front
    brings a source what its contract forbids.
    """
    return sorted({
        (str(contract["name"]), chain)
        for contract in contracts
        if contract.get("type") == FORBIDDEN_CONTRACT
        and not contract.get("ignore_imports") and not contract.get("allow_indirect_imports")
        for source in _all_under(_named_by(contract["source_modules"], graph, workspace), graph)
        for chain in _what_it_forbids_and_runs(source, contract["forbidden_modules"], graph,
                                               workspace)
    })


def no_contract_is_passed_by_a_front(graph: ImportGraph) -> None:
    """Says each contract that what importing its sources runs would break, by an
    import they write or by one a package's front makes, over the graph of the whole
    workspace. Says and does not refuse: a rule fails the build only once CI has shown
    it green."""
    passed = what_a_front_runs_past_its_contract(graph, the_contracts(),
                                                 the_modules_the_contracts_see())

    if passed:
        print(
            "REPORTED, NOT REFUSED - importing these runs what their contract forbids, "
            "by an import they write or by one a package's front makes:\n"
            + "\n".join(f"  {contract}\n      {chain}" for contract, chain in passed)
            + "\nA package's `__init__` runs before any module of it: where a chain "
            "passes through one, have it import nothing, and name the module instead."
        )
    else:
        print("No package's front brings a contract's sources what the contract forbids.")


def _what_it_forbids_and_runs(source: str,
                              forbidden: Iterable[str],
                              graph: ImportGraph,
                              workspace: Collection[str]) -> list[str]:
    """The chain from `source` to each forbidden module importing it runs, where the
    forbidden one is not itself brought by another forbidden one."""
    refused = _named_by(forbidden, graph, workspace) - {source.partition(".")[0]}
    ran: dict[str, str] = {}

    for front in _it_and_the_packages_it_sits_in(source):
        if front != source:
            ran.setdefault(front, source)

        for module, brought_by in what_importing_runs(front, graph, within=workspace).items():
            ran.setdefault(module, brought_by)

    return [_the_chain(source, module, ran)
            for module, brought_by in ran.items()
            if is_within(module, refused) and not is_within(brought_by, refused)]


def _named_by(patterns: Iterable[str], graph: ImportGraph, workspace: Collection[str]) -> set[str]:
    """The modules these patterns name, a `*` in one standing for any name of its
    own level, as import-linter reads one."""
    return {module
            for pattern in patterns
            for module in ([pattern] if ANY_NAME not in pattern
                           else [each for each in graph.modules
                                 if is_within(each, workspace)
                                 and each.count(".") == pattern.count(".")
                                 and fnmatchcase(each, pattern)])}


def _the_chain(source: str, module: str, brought_by: Mapping[str, str]) -> str:
    """From `source` to `module`, by what brought each."""
    chain = [module]

    while chain[-1] != source:
        chain.append(brought_by[chain[-1]])

    return " -> ".join(reversed(chain))


def _it_and_the_packages_it_sits_in(module: str) -> list[str]:
    """`web_pages`, `web_pages.views` and `web_pages.views.incidents`, for the last."""
    parts = module.split(".")

    return [".".join(parts[:depth]) for depth in range(1, len(parts) + 1)]


def _all_under(packages: Iterable[str], graph: ImportGraph) -> set[str]:
    """Each of these modules, and every module beneath it."""
    return {module
            for package in packages
            for module in {package, *graph.find_descendants(package)}}
