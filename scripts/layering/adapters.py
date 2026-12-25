"""That a vendor is one adapter and one line that chooses it."""
import sys
from collections.abc import Collection, Mapping

from grimp import ImportGraph

from scripts.layering.contracts import the_modules_the_contracts_see
from scripts.layering.environment import the_environment_read_where_roots_share
from scripts.layering.installs import (
    the_extras_passed_where_roots_share,
    what_the_processes_install,
)
from scripts.layering.lists import (
    ANSWERED_BY_SEVERAL,
    OF_NO_VENDOR,
    SPOKEN_ONLY_BY_ITS_ADAPTER,
    VENDORS,
    VENDORS_OF_ONE_ROOT,
)
from scripts.layering.vendors import (
    the_adapters_in,
    the_stale_allowances,
    the_vendors_named_outside_their_adapter,
    whose_adapter,
)
from scripts.layering.workspace import (
    APPS,
    APPS_CONFIGURATION,
    REPOSITORY,
    WHERE_ADAPTERS_ARE_CHOSEN,
    is_within,
    the_shipped_modules,
)


def the_ports_answered_by_several_vendors(
    graph: ImportGraph, allowed: Collection[str] = frozenset(ANSWERED_BY_SEVERAL)
) -> list[tuple[str, str, str]]:
    """Every adapter chosen for a port that more than one vendor answers, as the
    port, the vendor and the module of `apps` that chooses it, `allowed` aside.

    A port is an adapter's package less its vendor's name: `vector_store` for
    `vector_store_qdrant`, which a second store's package would be too, and
    `code_host` for `code_host.github`. Chosen is imported directly, by a root or
    in `apps.adapters`. Two vendors for one port are a swap made in one place and
    missed in another - a tier reading one platform while the other changes the
    other.

    A vendor is one `VENDORS` lists, which `the_adapters_of_no_listed_vendor` holds
    every adapter to that has settings or an SDK of its own. One with neither it
    cannot see: `alert_source.grafana` alone, whose port several vendors may answer
    in any case. A third party named for a vendor is no adapter. Empty where each
    port has one vendor.
    """
    chosen = _the_adapters_chosen(graph)
    vendors_of: dict[str, set[str]] = {}

    for port, vendor, _ in chosen:
        vendors_of.setdefault(port, set()).add(vendor)

    return sorted((port, vendor, module) for port, vendor, module in chosen
                  if len(vendors_of[port]) > 1 and port not in allowed)


def the_stale_ports_of_several_vendors(
    graph: ImportGraph, allowed: Collection[str] = frozenset(ANSWERED_BY_SEVERAL)
) -> list[str]:
    """Every port several vendors may answer that no root chooses an adapter of:
    renamed or gone, with an allowance left for whatever takes its name next. One
    vendor is no reason to call it stale, since the allowance is there so that a
    second may come."""
    return sorted(set(allowed) - {port for port, _, _ in _the_adapters_chosen(graph)})


def _the_adapters_chosen(graph: ImportGraph) -> set[tuple[str, str, str]]:
    """Every adapter a module of `apps` imports, as its port, its vendor and that
    module."""
    choosing = graph.find_descendants(APPS) if APPS in graph.modules else set()

    return {
        (_the_port_of(adapter, vendor), vendor, module)
        for module in choosing
        for adapter in graph.find_modules_directly_imported_by(module)
        if not graph.is_module_squashed(adapter) and not is_within(adapter, {APPS})
        for vendor in whose_adapter(adapter)
    }


def _the_port_of(adapter: str, vendor: str) -> str:
    """The package an adapter is in, less its vendor's name where that is part of
    the package's own."""
    package = adapter.partition(".")[0]
    port = f"_{package}_"

    for spelling in VENDORS[vendor]:
        port = port.replace(f"_{spelling.replace(' ', '_')}_", "_")

    return port.strip("_") or package


def the_adapters_of_no_listed_vendor(
    sources: Mapping[str, str],
    allowed: Collection[str] = frozenset(OF_NO_VENDOR),
    spoken: Collection[str] = frozenset(SPOKEN_ONLY_BY_ITS_ADAPTER.values())
) -> list[str]:
    """Every adapter named for no vendor `VENDORS` lists, by module, `allowed` and
    what is beneath it aside.

    An adapter is a module that declares settings on `AdapterSettings` - directly,
    or on another such class - or one of `spoken`, the only packages that may import
    a vendor's SDK. The rules over vendors know the listed ones alone, so an adapter
    for another could be named anywhere, or answer a port beside the vendor it was
    to replace, and nothing would say so. Empty where each is named for one.
    """
    return sorted(adapter for adapter in the_adapters_in(sources) | set(spoken)
                  if not whose_adapter(adapter) and not is_within(adapter, allowed))


def the_stale_adapters_of_no_vendor(
    sources: Mapping[str, str],
    allowed: Collection[str] = frozenset(OF_NO_VENDOR),
    spoken: Collection[str] = frozenset(SPOKEN_ONLY_BY_ITS_ADAPTER.values())
) -> list[str]:
    """Every module allowed to be an adapter of no vendor that is not there, is no
    adapter, or is named for a vendor after all."""
    unnamed = the_adapters_of_no_listed_vendor(sources, (), spoken)

    return sorted(each for each in allowed
                  if not any(is_within(adapter, {each}) for adapter in unnamed))


def the_vendors_named_by_a_root(
    sources: Mapping[str, str], allowed: Mapping[str, frozenset[str]] = VENDORS_OF_ONE_ROOT
) -> list[tuple[str, int, str, str]]:
    """Every place a process's root names a vendor, as
    `the_vendors_named_outside_their_adapter` says it, but for the vendors
    `allowed` leaves to the module as its alone to build.

    An adapter that several roots build is chosen in `apps.adapters` and taken
    from there under its port's name, so that swapping the vendor edits its
    adapter and that place. Named is more than imported: a root reading a setting
    by its vendor's name is one the swap would have to edit too. Empty where no
    root names a vendor it does not build alone.
    """
    return the_vendors_named_outside_their_adapter(
        {module: source for module, source in sources.items() if is_within(module, {APPS})},
        wiring={WHERE_ADAPTERS_ARE_CHOSEN},
        allowed=allowed
    )


def an_adapter_is_chosen_in_one_place(graph: ImportGraph) -> None:
    """Refuses what keeps a vendor from being one adapter and one line that chooses
    it: a process reaching through what roots share past what it installs, a port
    two vendors answer, an adapter of a vendor nobody listed, a root naming a vendor
    it does not build alone, the environment read in what roots share, and an
    allowance nothing needs any more. Every one of them is said before the build
    fails.
    """
    modules = the_shipped_modules()
    sources = {module: path.read_text(encoding="utf-8") for module, path in modules.items()}

    def where(module: str) -> str:
        return modules[module].relative_to(REPOSITORY).as_posix()

    passed = the_extras_passed_where_roots_share(
        graph, what_the_processes_install(), the_modules_the_contracts_see()
    )
    several = the_ports_answered_by_several_vendors(graph)
    several_stale = the_stale_ports_of_several_vendors(graph)
    unlisted = the_adapters_of_no_listed_vendor(sources)
    unlisted_stale = the_stale_adapters_of_no_vendor(sources)
    named = the_vendors_named_by_a_root(sources)
    # The roots' allowances alone: that place names whatever vendors it chooses.
    named_stale = the_stale_allowances(sources, wiring=(), allowed=VENDORS_OF_ONE_ROOT)
    read = the_environment_read_where_roots_share(sources)

    if passed:
        print(
            "these processes run, through the module between, a workspace package "
            "they do not install:\n"
            + "\n".join(f"  {root} -> {shared} -> {package}"
                        for root, shared, package in passed)
            + f"\nAdd the package to the process's extra in "
              f"{APPS_CONFIGURATION.relative_to(REPOSITORY).as_posix()}, or put what needs it "
              "in a module the process does not reach.",
            file=sys.stderr
        )

    if several:
        print(
            "more than one vendor answers these ports:\n"
            + "\n".join(f"  {port}: {vendor}, chosen by {module}"
                        for port, vendor, module in several)
            + "\nChoose one vendor everywhere, or say in `ANSWERED_BY_SEVERAL` in "
              "scripts/layering/lists.py why several may answer it.",
            file=sys.stderr
        )

    if several_stale:
        print(
            "several vendors may answer these ports, and no root chooses an "
            "adapter of them:\n"
            + "\n".join(f"  {port}" for port in several_stale)
            + "\nTake them out of `ANSWERED_BY_SEVERAL` in scripts/layering/lists.py.",
            file=sys.stderr
        )

    if unlisted:
        print(
            "these adapters are named for no vendor in `VENDORS`:\n"
            + "\n".join(f"  {adapter}" for adapter in unlisted)
            + "\nName the module for its vendor and list the vendor there, or say in "
              "`OF_NO_VENDOR` in scripts/layering/lists.py why there is none.",
            file=sys.stderr
        )

    if unlisted_stale:
        print(
            "these may be adapters of no vendor, and are not, or are not there:\n"
            + "\n".join(f"  {adapter}" for adapter in unlisted_stale)
            + "\nTake them out of `OF_NO_VENDOR` in scripts/layering/lists.py.",
            file=sys.stderr
        )

    if named:
        lines: dict[tuple[str, str], list[int]] = {}

        for module, line, vendor, _ in named:
            if line not in (on := lines.setdefault((module, vendor), [])):
                on.append(line)

        print(
            f"these {len(lines)} name a vendor in a root that does not build it "
            "alone:\n"
            + "\n".join(f"  {where(module)} -> {vendor}, on {', '.join(map(str, on))}"
                        for (module, vendor), on in lines.items())
            + f"\nChoose the adapter in `{WHERE_ADAPTERS_ARE_CHOSEN}` and take it from there under "
              "its port's name, or say in `BUILT_BY_ONE_ROOT` in scripts/layering/lists.py what "
              "that root alone builds it for.",
            file=sys.stderr
        )

    if named_stale:
        print(
            "these roots may name a vendor they name no more, or are not there:\n"
            + "\n".join(f"  {allowance}" for allowance in named_stale)
            + "\nTake them out of `BUILT_BY_ONE_ROOT` in scripts/layering/lists.py.",
            file=sys.stderr
        )

    if read:
        print(
            "these read the environment beneath `apps` and in no root:\n"
            + "\n".join(f"  {where(module)}:{line} -> {said}" for module, line, said in read)
            + "\nLet the root build the settings and hand them over. A class given its port's "
              "name is renamed where it is imported (`import ... as ...`): an assignment uses it.",
            file=sys.stderr
        )

    if any((passed, several, several_stale, unlisted, unlisted_stale, named, named_stale, read)):
        sys.exit(1)
