"""Who may admit an action, and who may name an adapter's write side."""
import ast
import sys
from collections.abc import Collection, Mapping

from scripts.layering.lists import (
    ADMIT,
    AUTONOMY,
    THE_WRITE_SIDES,
    WHO_MAY_ADMIT,
    WHO_MAY_WRITE,
    WRITTEN_BY_NO_TIER,
)
from scripts.layering.reading import (
    the_dotted_name_of,
    the_module_imported_by,
    the_name_referred_to,
)
from scripts.layering.workspace import REPOSITORY, is_within, the_shipped_modules

# Where a package writes its port down, and how a port's write side is named.
_A_PORT_S_MODULE = ".port"
_A_WRITE_PORT = "Writes"
_A_PORT_S_BASE = "Protocol"


def the_admissions_made_outside_the_walk(sources: Mapping[str, str]) -> list[tuple[str, int]]:
    """Every place a module outside the walk, the worker's root and the policy
    reaches `admit`, as the module and the line.

    `sources` is each module's source, keyed by its dotted name - which is what
    says whose it is. Reaching is any spelling that gets `admit` called: importing
    it from the policy under any name, importing everything from it, or naming it
    as an attribute of the policy however the policy was bound - `import
    mitigation.autonomy`, `import mitigation.autonomy as x`, `from mitigation
    import autonomy`. A
    private name of the policy counts too, since the key is how an admission is
    built without `admit`. Every import is walked, deferred ones included, as
    the rule of the packages' doors walks them.

    Empty where only the walk admits, which is the whole of what passing means.
    """
    return sorted(
        (module, lineno)
        for module, source in sources.items()
        if not is_within(module, WHO_MAY_ADMIT)
        for lineno in _the_admissions_in(source, module)
    )


def _makes_an_admission(name: str) -> bool:
    """Whether naming `name` of the policy reaches what makes an admission."""
    return name in (ADMIT, "*") or name.startswith("_")


def _the_admissions_in(source: str, importer: str) -> list[int]:
    """The line of every place this source reaches `admit`.

    `importer` is the source's dotted name, against which a relative import is
    resolved: the policy lives inside the one package this rule exists to stop,
    so `from .autonomy import admit` reaches it as surely as the absolute
    spelling does."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []  # not this guard's complaint; ruff and mypy both say so first

    package, _, policy = AUTONOMY.rpartition(".")
    # The names the policy module itself is bound to here.
    bound: set[str] = set()
    lines: list[int] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported = the_module_imported_by(node, importer)

            if imported == AUTONOMY:
                lines.extend(node.lineno for alias in node.names
                             if _makes_an_admission(alias.name))
            elif imported == package:
                bound.update(alias.asname or alias.name for alias in node.names
                             if alias.name == policy)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname is not None:
                    # `import mitigation.autonomy as x` binds the policy to
                    # `x`, and `import mitigation as x` its package; `import
                    # mitigation.kinds as x` binds neither.
                    if alias.name == AUTONOMY:
                        bound.add(alias.asname)
                    elif alias.name == package:
                        bound.add(f"{alias.asname}.{policy}")
                elif alias.name == package or alias.name.startswith(f"{package}."):
                    # Any `import mitigation...` without `as` binds `mitigation`
                    # itself, so the policy is reachable through it - `import
                    # mitigation.kinds` included, once anything has loaded it.
                    bound.add(AUTONOMY)

    lines.extend(
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and _makes_an_admission(node.attr)
        and the_dotted_name_of(node.value) in bound
    )

    return sorted(lines)


def the_write_sides_named_outside_the_write_tier(
    sources: Mapping[str, str]
) -> list[tuple[str, int]]:
    """Every place a module other than an adapter and the write tier's root
    reaches that adapter's write side, as the module and the line.

    `sources` is each module's source, keyed by its dotted name. Reaching is any
    spelling that gets the name used: importing it from the adapter or a module
    of it, under any name; importing everything from one; or naming it as an
    attribute of the adapter's module however that was bound. Every import is
    walked, deferred ones included, as `admit`'s rule walks them.

    Empty where only the write tier names a write side.
    """
    return sorted(
        (module, lineno)
        for module, source in sources.items()
        for home, write_side in THE_WRITE_SIDES.items()
        if not is_within(module, WHO_MAY_WRITE | {home})
        for lineno in _the_names_reached_in(source, module, home, write_side)
    )


def the_write_sides_on_no_list(
    sources: Mapping[str, str],
    listed: Mapping[str, frozenset[str]] = THE_WRITE_SIDES,
    held_by_no_tier: Collection[str] = frozenset(WRITTEN_BY_NO_TIER)
) -> list[tuple[str, str, str]]:
    """Every class that answers a write port and is not on the list the rule above
    refuses names by, as its module, its name and the port.

    A write port is a protocol named `...Writes` in a package's `port` module, and a
    class answers one that has every method the port and what it is built on ask for -
    told by its methods because nothing else tells it: an adapter names no port, and
    one that answers a read side as well passes the types wherever only that is
    asked. The ports of `held_by_no_tier` are left out.

    The settings holding the credential cannot be told so, and are the list's alone.
    Empty where every write side is on it.
    """
    return sorted(
        (module, name, port)
        for port, answering in _the_answers_to_each_write_port(sources).items()
        if port not in held_by_no_tier
        for module, name in answering
        if not any(is_within(module, {home}) and name in names
                   for home, names in listed.items())
    )


def the_stale_write_sides(
    sources: Mapping[str, str],
    listed: Mapping[str, frozenset[str]] = THE_WRITE_SIDES,
    held_by_no_tier: Collection[str] = frozenset(WRITTEN_BY_NO_TIER)
) -> list[str]:
    """Every name on the list that its adapter no longer declares, by adapter and
    name, and every port held by no tier that no adapter answers: renamed or gone,
    with an entry left that refuses nothing, or allows whatever takes its name next."""
    declared = {(module, name) for module, classes in _the_classes_in(sources).items()
                for name in classes}
    answered = {port for port, answering in _the_answers_to_each_write_port(sources).items()
                if answering}

    return sorted(
        [f"{home}.{name}" for home, names in listed.items() for name in names
         if not any(name == each and is_within(module, {home}) for module, each in declared)]
        + [port for port in held_by_no_tier if port not in answered]
    )


def _the_answers_to_each_write_port(
    sources: Mapping[str, str]
) -> dict[str, list[tuple[str, str]]]:
    """Every write port, by its package and name, and the classes that have every
    method it asks for, by module and name."""
    classes = _the_classes_in(sources)
    named: dict[str, list[ast.ClassDef]] = {}

    for declared in classes.values():
        for name, node in declared.items():
            named.setdefault(name, []).append(node)

    asked_for = {
        f"{module.removesuffix(_A_PORT_S_MODULE)}.{name}": _the_methods_of(node, named)
        for module, declared in classes.items() if module.endswith(_A_PORT_S_MODULE)
        for name, node in declared.items()
        if name.endswith(_A_WRITE_PORT) and _is_a_port(node)
    }

    return {
        port: [(module, name) for module, declared in classes.items()
               for name, node in declared.items()
               if not _is_a_port(node) and methods <= _the_methods_of(node, named)]
        for port, methods in asked_for.items()
    }


def _the_classes_in(sources: Mapping[str, str]) -> dict[str, dict[str, ast.ClassDef]]:
    """The classes each module declares, by name. A module that does not parse is
    left to ruff and mypy, which both say so first."""
    found: dict[str, dict[str, ast.ClassDef]] = {}

    for module, source in sources.items():
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue

        found[module] = {node.name: node for node in tree.body
                         if isinstance(node, ast.ClassDef)}

    return found


def _is_a_port(node: ast.ClassDef) -> bool:
    return any(the_name_referred_to(base) == _A_PORT_S_BASE for base in node.bases)


def _the_methods_of(node: ast.ClassDef,
                    named: Mapping[str, list[ast.ClassDef]],
                    seen: frozenset[str] = frozenset()) -> set[str]:
    """What a class can be asked: its own methods, and those of every class of the
    workspace it is built on, found by name."""
    methods = {each.name for each in node.body
               if isinstance(each, ast.FunctionDef | ast.AsyncFunctionDef)}

    for base in node.bases:
        name = the_name_referred_to(base)

        if name is not None and name not in seen:
            for built_on in named.get(name, []):
                methods |= _the_methods_of(built_on, named, seen | {node.name, name})

    return methods


def _the_names_reached_in(source: str, importer: str, home: str,
                          names: frozenset[str]) -> list[int]:
    """The line of every place this source reaches one of `names` of `home`,
    or of a module beneath it.

    `importer` is the source's dotted name, against which a relative import is
    resolved: a sibling of the adapter in its own package reaches the write side
    with `from .github import GitHub` as surely as with the absolute spelling."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []  # not this guard's complaint; ruff and mypy both say so first

    # The names `home`, or a module beneath it, is bound to here - and its
    # package, which an `import` of any of the package's modules binds by name.
    bound: set[str] = set()
    package = home.split(".")[0]
    lines: list[int] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported = the_module_imported_by(node, importer)

            if is_within(imported, [home]):
                for alias in node.names:
                    if alias.name in names or alias.name == "*":
                        lines.append(node.lineno)
                    else:
                        # `from code_host.github import hosting`: a module of
                        # the adapter, or a name no write side is reached through.
                        bound.add(alias.asname or alias.name)
            else:
                bound.update(alias.asname or alias.name for alias in node.names
                             if is_within(f"{imported}.{alias.name}", [home]))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname is not None:
                    if is_within(alias.name, [home]):
                        bound.add(alias.asname)
                    elif is_within(home, [alias.name]):
                        # `import deployment_platform as x` binds the package:
                        # the adapter is `x.argocd`.
                        bound.add(alias.asname + home[len(alias.name):])
                elif alias.name.split(".")[0] == package:
                    # Any `import deployment_platform...` without `as` binds the
                    # package itself, and the adapter is reachable through it.
                    bound.add(home)

    lines.extend(
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr in names
        and (within := the_dotted_name_of(node.value)) is not None
        and is_within(within, bound)
    )

    return sorted(lines)


def only_the_walk_admits() -> None:
    """Refuses a module outside the walk, the worker's root and the policy that
    can make an admission."""
    modules = the_shipped_modules()
    reached = the_admissions_made_outside_the_walk(
        {module: path.read_text(encoding="utf-8") for module, path in modules.items()}
    )

    if reached:
        print(
            "these make an admission outside the walk:\n"
            + "\n".join(
                f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{lineno}"
                for module, lineno in reached
            )
            + f"\nOnly {', '.join(sorted(WHO_MAY_ADMIT))} name `{AUTONOMY}.{ADMIT}`; "
              f"everybody else may name `Admitted` and nothing more of it.",
            file=sys.stderr
        )
        sys.exit(1)


def only_the_write_tier_writes() -> None:
    """Refuses a module other than an adapter and the write tier's root that
    names the adapter's write side, a write side the list of them leaves out, and a
    name left on it by one that is gone."""
    modules = the_shipped_modules()
    sources = {module: path.read_text(encoding="utf-8") for module, path in modules.items()}
    unlisted = the_write_sides_on_no_list(sources)
    stale = the_stale_write_sides(sources)

    if unlisted or stale:
        print(
            "\n".join([
                *(f"{module}.{name} answers {port} and is not in THE_WRITE_SIDES: add it "
                  f"with the settings that hold its credential"
                  for module, name, port in unlisted),
                *(f"{name} is listed and is no longer there: take it off THE_WRITE_SIDES "
                  f"or WRITTEN_BY_NO_TIER" for name in stale)
            ]),
            file=sys.stderr
        )
        sys.exit(1)

    reached = the_write_sides_named_outside_the_write_tier(sources)

    if reached:
        print(
            "these name a write side outside the write tier:\n"
            + "\n".join(
                f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{lineno}"
                for module, lineno in reached
            )
            + f"\nOnly each adapter and {', '.join(sorted(WHO_MAY_WRITE))} name "
              f"{', '.join(sorted(name for names in THE_WRITE_SIDES.values() for name in names))}; "
              f"the read tier builds each adapter's read side.",
            file=sys.stderr
        )
        sys.exit(1)
