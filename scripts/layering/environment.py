"""That only a process's root reads the environment."""
import ast
import sys
from collections.abc import Collection, Iterable, Mapping

from scripts.layering.lists import READ_WHERE_DEFINED
from scripts.layering.reading import (
    the_classes_built_on,
    the_name_referred_to,
    the_names_imported_as,
    the_names_in,
    the_trees_of,
    the_type_positions_in,
)
from scripts.layering.workspace import (
    APPS,
    REPOSITORY,
    WHERE_ROOTS_SHARE,
    is_within,
    the_shipped_modules,
)

# What reads the environment by name: a connection to the database the
# environment names, and the environment itself. A process's root reads them,
# once, and hands each library the part it reads; anywhere else one is a service
# locator, reached through a default argument as often as through a call. A
# settings class reads it too, and is found by its bases (below).
READS_THE_ENVIRONMENT = frozenset({"connect_from_env",
                                   "environ", "environb", "getenv", "getenvb"})

# What every class that reads its fields from the environment is built on,
# directly or through another such class - the base every module declares its
# settings on (`core.DeclaredSettings`), the base for an adapter's
# (`core.AdapterSettings`), the kernel's own (`core.TelemetrySettings`) and
# every module's and adapter's own. Using one is reading the environment
# whatever it is handed: each field it is not handed comes from there.
READS_ITS_FIELDS_FROM_THE_ENVIRONMENT = "BaseSettings"


def the_settings_classes_in(trees: Iterable[ast.AST]) -> set[str]:
    """Every class these modules declare on `BaseSettings`, by name - directly,
    or on another such class, however many classes down, whether the base is
    named bare, through its module or under another name it was imported as."""
    return the_classes_built_on(trees, READS_ITS_FIELDS_FROM_THE_ENVIRONMENT)


def the_environment_read_outside_a_root(
    sources: Mapping[str, str],
    allowed: Collection[str] = frozenset(READ_WHERE_DEFINED)
) -> list[tuple[str, int, str]]:
    """Every place a shipped module outside a process's root reads the
    environment, as the module, the line and what read it.

    Read means one of `READS_THE_ENVIRONMENT` named - called, passed as a
    default, imported, an attribute of `os` - or a settings class used at all:
    called with or without arguments, or passed on to be called, as a
    `default_factory` or FastAPI's `Depends` is - inside an annotation too.
    Only a type position says what something is and reads nothing: an
    annotation's types, a class's bases, an import. Which classes those are is
    read from `sources` themselves, so a class declared on another settings
    class is found however far down it sits, and under whatever name a module
    imported it as. `allowed` is where the readers are defined. What is under
    `apps` and no root, `the_environment_read_where_roots_share` holds.
    Empty where only roots read it.
    """
    trees = the_trees_of(sources)

    return _the_environment_read_in(
        {module: tree for module, tree in trees.items()
         if not is_within(module, {APPS}) and module not in allowed},
        the_settings_classes_in(trees.values())
    )


def the_environment_read_where_roots_share(
    sources: Mapping[str, str]
) -> list[tuple[str, int, str]]:
    """Every place a module roots share reads the environment, as
    `the_environment_read_outside_a_root` says it.

    What is there is handed its settings by the root that runs it, so that
    a process's variables are found by reading its root, and a suite may hand its
    own. An assignment is a use, so a settings class is given its port's name where
    it is imported - and is known by that name in every module there, so one that
    takes it from another is held as well. Empty where nothing there reads it.
    """
    trees = the_trees_of(sources)
    settings_classes = the_settings_classes_in(trees.values())
    shared = {module: tree for module, tree in trees.items()
              if is_within(module, WHERE_ROOTS_SHARE)}
    renamed = {asname
               for tree in shared.values()
               for asname, name in the_names_imported_as(tree).items()
               if name in settings_classes}

    return _the_environment_read_in(shared, settings_classes | renamed)


def _the_environment_read_in(trees: Mapping[str, ast.AST],
                             settings_classes: Collection[str]) -> list[tuple[str, int, str]]:
    """Every place these modules read the environment, by `READS_THE_ENVIRONMENT`
    or by one of `settings_classes`."""
    found: set[tuple[str, int, str]] = set()

    for module, tree in sorted(trees.items()):
        known_here = set(settings_classes) | {
            asname for asname, name in the_names_imported_as(tree).items()
            if name in settings_classes
        }
        saying_what_it_is = the_type_positions_in(tree)

        for node in ast.walk(tree):
            line = getattr(node, "lineno", 0)
            found.update((module, line, name) for name in the_names_in(node)
                         if name in READS_THE_ENVIRONMENT)

            if (isinstance(node, ast.Name | ast.Attribute)
                    and isinstance(node.ctx, ast.Load)
                    and id(node) not in saying_what_it_is
                    and (used := the_name_referred_to(node)) in known_here):
                found.add((module, line, used))

    return sorted(found)


def the_stale_readers(sources: Mapping[str, str],
                      allowed: Collection[str] = frozenset(READ_WHERE_DEFINED)) -> list[str]:
    """Every module allowed to read the environment that is not there, or that
    the rule, allowing nothing, finds reading nothing - an allowance covering a
    whole module outliving its reason, which would let a read back in there
    without anybody deciding it should."""
    reading = {module for module, _, _ in the_environment_read_outside_a_root(sources, ())}

    return sorted(module for module in allowed if module not in reading)


def only_a_root_reads_the_environment() -> None:
    """Refuses a shipped module outside `apps` that reads the environment, and an
    allowance to read the environment that nothing uses any more."""
    modules = the_shipped_modules()
    sources = {module: path.read_text(encoding="utf-8") for module, path in modules.items()}
    read = the_environment_read_outside_a_root(sources)
    stale = the_stale_readers(sources)

    if read:
        print(
            "these read the environment outside a process's root:\n"
            + "\n".join(
                f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{line} -> {said}"
                for module, line, said in read
            )
            + f"\nOnly a root, in `{APPS}`, reads the environment; take what it read as "
              "a parameter, and let the root hand it over.",
            file=sys.stderr
        )
        sys.exit(1)

    if stale:
        print(
            "these may read the environment and no longer do, or are not there:\n"
            + "\n".join(f"  {module}" for module in stale)
            + "\nTake them out of `READ_WHERE_DEFINED` in scripts/layering/lists.py.",
            file=sys.stderr
        )
        sys.exit(1)
