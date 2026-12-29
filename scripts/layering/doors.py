"""That a package is reached through its doors, and has its entry in the map."""
import ast
import re
import sys
from collections.abc import Collection, Iterator, Mapping

from scripts.layering.lists import ANY_ONE, THE_DOORS
from scripts.layering.reading import INIT, the_module_imported_by, the_names_stored_in
from scripts.layering.workspace import (
    REPOSITORY,
    every_suite_file,
    the_module_named_by,
    the_module_tested_by,
    the_shipped_modules,
)

# Where each package's entry is, what holds the packages that have one, and an
# entry's start: a bullet naming the packages it is about by their directories,
# before the dash its text begins after.
THE_MAP = REPOSITORY / "docs" / "workspace-map.md"
THE_PACKAGES_HOMES = ("modules", "test_support")
A_MAP_ENTRY = re.compile(r"^\s*- (`(?:modules|test_support)/[a-z0-9_]+/`.*?) - ", re.MULTILINE)
A_MAP_ENTRY_S_PACKAGE = re.compile(r"`((?:modules|test_support)/[a-z0-9_]+)/`")


def the_modules_reached_past_their_doors(
    shipped: Mapping[str, str], suites: Mapping[str, str],
    doors: Collection[str] = frozenset(THE_DOORS)
) -> list[tuple[str, int, str]]:
    """Every place a file names a module of another package that is no door, as
    the file's dotted name, the line and the module.

    `shipped` is each module that ships and `suites` each file that does not -
    a suite, a double, a script - by its dotted name and source. The packages
    held are `shipped`'s; a package may name its own modules, and so may its own
    suite, `orchestrator_test` being `orchestrator`'s. A door is a module's
    dotted name, or a package's with `.*` for any one module directly under it.

    `from p import x` names `p`, unless `x` is a module of `p` that `p` does not
    itself bind to something: a package may offer a function by the name of the
    module that holds it. Deferred imports are read as any other.

    Empty where every package is reached through its `__init__` or a door.
    """
    return sorted({
        (importer, lineno, module)
        for importer, lineno, module in _the_modules_named_across(shipped, suites)
        if not any(_is_the_door(door, module) for door in doors)
    })


def the_doors_nobody_uses(
    shipped: Mapping[str, str], suites: Mapping[str, str],
    doors: Collection[str] = frozenset(THE_DOORS)
) -> list[str]:
    """Every door that no file outside its package names, given as
    `the_modules_reached_past_their_doors` is: a module its package could keep
    to itself, or one that is not there any more."""
    reached = {module for _, _, module in _the_modules_named_across(shipped, suites)}

    return sorted(door for door in doors
                  if not any(_is_the_door(door, module) for module in reached))


def _is_the_door(door: str, module: str) -> bool:
    """Whether `door` is the one `module` is reached by: its own name, or its
    package's with `.*`."""
    return module == door or f"{module.rpartition('.')[0]}{ANY_ONE}" == door


def _the_modules_named_across(
    shipped: Mapping[str, str], suites: Mapping[str, str]
) -> Iterator[tuple[str, int, str]]:
    """Every module beneath a shipped package that a file of another package
    names, as the file's dotted name, the line and the module."""
    modules = {module.removesuffix(f".{INIT}") for module in shipped}
    packages = {module.partition(".")[0] for module in modules}
    bound = {module.removesuffix(f".{INIT}"): _the_names_bound_in(source)
             for module, source in shipped.items() if module.endswith(f".{INIT}")}

    for importer, source in [*shipped.items(), *suites.items()]:
        whose = the_module_tested_by(importer).partition(".")[0]

        for lineno, module in _the_modules_imported_in(source, importer, modules, bound):
            package, dot, _ = module.partition(".")

            if dot and package in packages and package != whose:
                yield importer, lineno, module


def _the_modules_imported_in(
    source: str, importer: str, modules: Collection[str], bound: Mapping[str, set[str]]
) -> Iterator[tuple[int, str]]:
    """Each module this source imports, as the line and its dotted name, with
    `from p import x` read as `p.x` where that is one of `modules` and `x` is
    not among the names `bound` says `p` binds, and as `p` where it is not."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return  # not this guard's complaint; ruff and mypy both say so first

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            package = the_module_imported_by(node, importer)

            for alias in node.names:
                named = f"{package}.{alias.name}"
                is_a_module = named in modules and alias.name not in bound.get(package, set())
                yield node.lineno, named if is_a_module else package
        elif isinstance(node, ast.Import):
            yield from ((node.lineno, alias.name) for alias in node.names)


def _the_names_bound_in(source: str) -> set[str]:
    """Every name a module binds at its top: what it imports, defines and
    assigns."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()  # not this guard's complaint; ruff and mypy both say so first

    names: set[str] = set()

    for statement in tree.body:
        match statement:
            case ast.Import(names=aliases) | ast.ImportFrom(names=aliases):
                names.update(alias.asname or alias.name.partition(".")[0] for alias in aliases)
            case ast.FunctionDef(name=name) | ast.AsyncFunctionDef(name=name) | ast.ClassDef(
                    name=name):
                names.add(name)
            case ast.Assign(targets=targets):
                names.update(*(the_names_stored_in(target) for target in targets))
            case ast.AnnAssign(target=target):
                names.update(the_names_stored_in(target))
            case _:
                pass

    return names


def every_package_is_reached_through_its_doors() -> None:
    """Refuses a file that names another package's module by its path where that
    is no door, and a door nobody goes through."""
    paths = the_shipped_modules()
    suites = {the_module_named_by(path.relative_to(REPOSITORY)): path
              for path in every_suite_file()}
    shipped_sources = {module: path.read_text(encoding="utf-8") for module, path in paths.items()}
    suite_sources = {suite: path.read_text(encoding="utf-8") for suite, path in suites.items()}
    reached = the_modules_reached_past_their_doors(shipped_sources, suite_sources)
    unused = the_doors_nobody_uses(shipped_sources, suite_sources)
    paths.update(suites)

    if reached:
        print(
            "these name another package's module by its path, which is no door:\n"
            + "\n".join(
                f"  {paths[importer].relative_to(REPOSITORY).as_posix()}:{lineno} -> {module}"
                for importer, lineno, module in reached
            )
            + "\nTake the name from the package itself, which offers it in its `__init__`, or "
              "say why the module is a door in `THE_DOORS` in scripts/layering/lists.py.",
            file=sys.stderr
        )

    if unused:
        print(
            "nothing outside their package goes through these doors:\n"
            + "\n".join(f"  {door}" for door in unused)
            + "\nTake them out of `THE_DOORS` in scripts/layering/lists.py.",
            file=sys.stderr
        )

    if reached or unused:
        sys.exit(1)


def the_packages_without_an_entry(packages: Collection[str], the_map: str) -> list[str]:
    """Every one of `packages` - each by its directory, `modules/anomaly` - that
    `the_map` has no entry for. An entry is a bullet that begins with the
    directory, and one bullet may name several before the dash its text begins
    after; a package only spoken of in another's entry has none."""
    return sorted(set(packages) - _the_packages_entered_in(the_map))


def the_entries_without_a_package(packages: Collection[str], the_map: str) -> list[str]:
    """Every directory `the_map` has an entry for that is not one of `packages`."""
    return sorted(_the_packages_entered_in(the_map) - set(packages))


def _the_packages_entered_in(the_map: str) -> set[str]:
    """Every package's directory the map's entries are about."""
    return {package
            for about in A_MAP_ENTRY.findall(the_map)
            for package in A_MAP_ENTRY_S_PACKAGE.findall(about)}


def every_package_has_an_entry() -> None:
    """Refuses a package the workspace map has no entry for, and an entry whose
    package is gone."""
    packages = {
        f"{home}/{directory.name}"
        for home in THE_PACKAGES_HOMES
        for directory in (REPOSITORY / home).iterdir()
        if (directory / "pyproject.toml").exists()
    }
    the_map = THE_MAP.read_text(encoding="utf-8")
    named = THE_MAP.relative_to(REPOSITORY).as_posix()
    without_an_entry = the_packages_without_an_entry(packages, the_map)
    without_a_package = the_entries_without_a_package(packages, the_map)

    if without_an_entry:
        print(
            f"these packages have no entry in {named}:\n"
            + "\n".join(f"  {package}" for package in without_an_entry)
            + "\nSay what each is for, what it holds and what it depends on, in a bullet "
              "beginning with its directory.",
            file=sys.stderr
        )

    if without_a_package:
        print(
            f"{named} has an entry for these, and there is no such package:\n"
            + "\n".join(f"  {package}" for package in without_a_package),
            file=sys.stderr
        )

    if without_an_entry or without_a_package:
        sys.exit(1)
