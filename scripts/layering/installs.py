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
from scripts.layering.importing import what_importing_runs
from scripts.layering.lists import (
    IMPORTED_AS,
    IMPORTED_WHEN_CALLED,
    SPOKEN_ONLY_BY_ITS_ADAPTER,
    THE_DOORS,
    WITHOUT_A_PORT,
)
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
        process: _the_extras_of_packages_in([*base, *requirements])
        for process, requirements in project.get("optional-dependencies", {}).items()
    }


def _the_extras_of_packages_in(requirements: Iterable[str]) -> set[tuple[str, str]]:
    """The extras of workspace packages these requirements name, each as the
    package and the extra."""
    return {(package, extra)
            for requirement in requirements
            for package in the_workspace_packages_named_by([requirement])
            for extra in _the_extras_named_by(requirement)}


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
        for importer in {module, *what_importing_runs(module, graph, within=WHERE_ROOTS_SHARE)}
        for imported in graph.find_modules_directly_imported_by(importer)
        for package in [imported.partition(".")[0]]
        for extra in [_the_extra_of(imported, declared.get(package, set()))]
        if extra is not None and (package, extra) not in installed.get(module.split(".")[1], set())
    })


def what_a_process_installs_and_does_not_run(
    graph: ImportGraph,
    configuration: Mapping[str, Any],
    packages: Mapping[str, Mapping[str, Any]],
    when_called: Collection[tuple[str, str]] = frozenset(IMPORTED_WHEN_CALLED)
) -> list[tuple[str, str]]:
    """Every workspace package, and every extra of one, that a process's own extra
    names and its root does not import, itself or through what roots share, as the
    process and what it names.

    Read from the roots' `pyproject.toml`, as `configuration`, and each library's, as
    `packages`. Such a requirement puts in the process's image what nothing there
    runs: the pages' PDF writer in the webhooks'. An extra holding what `when_called`
    lets a module of its package import is not one, since no import says who calls it.
    Empty where every process installs only what it runs.
    """
    declared = {package: _what_each_extra_installs(each) for package, each in packages.items()}
    idle = set()

    # The base dependencies are not asked: those are every process's.
    named = configuration.get("project", {}).get("optional-dependencies", {})

    for process, requirements in named.items():
        root = f"{APPS}.{process}"
        imported = {
            each
            for module in the_roots_in(graph) if module == root or module.startswith(f"{root}.")
            for importer in {module, *what_importing_runs(module, graph,
                                                          within=WHERE_ROOTS_SHARE)}
            for each in graph.find_modules_directly_imported_by(importer)
        }
        run = {(package, _the_extra_of(each, declared.get(package, {})))
               for each in imported for package in [each.partition(".")[0]]}
        idle |= {(process, package)
                 for package in the_workspace_packages_named_by(requirements)
                 if package not in {name for name, _ in run}}
        idle |= {(process, f"{package}[{extra}]")
                 for package, extra in _the_extras_of_packages_in(requirements)
                 if (package, extra) not in run
                 and not any(module.partition(".")[0] == package
                             and client in declared.get(package, {}).get(extra, set())
                             for module, client in when_called)}

    return sorted(idle)


def the_clients_imported_past_their_adapter(
    graph: ImportGraph,
    ports: Mapping[str, Mapping[str, Any]],
    when_called: Collection[tuple[str, str]] = frozenset(IMPORTED_WHEN_CALLED)
) -> list[tuple[str, str]]:
    """Every module of a port's package that imports what an extra installs and
    is not that extra's adapter, as the module and what it imports.

    What the package's own dependencies install too is not one: it is there for
    whoever imports it, and `what_an_extra_does_not_hold_back` says it is named
    twice. Nor is a module `when_called` allows, with the client it allows it. Empty
    where each client is its adapter's alone.
    """
    past = set()

    for package, configuration in ports.items():
        extras = _what_each_extra_installs(configuration)
        held_back = set().union(*extras.values()) - _what_the_base_installs(configuration)

        for module in _the_modules_of_the_package(package, graph):
            its_own = extras.get(_the_extra_of(module, extras) or "", set())
            past |= {(module, client)
                     for client in (_the_packages_imported_by(module, graph) & held_back) - its_own}

    return sorted(past - set(when_called))


def the_stale_imports_when_called(
    graph: ImportGraph,
    packages: Mapping[str, Mapping[str, Any]],
    when_called: Collection[tuple[str, str]] = frozenset(IMPORTED_WHEN_CALLED)
) -> list[tuple[str, str]]:
    """Every module allowed to import what an extra of its package is for, a client
    or a module of the extra's own, that imports it no more, or that no extra keeps
    from it."""
    return sorted(set(when_called)
                  - set(the_clients_imported_past_their_adapter(graph, packages, ()))
                  - set(the_extras_loaded_by_their_own_package(graph, packages, ())))


def what_an_extra_does_not_hold_back(
    graph: ImportGraph,
    ports: Mapping[str, Mapping[str, Any]],
    when_called: Collection[tuple[str, str]] = frozenset(IMPORTED_WHEN_CALLED)
) -> list[tuple[str, str]]:
    """Everything a port's package names in an adapter's extra to no purpose, as
    the extra and what it names: what the package's own dependencies install
    already, and what the adapter does not import. A package named again for an extra
    of its own is not installed already: `argus-x` brings nothing of `argus-x[y]`.

    The second is also how a distribution imported under a name that is neither its
    own nor `IMPORTED_AS`'s is said, since no rule here could follow it: it is
    reported, never passed. What `when_called` lets another module of the package
    import is not one: that module is who the extra is for.
    """
    idle = set()

    for package, configuration in ports.items():
        base = _what_the_base_installs(configuration)
        extras = _what_each_extra_installs(configuration)
        with_more = _what_each_extra_names_with_one_of_its_own(configuration)

        for extra, clients in extras.items():
            imported = {name for module in _the_modules_of_the_package(package, graph)
                        if _the_extra_of(module, extras) == extra
                        for name in _the_packages_imported_by(module, graph)}
            idle |= {(f"{package}[{extra}]", client)
                     for client in clients - {allowed for module, allowed in when_called
                                              if module.partition(".")[0] == package}
                     if (client in base and client not in with_more[extra])
                     or client not in imported}

    return sorted(idle)


def the_clients_installed_with_the_port(
    graph: ImportGraph,
    ports: Mapping[str, Mapping[str, Any]],
    doors: Collection[str] = frozenset(THE_DOORS)
) -> list[tuple[str, str]]:
    """Each of a port's package's own dependencies, the kernel aside, that nothing its
    front door reaches inside the package imports, nor one of its other `doors`, as
    the package and what it is imported as. A door that is an adapter is not asked:
    what it alone wants is what its extra is for.

    Only an adapter could want it, and whoever installs the port alone would
    install it: a client nobody put in an extra, which no rule over the extras can
    see. A package of the workspace's is one as much as a vendor's is, since it
    installs what it is written in - `http_applying` brings an HTTP client. A
    distribution imported under a name that is neither its own nor `IMPORTED_AS`'s is
    reported too, never passed. Empty where each is what the port is written in.
    """
    # The kernel is left out by name: every package has it, whether its port says a
    # type of it or its adapter alone does, and what it may install is held by a rule
    # of its own.
    return sorted(
        (package, client)
        for package, configuration in ports.items()
        for fronts in [{package} | _the_doors_of_no_adapter(package, configuration, graph, doors)]
        for reached in [fronts.union(*(what_importing_runs(front, graph, within={package})
                                       for front in fronts))]
        for client in _what_the_base_installs(configuration) - {KERNEL}
        if not any(client in _the_packages_imported_by(module, graph) for module in reached)
    )


def _the_doors_of_no_adapter(package: str,
                             configuration: Mapping[str, Any],
                             graph: ImportGraph,
                             doors: Collection[str]) -> set[str]:
    """The modules of a package that others may name by path and that whoever installs
    it alone may import: no vendor's adapter, and in no extra."""
    extras = _what_each_extra_installs(configuration)

    return {door for door in doors
            if door.partition(".")[0] == package and door in graph.modules
            and not whose_adapter(door) and _the_extra_of(door, extras) is None}


def the_extras_reached_without_being_named(
    graph: ImportGraph,
    packages: Mapping[str, Mapping[str, Any]]
) -> list[tuple[str, str]]:
    """Every module of a library that imports what another package's extra is for
    where its own package does not name that extra, as the module and
    `package[extra]`.

    `packages` is each library's `pyproject.toml`. A module in an extra of its own
    package's may be brought the other by that extra too. What the roots import is
    `the_adapters_run_without_their_extra`'s to say, and a root sees nothing of an
    extra reached through a library. Empty where every library names what it reaches.
    """
    declared = {package: set(_what_each_extra_installs(configuration))
                for package, configuration in packages.items()}
    reached = set()

    for package, configuration in packages.items():
        project = configuration.get("project", {})
        base = _the_extras_of_packages_in(project.get("dependencies", []))
        with_each_extra = {
            _as_a_module(extra): _the_extras_of_packages_in(requirements)
            for extra, requirements in project.get("optional-dependencies", {}).items()
        }

        for module in _the_modules_of_the_package(package, graph):
            named = base | with_each_extra.get(_the_extra_of(module, with_each_extra) or "", set())

            for imported in graph.find_modules_directly_imported_by(module):
                whose = imported.partition(".")[0]
                extra = _the_extra_of(imported, declared.get(whose, set()))

                if whose != package and extra is not None and (whose, extra) not in named:
                    reached.add((module, f"{whose}[{extra}]"))

    return sorted(reached)


def the_extras_loaded_by_their_own_package(
    graph: ImportGraph,
    packages: Mapping[str, Mapping[str, Any]],
    when_called: Collection[tuple[str, str]] = frozenset(IMPORTED_WHEN_CALLED)
) -> list[tuple[str, str]]:
    """Every module that imports a module of its own package's extra and is not in
    that extra, as the two modules - but for one `when_called` allows.

    A front that did it would load the extra's code into whoever imports the
    package, and fail where the extra is not installed. Empty where each extra is
    reached by naming it.
    """
    return sorted(
        (module, imported)
        for package, configuration in packages.items()
        for extras in [_what_each_extra_installs(configuration)]
        for module in _the_modules_of_the_package(package, graph)
        for imported in graph.find_modules_directly_imported_by(module)
        if imported.partition(".")[0] == package
        and _the_extra_of(imported, extras) not in (None, _the_extra_of(module, extras))
        and (module, imported) not in when_called
    )


def the_stale_import_names(
    packages: Mapping[str, Mapping[str, Any]],
    imported_as: Collection[str] = frozenset(IMPORTED_AS)
) -> list[str]:
    """Every distribution listed with the name it is imported under that none of
    `packages` depends on, itself or by an extra."""
    named = {
        the_distribution_named_by(requirement)
        for configuration in packages.values()
        for project in [configuration.get("project", {})]
        for requirements in [project.get("dependencies", []),
                             *project.get("optional-dependencies", {}).values()]
        for requirement in requirements
    }

    return sorted(set(imported_as) - named)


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


def _what_each_extra_names_with_one_of_its_own(
    configuration: Mapping[str, Any]
) -> dict[str, set[str]]:
    """What each extra a package declares names together with an extra of the named
    one's own - `argus-x[y]` - by extra, as it is imported."""
    declared = configuration.get("project", {}).get("optional-dependencies", {})

    return {_as_a_module(extra): _the_names_imported_from(
                requirement for requirement in requirements if _the_extras_named_by(requirement))
            for extra, requirements in declared.items()}


def _what_the_base_installs(configuration: Mapping[str, Any]) -> set[str]:
    """What a package's own dependencies name, as it is imported."""
    return _the_names_imported_from(configuration.get("project", {}).get("dependencies", []))


def _the_names_imported_from(requirements: Iterable[str]) -> set[str]:
    """What each requirement is imported as, taken to be its distribution's own
    name unless `IMPORTED_AS` lists another."""
    return {
        IMPORTED_AS.get(distribution,
                        _as_a_module(distribution.removeprefix(WORKSPACE_DISTRIBUTION)))
        for distribution in map(the_distribution_named_by, requirements)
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
        for shared in what_importing_runs(module, graph, within=WHERE_ROOTS_SHARE)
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

    misplaced = _the_clients_misplaced(without, past, idle, with_the_port)

    for each in misplaced:
        print(each, file=sys.stderr)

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

    if any((misplaced, portless, portless_stale)):
        sys.exit(1)


def every_extra_is_named_by_who_reaches_it(graph: ImportGraph) -> None:
    """Says what `each_client_is_installed_with_its_adapter` refuses of the packages
    that keep a port, of every other package that declares an extra: `postgres`'s
    migrations, the postmortem's PDF. And, of every library, one that reaches
    another package's extra and does not name it, and a module outside an extra of
    its own package's that loads it. And of every process, what it installs and does
    not run. Says and does not refuse: a rule fails the build only once CI has shown
    it green."""
    with APPS_CONFIGURATION.open("rb") as configuration:
        processes = tomllib.load(configuration)

    installed = the_extras_each_process_installs(processes)
    libraries = _the_libraries()
    ports = _the_port_packages()
    extended = {package: configuration for package, configuration in libraries.items()
                if package not in ports and _what_each_extra_installs(configuration)}

    said = _the_clients_misplaced(
        the_adapters_run_without_their_extra(graph, installed, extended),
        the_clients_imported_past_their_adapter(graph, extended),
        what_an_extra_does_not_hold_back(graph, extended),
        the_clients_installed_with_the_port(graph, extended)
    )

    if not_run := what_a_process_installs_and_does_not_run(graph, processes, libraries):
        said.append(
            "these processes install what their root does not import:\n"
            + "\n".join(f"  {process} -> {WORKSPACE_DISTRIBUTION}{named}"
                        for process, named in not_run)
            + f"\nTake it out of the process's extra in "
              f"{APPS_CONFIGURATION.relative_to(REPOSITORY).as_posix()}: a package that needs "
              "it names it itself."
        )

    if unnamed := the_extras_reached_without_being_named(graph, libraries):
        said.append(
            "these import what another package's extra is for, and their package does not "
            "name it:\n"
            + "\n".join(f"  {module} -> {WORKSPACE_DISTRIBUTION}{extra}"
                        for module, extra in unnamed)
            + "\nName the package with that extra in the `dependencies` of the module's own."
        )

    if loaded := the_extras_loaded_by_their_own_package(graph, libraries):
        said.append(
            "these load a module that is an extra of their own package's:\n"
            + "\n".join(f"  {module} -> {imported}" for module, imported in loaded)
            + "\nWhoever wants the extra names its module: take the import out, or move what "
              "needs it into the extra."
        )

    if stale := the_stale_imports_when_called(graph, libraries):
        said.append(
            "these may import what an extra installs, and need not:\n"
            + "\n".join(f"  {module} -> {client}" for module, client in stale)
            + "\nTake them out of `IMPORTED_WHEN_CALLED` in scripts/layering/lists.py."
        )

    if stale_names := the_stale_import_names(libraries):
        said.append(
            "these are listed with the name they are imported under, and no package "
            "depends on them:\n"
            + "\n".join(f"  {distribution}" for distribution in stale_names)
            + "\nTake them out of `IMPORTED_AS` in scripts/layering/lists.py."
        )

    if said:
        print("REPORTED, NOT REFUSED - " + "\n".join(said))
    else:
        print("Every extra is named by whoever reaches it, and loaded by nobody else, and no "
              "process installs what it does not run.")


def _the_clients_misplaced(without: list[tuple[str, str, str]],
                           past: list[tuple[str, str]],
                           idle: list[tuple[str, str]],
                           with_the_port: list[tuple[str, str]]) -> list[str]:
    """What the four rules over a package's extras found, each that found anything
    as the text that says what and how it is put right."""
    said = []

    if without:
        said.append(
            "these processes run an adapter and do not install its client:\n"
            + "\n".join(f"  {root} -> {importer} -> {WORKSPACE_DISTRIBUTION}{extra}"
                        for root, importer, extra in without)
            + f"\nName the package with that extra in the process's own, in "
              f"{APPS_CONFIGURATION.relative_to(REPOSITORY).as_posix()}."
        )

    if past:
        said.append(
            "these import a client that only another module's extra installs:\n"
            + "\n".join(f"  {module} -> {client}" for module, client in past)
            + "\nMove what needs the client into its adapter, or name it in the package's "
              "own dependencies if the port itself is written in it."
        )

    if idle:
        said.append(
            "these extras name what their package installs without them, or what their "
            "adapter does not import:\n"
            + "\n".join(f"  {extra} -> {client}" for extra, client in idle)
            + "\nName it once: in the extra where the adapter alone imports it, in the "
              "package's dependencies where another module does."
        )

    if with_the_port:
        said.append(
            "these packages install with their port what nothing their front door reaches "
            "imports:\n"
            + "\n".join(f"  {package} -> {client}" for package, client in with_the_port)
            + "\nMove it into the extra named for the adapter that imports it, or take it out "
              "where nothing does."
        )

    return said


def _the_libraries() -> dict[str, dict[str, Any]]:
    """The `pyproject.toml` of each package under `modules/`, by package, the roots'
    left out."""
    # `apps` is left out by name: its extras are the processes, each named for a root
    # and installing all that root runs, and no client is held back by one. What a
    # root installs is `every_root_imports_what_its_process_installs`'s to hold.
    return {
        configuration.parent.name: tomllib.loads(configuration.read_text(encoding="utf-8"))
        for configuration in sorted(MODULES.glob("*/pyproject.toml"))
        if configuration.parent.name != APPS
    }


def _the_port_packages() -> dict[str, dict[str, Any]]:
    """The `pyproject.toml` of each package that keeps a port, by package."""
    shipped = the_shipped_modules()

    return {package: configuration for package, configuration in _the_libraries().items()
            if f"{package}.{PORT}" in shipped}


def what_the_processes_install() -> dict[str, set[str]]:
    """What each process installs, as the roots' `pyproject.toml` declares it."""
    with APPS_CONFIGURATION.open("rb") as configuration:
        return what_each_process_installs(tomllib.load(configuration))
