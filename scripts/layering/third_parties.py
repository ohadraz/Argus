"""Which modules from outside the workspace a package may import: each vendor's SDK
its adapter alone, the database's driver the store alone, Python's own parser the
package that reads code alone, the kernel its own two, and the walk no store the
fence cannot reach.
"""
import copy
import sys
import tomllib
from collections.abc import Iterable, Mapping
from typing import Any

from grimp import ImportGraph

from scripts.layering.lists import (
    SPOKEN_ONLY_BY_ITS_ADAPTER,
    SPOKEN_TO_THE_DRIVER_BY,
    STORES_THE_FENCE_CANNOT_REACH,
    THE_DRIVER,
    THE_KERNEL_S_DEPENDENCIES,
    THE_KERNEL_S_THIRD_PARTIES,
    THE_PARSERS,
    THE_READER_OF_CODE,
    THE_WAY_RECALL_READS,
)
from scripts.layering.workspace import (
    KERNEL,
    MODULES,
    REPOSITORY,
    is_within,
    the_distribution_named_by,
)

KERNEL_CONFIGURATION = MODULES / KERNEL / "pyproject.toml"


def the_chains_to_a_store_the_fence_cannot_reach(
    graph: ImportGraph, walk: Iterable[str]
) -> list[tuple[str, ...]]:
    """Every way a package that walks an incident reaches a store with no fence.

    Each chain begins in one of `walk` and ends at one of the SDKs, directly or
    through anything in between - a walk calling the store's writer writes as
    surely as one holding the client. Recall's one read is taken out of `graph`
    first, so a chain that ends in it is no chain; `graph` is changed by that,
    and is the caller's to have built for this.

    Empty where the walk holds to the rule, which is the whole of what passing
    means.
    """
    reader, read = THE_WAY_RECALL_READS

    if reader in graph.modules and graph.direct_import_exists(importer=reader, imported=read):
        graph.remove_import(importer=reader, imported=read)

    return sorted(
        chain
        for package in sorted(walk) if package in graph.modules
        for store in STORES_THE_FENCE_CANNOT_REACH if store in graph.modules
        for chain in graph.find_shortest_chains(importer=package, imported=store)
    )


def the_vendors_spoken_past_their_adapter(graph: ImportGraph) -> list[tuple[str, str]]:
    """Every module that imports a vendor's SDK without being its adapter, with
    the SDK it imports.

    Direct imports only: a module reaching the SDK through its adapter is using
    the port's other side, which is what the adapter is for. Empty where every
    SDK is spoken by its adapter alone.
    """
    return sorted(
        (importer, vendor)
        for vendor, adapter in SPOKEN_ONLY_BY_ITS_ADAPTER.items() if vendor in graph.modules
        for importer in graph.find_modules_that_directly_import(vendor)
        if importer != adapter and not importer.startswith(f"{adapter}.")
    )


def the_driver_spoken_past_the_store(graph: ImportGraph) -> list[tuple[str, str]]:
    """Every module that imports the database's driver without being one of
    `SPOKEN_TO_THE_DRIVER_BY` or inside one, with the part of the driver it
    imports.

    Direct imports only, as for a vendor's SDK: a module reaching the driver
    through `postgres` holds what `postgres` hands it. Empty where the driver
    is spoken to by those alone.
    """
    return sorted(
        (importer, driver)
        for driver in THE_DRIVER if driver in graph.modules
        for importer in graph.find_modules_that_directly_import(driver)
        if not any(importer == speaker or importer.startswith(f"{speaker}.")
                   for speaker in SPOKEN_TO_THE_DRIVER_BY)
    )


def the_driver_is_spoken_to_by_the_store_alone(graph: ImportGraph) -> None:
    """Refuses a module that imports the database's driver past the store."""
    spoken = the_driver_spoken_past_the_store(graph)

    if spoken:
        print(
            "these import the database's driver, which only "
            + ", ".join(SPOKEN_TO_THE_DRIVER_BY) + " may:\n"
            + "\n".join(f"  {importer} -> {driver}" for importer, driver in spoken)
            + "\nHold a `postgres.UnitOfWork`, and catch `postgres.StoreError`.",
            file=sys.stderr
        )
        sys.exit(1)


def the_source_read_past_its_reader(graph: ImportGraph) -> list[tuple[str, str]]:
    """Every module that imports one of `THE_PARSERS` without being
    `THE_READER_OF_CODE` or inside it, with the parser it imports.

    Direct imports only: a module that asks the reader what a file says is what the
    reader is for. Empty where code is read in the one place alone.
    """
    return sorted(
        (importer, parser)
        for parser in THE_PARSERS if parser in graph.modules
        for importer in graph.find_modules_that_directly_import(parser)
        if not is_within(importer, {THE_READER_OF_CODE})
    )


def source_is_read_by_its_reader_alone(graph: ImportGraph) -> None:
    """Says each module that parses source past `code_reading`, over the graph of the
    whole workspace. Says and does not refuse: a rule fails the build only once CI has
    shown it green."""
    read = the_source_read_past_its_reader(graph)

    if read:
        print(
            f"REPORTED, NOT REFUSED - these parse source, which only {THE_READER_OF_CODE} "
            "may:\n"
            + "\n".join(f"  {importer} -> {parser}" for importer, parser in read)
            + "\nAsk the file's language: `code_reading.the_language_of`."
        )
    else:
        print(f"No module but {THE_READER_OF_CODE}'s parses source.")


def every_vendor_is_spoken_by_its_adapter_alone(graph: ImportGraph) -> None:
    """Refuses a module that reaches a vendor's SDK past the port."""
    spoken = the_vendors_spoken_past_their_adapter(graph)

    if spoken:
        print(
            "these import a vendor's SDK that only its adapter may:\n"
            + "\n".join(
                f"  {importer} -> {vendor}\n      only {SPOKEN_ONLY_BY_ITS_ADAPTER[vendor]} may"
                for importer, vendor in spoken
            )
            + "\nHold the port, and let the process's root build the adapter.",
            file=sys.stderr
        )
        sys.exit(1)


def the_kernel_s_imports_past_its_third_parties(graph: ImportGraph) -> list[tuple[str, str]]:
    """Every module of the kernel that imports a third party beyond its own, with
    the third party.

    A third party is what a graph built with externals squashes, and the
    standard library is none. Direct imports only: a third party reached through
    one of the kernel's own is that one's dependency. Empty where the kernel
    imports nothing but its own.
    """
    kernel = {KERNEL} | (graph.find_descendants(KERNEL) if KERNEL in graph.modules else set())

    return sorted(
        (importer, imported)
        for imported in graph.modules
        if graph.is_module_squashed(imported)
        and imported not in THE_KERNEL_S_THIRD_PARTIES
        and imported not in sys.stdlib_module_names
        for importer in graph.find_modules_that_directly_import(imported)
        if importer in kernel
    )


def the_kernel_s_dependencies_past_its_own(configuration: Mapping[str, Any]) -> list[str]:
    """Every distribution the kernel's configuration installs beyond its own
    two - a dependency, or one an extra adds - read from its `pyproject.toml`,
    as `configuration`.

    An extra counts: it is a dependency an importer opts into, and the kernel
    has none to offer - each is the package that speaks it.
    """
    project = configuration.get("project", {})
    requirements = [
        *project.get("dependencies", []),
        *(requirement for extra in project.get("optional-dependencies", {}).values()
          for requirement in extra)
    ]

    return sorted({the_distribution_named_by(requirement) for requirement in requirements}
                  - THE_KERNEL_S_DEPENDENCIES)


def the_kernel_installs_its_own_alone(graph: ImportGraph) -> None:
    """Refuses a kernel that imports or declares a third party beyond its own."""
    imported = the_kernel_s_imports_past_its_third_parties(graph)

    with KERNEL_CONFIGURATION.open("rb") as configuration:
        declared = the_kernel_s_dependencies_past_its_own(tomllib.load(configuration))

    if imported or declared:
        declared_in = KERNEL_CONFIGURATION.relative_to(REPOSITORY).as_posix()

        print(
            "the kernel reaches past its own third parties:\n"
            + "".join(f"  {importer} -> {third_party}\n" for importer, third_party in imported)
            + "".join(f"  {declared_in} declares {distribution}\n" for distribution in declared)
            + f"The kernel installs {', '.join(sorted(THE_KERNEL_S_DEPENDENCIES))} and "
              "nothing else; move what needs more into a package of its own.",
            file=sys.stderr
        )
        sys.exit(1)


def the_walk_reaches_no_store_the_fence_cannot_reach(graph: ImportGraph,
                                                     walk: set[str]) -> None:
    """Refuses a walk that can write somewhere the fence cannot stop it, over the
    graph of the whole workspace with the third parties in it - a copy, since
    the rule takes recall's one read out of the graph it is handed."""
    reached = the_chains_to_a_store_the_fence_cannot_reach(copy.deepcopy(graph), walk)

    if reached:
        print(
            "these reach a store the fence cannot reach, from a package that walks "
            "an incident:\n"
            + "\n".join(f"  {' -> '.join(chain)}" for chain in reached)
            + "\nThe walk files what it means to keep as a row, and tells people "
              "through the event log.",
            file=sys.stderr
        )
        sys.exit(1)
