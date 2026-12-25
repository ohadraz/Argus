"""Who may admit an action, and who may name an adapter's write side."""
import ast
import sys
from collections.abc import Mapping

from scripts.layering.lists import ADMIT, AUTONOMY, THE_WRITE_SIDES, WHO_MAY_ADMIT, WHO_MAY_WRITE
from scripts.layering.reading import the_dotted_name_of, the_module_imported_by
from scripts.layering.workspace import REPOSITORY, is_within, the_shipped_modules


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
    names the adapter's write side."""
    modules = the_shipped_modules()
    reached = the_write_sides_named_outside_the_write_tier(
        {module: path.read_text(encoding="utf-8") for module, path in modules.items()}
    )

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
