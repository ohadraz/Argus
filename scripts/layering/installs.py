"""That a process installs what it runs, and a vendor's client comes with its
adapter alone.
"""
import re
import sys
import tomllib
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from grimp import ImportGraph

from scripts.layering.contracts import the_modules_the_contracts_see
from scripts.layering.lists import SPOKEN_ONLY_BY_ITS_ADAPTER, WITHOUT_A_PORT
from scripts.layering.vendors import the_adapters_in, whose_adapter
from scripts.layering.workspace import (
    APPS,
    APPS_CONFIGURATION,
    KERNEL,
    MODULES,
    PORT,
    REPOSITORY,
    WHERE_ROOTS_SHARE,
    WORKSPACE_DISTRIBUTION,
    is_within,
    the_distribution_named_by,
    the_roots_in,
    the_shipped_modules,
)


def the_workspace_packages_named_by(requirements: Iterable[str]) -> set[str]:
    """The workspace packages these requirements install, by import name.

    A workspace package is distributed as `argus-<package>`, so the name is the
    distribution's without the prefix and without its extras or version. Third
    parties are left out: a distribution's name is not its import name.
    """
    named: set[str] = set()

    for requirement in requirements:
        distribution = the_distribution_named_by(requirement)

        if distribution.startswith(WORKSPACE_DISTRIBUTION):
            named.add(distribution.removeprefix(WORKSPACE_DISTRIBUTION))

    return named


def what_each_process_installs(configuration: Mapping[str, Any]) -> dict[str, set[str]]:
    """The workspace packages each process's root may import, by process: its
    own extra's, the base dependencies every root takes, and the roots' own
    package - read from the roots' `pyproject.toml`, as `configuration`."""
    project = configuration.get("project", {})
    base = the_workspace_packages_named_by(project.get("dependencies", []))

    return {
        process: base | the_workspace_packages_named_by(requirements) | {APPS}
        for process, requirements in project.get("optional-dependencies", {}).items()
    }


def the_extras_each_process_installs(configuration: Mapping[str, Any]
                                     ) -> dict[str, set[tuple[str, str]]]:
    """The extras of workspace packages each process installs, by process, each
    as the package and the extra: its own extra's and the base dependencies' -
    read from the roots' `pyproject.toml`, as `configuration`."""
    project = configuration.get("project", {})
    base = project.get("dependencies", [])

    return {
        process: {(package, extra)
                  for requirement in [*base, *requirements]
                  for package in the_workspace_packages_named_by([requirement])
                  for extra in _the_extras_named_by(requirement)}
        for process, requirements in project.get("optional-dependencies", {}).items()
    }


def _the_extras_named_by(requirement: str) -> set[str]:
    """The extras a requirement asks for, spelled as a module is: a
    distribution's `target-service` and `target_service` are one extra."""
    asked = re.search(r"\[([^\]]*)\]", requirement.partition(";")[0])
    named = asked[1].split(",") if asked else []

    return {_as_a_module(extra) for extra in named if extra.strip()}


def _as_a_module(name: str) -> str:
    """A distribution's or an extra's name, spelled as the module it names is."""
    return name.strip().replace("-", "_")


def the_adapters_run_without_their_extra(
    graph: ImportGraph,
    installed: Mapping[str, set[tuple[str, str]]],
    ports: Mapping[str, Mapping[str, Any]]
) -> list[tuple[str, str, str]]:
    """Every adapter a root's process runs and does not install the client of, as
    the root's module, the module that imports the adapter - itself, or one that
    roots share - and the extra the process should name.

    `ports` is each port package's `pyproject.toml`, and an adapter whose package
    declares no extra for it brings no client. Without this a root would pass
    wherever another process's extra installs the same client, and fail in its own
    image. Empty where every process names the extra of every adapter it runs.
    """
    declared = {package: set(_what_each_extra_installs(configuration))
                for package, configuration in ports.items()}

    return sorted({
        (module, importer, f"{package}[{extra}]")
        for module in the_roots_in(graph)
        for importer in {module, *_what_importing_runs(module, graph, within=WHERE_ROOTS_SHARE)}
        for imported in graph.find_modules_directly_imported_by(importer)
        for package in [imported.partition(".")[0]]
        for extra in [_the_extra_of(imported, declared.get(package, set()))]
        if extra is not None and (package, extra) not in installed.get(module.split(".")[1], set())
    })


def the_clients_imported_past_their_adapter(
    graph: ImportGraph,
    ports: Mapping[str, Mapping[str, Any]]
) -> list[tuple[str, str]]:
    """Every module of a port's package that imports what an extra installs and
    is not that extra's adapter, as the module and what it imports.

    What the package's own dependencies install too is not one: it is there for
    whoever imports it, and `what_an_extra_does_not_hold_back` says it is named
    twice. Empty where each client is its adapter's alone.
    """
    past = set()

    for package, configuration in ports.items():
        extras = _what_each_extra_installs(configuration)
        held_back = set().union(*extras.values()) - _what_the_base_installs(configuration)

        for module in _the_modules_of_the_package(package, graph):
            its_own = extras.get(_the_extra_of(module, extras) or "", set())
            past |= {(module, client)
                     for client in (_the_packages_imported_by(module, graph) & held_back) - its_own}

    return sorted(past)


def what_an_extra_does_not_hold_back(
    graph: ImportGraph,
    ports: Mapping[str, Mapping[str, Any]]
) -> list[tuple[str, str]]:
    """Everything a port's package names in an adapter's extra to no purpose, as
    the extra and what it names: what the package's own dependencies install
    already, and what the adapter does not import.

    The second is also how a distribution imported under another name than its own
    is said, since no rule here could follow it: it is reported, never passed.
    """
    idle = set()

    for package, configuration in ports.items():
        base = _what_the_base_installs(configuration)
        extras = _what_each_extra_installs(configuration)

        for extra, clients in extras.items():
            imported = {name for module in _the_modules_of_the_package(package, graph)
                        if _the_extra_of(module, extras) == extra
                        for name in _the_packages_imported_by(module, graph)}
            idle |= {(f"{package}[{extra}]", client)
                     for client in clients if client in base or client not in imported}

    return sorted(idle)


def the_clients_installed_with_the_port(
    graph: ImportGraph,
    ports: Mapping[str, Mapping[str, Any]]
) -> list[tuple[str, str]]:
    """Each of a port's package's own dependencies, the kernel aside, that nothing its
    front door reaches inside the package imports, as the package and what it is
    imported as.

    Only an adapter could want it, and whoever installs the port alone would
    install it: a client nobody put in an extra, which no rule over the extras can
    see. A package of the workspace's is one as much as a vendor's is, since it
    installs what it is written in - `http_applying` brings an HTTP client. A
    distribution imported under another name than its own is reported too, never
    passed. Empty where each is what the port is written in.
    """
    # The kernel is left out by name: every package has it, whether its port says a
    # type of it or its adapter alone does, and what it may install is held by a rule
    # of its own.
    return sorted(
        (package, client)
        for package, configuration in ports.items()
        for reached in [{package, *_what_importing_runs(package, graph, within={package})}]
        for client in _what_the_base_installs(configuration) - {KERNEL}
        if not any(client in _the_packages_imported_by(module, graph) for module in reached)
    )


def the_packages_holding_an_adapter_and_no_port(
    sources: Mapping[str, str],
    allowed: Collection[str] = frozenset(WITHOUT_A_PORT),
    spoken: Collection[str] = frozenset(SPOKEN_ONLY_BY_ITS_ADAPTER.values())
) -> list[str]:
    """Every package that holds an adapter, is not named for its vendor and keeps no
    module `port`, `allowed` aside.

    An adapter is what `the_adapters_of_no_listed_vendor` takes for one, and a
    module named for a vendor. The rules over a vendor's client know a port's
    package by that module, so one without it could install anything and nothing
    would say so. A package named for its vendor is the adapter whole, and whoever
    installs it wants the client.
    """
    adapters = (the_adapters_in(sources) | set(spoken)
                | {module for module in sources if whose_adapter(module)})

    return sorted({
        package
        for adapter in adapters
        for package in [adapter.partition(".")[0]]
        if package not in allowed and f"{package}.{PORT}" not in sources
        and not (whose_adapter(package) and whose_adapter(package) == whose_adapter(adapter))
    })


def the_stale_packages_without_a_port(
    sources: Mapping[str, str],
    allowed: Collection[str] = frozenset(WITHOUT_A_PORT),
    spoken: Collection[str] = frozenset(SPOKEN_ONLY_BY_ITS_ADAPTER.values())
) -> list[str]:
    """Every package allowed to hold an adapter and no port that is not there, keeps
    a port, holds no adapter or is named for its vendor."""
    return sorted(set(allowed)
                  - set(the_packages_holding_an_adapter_and_no_port(sources, (), spoken)))


def _the_extra_of(module: str, extras: Collection[str]) -> str | None:
    """Which of a package's extras is for the adapter `module` is part of: the one
    the module is named for, as `stripe`'s are `stripe_adapter` and
    `stripe_settings`, or `None` for a module of no adapter."""
    parts = module.split(".")

    return next((extra for extra in sorted(extras, key=len, reverse=True)
                 if len(parts) > 1 and (parts[1] == extra or parts[1].startswith(f"{extra}_"))),
                None)


def _what_each_extra_installs(configuration: Mapping[str, Any]) -> dict[str, set[str]]:
    """What each extra a package declares names, by extra, as it is imported."""
    declared = configuration.get("project", {}).get("optional-dependencies", {})

    return {_as_a_module(extra): _the_names_imported_from(requirements)
            for extra, requirements in declared.items()}


def _what_the_base_installs(configuration: Mapping[str, Any]) -> set[str]:
    """What a package's own dependencies name, as it is imported."""
    return _the_names_imported_from(configuration.get("project", {}).get("dependencies", []))


def _the_names_imported_from(requirements: Iterable[str]) -> set[str]:
    """What each requirement is imported as, taken to be its distribution's own
    name - which holds of every client an adapter here is written in."""
    return {
        _as_a_module(the_distribution_named_by(requirement).removeprefix(WORKSPACE_DISTRIBUTION))
        for requirement in requirements
    }


def _the_modules_of_the_package(package: str, graph: ImportGraph) -> set[str]:
    """Every module of `package`, its front door with them."""
    return {package, *graph.find_descendants(package)} if package in graph.modules else set()


def the_processes_reaching_past_their_extra(
    graph: ImportGraph,
    installs: Mapping[str, set[str]],
    workspace: Collection[str]
) -> list[tuple[str, str]]:
    """Every workspace package a root imports that its process does not install,
    as the importing module and the package.

    A module's process is the name under `apps` it sits in: `apps.web`, or
    `apps.worker.assembling`. A root whose process has no extra is a process
    nobody can install, and everything it imports is refused. Direct imports
    only: what a package imports in turn is that package's own dependencies'
    to install, and what a root reaches through a place roots share, which is no
    process, is `the_extras_passed_where_roots_share`'s to say. Only
    `workspace`'s packages are held to it - the packages `root_packages` names; a
    third party's distribution name is not its import name. Empty where every
    root imports what its process installs.
    """
    return sorted(
        (module, package)
        for module in the_roots_in(graph)
        for package in _the_packages_imported_by(module, graph)
        if package in workspace and package not in _installed_by_the_process_of(module, installs)
    )


def the_extras_passed_where_roots_share(
    graph: ImportGraph,
    installs: Mapping[str, set[str]],
    workspace: Collection[str]
) -> list[tuple[str, str, str]]:
    """Every workspace package a root's process runs through what roots share -
    `apps.adapters` or `apps.starting` - and does not install, as the root's module,
    the module there that imports the package, and the package.

    A module there has no extra to be held to, so each process that reaches it
    is: through as many of them as it takes, and through the `__init__` of every
    package they sit in, which importing one runs. Without this a root would pass
    here and fail in its own image, on an import its extra does not name. Only
    `workspace`'s packages, as for what a root imports itself. Empty where every
    process installs what it reaches there.
    """
    return sorted(
        (module, shared, package)
        for module in the_roots_in(graph)
        for shared in _what_importing_runs(module, graph, within=WHERE_ROOTS_SHARE)
        for package in _the_packages_imported_by(shared, graph)
        if package in workspace and package not in _installed_by_the_process_of(module, installs)
    )


def _the_packages_imported_by(module: str, graph: ImportGraph) -> set[str]:
    """The top-level package of everything `module` imports itself."""
    return {imported.partition(".")[0]
            for imported in graph.find_modules_directly_imported_by(module)}


def _installed_by_the_process_of(module: str, installs: Mapping[str, set[str]]) -> set[str]:
    """What the process a root's module is of installs, and the roots' own package
    alone for one that has no extra."""
    return installs.get(module.split(".")[1], {APPS})


def _what_importing_runs(module: str, graph: ImportGraph, *,
                         within: Collection[str]) -> set[str]:
    """Every module of the packages `within` that importing `module` runs, however
    many of them away, and each package one sits in, which runs before it. What is
    reached only through a module outside them is not followed."""
    ran: set[str] = set()
    waiting = [module]

    while waiting:
        for imported in graph.find_modules_directly_imported_by(waiting.pop()):
            parts = imported.split(".")
            ran_by_it = {".".join(parts[:depth]) for depth in range(1, len(parts) + 1)}
            new = {each for each in ran_by_it
                   if is_within(each, within)} - ran
            ran |= new
            waiting.extend(new)

    return ran


def every_root_imports_what_its_process_installs(graph: ImportGraph) -> None:
    """Refuses a root that imports a workspace package its extra does not name,
    over the graph of the whole workspace - its third parties are in it, and
    the rule reads only the workspace's packages."""
    reaching = the_processes_reaching_past_their_extra(
        graph, what_the_processes_install(), the_modules_the_contracts_see()
    )

    if reaching:
        declared_in = APPS_CONFIGURATION.relative_to(REPOSITORY).as_posix()

        print(
            "these roots import a workspace package their process does not install:\n"
            + "\n".join(
                f"  {module} -> {package}\n"
                f"      add {WORKSPACE_DISTRIBUTION}{package} to the "
                f"[{module.split('.')[1]}] extra in {declared_in}"
                for module, package in reaching
            ),
            file=sys.stderr
        )
        sys.exit(1)


def each_client_is_installed_with_its_adapter(graph: ImportGraph) -> None:
    """Refuses a vendor's client installed past its adapter: a process that runs an
    adapter and does not name its extra, a module of a port's package that imports
    another adapter's client, an extra naming what its package installs anyway or
    its adapter does not import, and a client among the package's own dependencies.
    And a package that holds an adapter and keeps no port, which none of those would
    see, and an allowance for one that nothing needs any more. All of them are said
    before any ends the run, since one client misplaced is often two of them."""
    with APPS_CONFIGURATION.open("rb") as configuration:
        installed = the_extras_each_process_installs(tomllib.load(configuration))

    ports = _the_port_packages()
    without = the_adapters_run_without_their_extra(graph, installed, ports)
    past = the_clients_imported_past_their_adapter(graph, ports)
    idle = what_an_extra_does_not_hold_back(graph, ports)
    with_the_port = the_clients_installed_with_the_port(graph, ports)

    sources = {module: path.read_text(encoding="utf-8")
               for module, path in the_shipped_modules().items()}
    portless = the_packages_holding_an_adapter_and_no_port(sources)
    portless_stale = the_stale_packages_without_a_port(sources)

    if without:
        print(
            "these processes run an adapter and do not install its client:\n"
            + "\n".join(f"  {root} -> {importer} -> {WORKSPACE_DISTRIBUTION}{extra}"
                        for root, importer, extra in without)
            + f"\nName the package with that extra in the process's own, in "
              f"{APPS_CONFIGURATION.relative_to(REPOSITORY).as_posix()}.",
            file=sys.stderr
        )

    if past:
        print(
            "these import a client that only another module's extra installs:\n"
            + "\n".join(f"  {module} -> {client}" for module, client in past)
            + "\nMove what needs the client into its adapter, or name it in the package's "
              "own dependencies if the port itself is written in it.",
            file=sys.stderr
        )

    if idle:
        print(
            "these extras name what their package installs without them, or what their "
            "adapter does not import:\n"
            + "\n".join(f"  {extra} -> {client}" for extra, client in idle)
            + "\nName it once: in the extra where the adapter alone imports it, in the "
              "package's dependencies where another module does.",
            file=sys.stderr
        )

    if with_the_port:
        print(
            "these packages install with their port what nothing their front door reaches "
            "imports:\n"
            + "\n".join(f"  {package} -> {client}" for package, client in with_the_port)
            + "\nMove it into the extra named for the adapter that imports it, or take it out "
              "where nothing does.",
            file=sys.stderr
        )

    if portless:
        print(
            "these packages hold an adapter, are not named for its vendor and keep no "
            f"module `{PORT}`:\n"
            + "\n".join(f"  {package}" for package in portless)
            + f"\nKeep the port the adapter answers in `<package>.{PORT}`, or say in "
              "`WITHOUT_A_PORT` in scripts/layering/lists.py what it answers instead.",
            file=sys.stderr
        )

    if portless_stale:
        print(
            "these packages may hold an adapter and no port, and need not:\n"
            + "\n".join(f"  {package}" for package in portless_stale)
            + "\nTake them out of `WITHOUT_A_PORT` in scripts/layering/lists.py.",
            file=sys.stderr
        )

    if any((without, past, idle, with_the_port, portless, portless_stale)):
        sys.exit(1)


def _the_port_packages() -> dict[str, dict[str, Any]]:
    """The `pyproject.toml` of each package that keeps a port, by package."""
    return {
        port.partition(".")[0]: tomllib.loads(
            (MODULES / port.partition(".")[0] / "pyproject.toml").read_text(encoding="utf-8")
        )
        for port in the_shipped_modules() if port.count(".") == 1 and port.endswith(f".{PORT}")
    }


def what_the_processes_install() -> dict[str, set[str]]:
    """What each process installs, as the roots' `pyproject.toml` declares it."""
    with APPS_CONFIGURATION.open("rb") as configuration:
        return what_each_process_installs(tomllib.load(configuration))
