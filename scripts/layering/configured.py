"""That every variable a deployment's configuration names is one a settings class
declares.
"""
import re
import sys
from collections.abc import Collection, Mapping

from scripts.layering.lists import NOT_CHECKED_IN, READ_BY_ANOTHER
from scripts.layering.settings import the_variables_declared
from scripts.layering.workspace import REPOSITORY, the_shipped_modules

# What a deployment's environment is written from, beside the code: the example
# every `.env` is copied from, and the compose files the stacks are stood up
# with - whose containers' `environment:` and each env file they load
# (`env_file:`) name variables too. Each by its path from the repository's root.
THE_EXAMPLE_ENVIRONMENT = ".env.example"
COMPOSE_FILES = ("docker-compose*.yml", "compose/*.yml")
ENVIRONMENT = "environment"
ENV_FILE = "env_file"
ENV_FILE_PATH = "path"
MERGE = "<<"
COMPOSE_SUFFIXES = (".yml", ".yaml")


def every_configured_variable_is_declared() -> None:
    """Says each variable the configuration a deployment is written from names
    and no settings class declares, unless `READ_BY_ANOTHER` says what reads it,
    each env file a compose file loads that is not in the checkout, unless
    `NOT_CHECKED_IN` says why, and each allowance nothing needs any more.
    Every one of them is said before the build fails.
    """
    sources = {module: path.read_text(encoding="utf-8")
               for module, path in the_shipped_modules().items()}
    configured, missing = _the_configuration()
    undeclared = the_variables_nothing_declares(sources, configured)
    stale = the_stale_configured_allowances(sources, configured)

    if undeclared:
        print(
            "the configuration names these variables, and no settings class "
            "declares them:\n"
            + "\n".join(f"  {path}:{line} -> {variable}" for path, line, variable in undeclared)
            + "\npydantic-settings ignores a variable nobody declares: correct the name, "
              "or say what reads it in `READ_BY_ANOTHER` in scripts/layering/lists.py.",
            file=sys.stderr
        )

    if missing:
        print(
            "compose files load these env files, which are not in the "
            "checkout:\n"
            + "\n".join(f"  {path}" for path in missing)
            + "\nSay why in `NOT_CHECKED_IN` in scripts/layering/lists.py.",
            file=sys.stderr
        )

    if stale:
        print(
            "these variables are named by no configuration any more, or "
            "are declared by a settings class:\n"
            + "\n".join(f"  {variable}" for variable in stale)
            + "\nTake them out of `READ_BY_ANOTHER` in scripts/layering/lists.py.",
            file=sys.stderr
        )

    if undeclared or missing or stale:
        sys.exit(1)


def the_variables_configured(configured: Mapping[str, str]) -> list[tuple[str, int, str]]:
    """Each variable these configuration files name, as the file's path, the line
    and the variable as written - a compose file, by its suffix, by what its
    containers' `environment:` sets, and any other as an env file, by each
    assignment in it, commented out or not: a line a deployment uncomments is
    one it configures."""
    return sorted(
        (path, line, variable)
        for path, text in configured.items()
        for line, variable in (_the_variables_composed(text)[0]
                               if path.endswith(COMPOSE_SUFFIXES)
                               else _the_variables_assigned(text))
    )


def the_env_files_loaded_by(compose: str) -> list[str]:
    """Each env file a compose file loads into a container (`env_file:`), as it
    is written there."""
    return _the_variables_composed(compose)[1]


def the_variables_nothing_declares(
    sources: Mapping[str, str], configured: Mapping[str, str],
    allowed: Collection[str] = frozenset(READ_BY_ANOTHER)
) -> list[tuple[str, int, str]]:
    """Each variable these configuration files name that no settings class in
    these modules declares, by the name pydantic-settings reads it under, and
    that is not `allowed` - as the file's path, the line and the variable."""
    declared, _ = the_variables_declared(sources)

    return [(path, line, variable)
            for path, line, variable in the_variables_configured(configured)
            if variable.upper() not in declared and variable.upper() not in allowed]


def the_stale_configured_allowances(
    sources: Mapping[str, str], configured: Mapping[str, str],
    allowed: Collection[str] = frozenset(READ_BY_ANOTHER)
) -> list[str]:
    """Each variable `allowed` that none of these configuration files names any
    more, or that a settings class in these modules now declares - an allowance
    outliving its reason, which would let a misspelling of it pass unsaid."""
    declared, _ = the_variables_declared(sources)
    named = {variable.upper() for _, _, variable in the_variables_configured(configured)}

    return sorted(variable for variable in allowed
                  if variable not in named or variable in declared)


def _the_configuration() -> tuple[dict[str, str], list[str]]:
    """Every configuration file of this checkout's, by its path from the root -
    the example environment, the compose files and each env file one of them
    loads - and each env file a compose file loads that is not in the checkout. One
    in `NOT_CHECKED_IN` is passed over whether or not it is there, so that this
    says the same in every checkout."""
    configured = {THE_EXAMPLE_ENVIRONMENT:
                  (REPOSITORY / THE_EXAMPLE_ENVIRONMENT).read_text(encoding="utf-8")}
    missing: set[str] = set()

    for compose in sorted({path for pattern in COMPOSE_FILES
                           for path in REPOSITORY.glob(pattern)}):
        text = compose.read_text(encoding="utf-8")
        configured[compose.relative_to(REPOSITORY).as_posix()] = text

        for loaded in the_env_files_loaded_by(text):
            if loaded in NOT_CHECKED_IN:
                continue

            # Compose reads a path from the directory the project was started
            # in, which is the root for every stack here, or else from the file's.
            found = next((candidate for candidate in (REPOSITORY / loaded, compose.parent / loaded)
                          if candidate.is_file()), None)

            if found is not None:
                configured[found.resolve().relative_to(REPOSITORY).as_posix()] = \
                    found.read_text(encoding="utf-8")
            else:
                missing.add(loaded)

    return configured, sorted(missing)


# An assignment in an env file - `NAME=value`, commented out with a `#` and at
# most one space, or not.
ASSIGNMENT = re.compile(r"^(?:#\s?)?(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=")

# A key of a YAML block mapping: one word, quoted or not, then a colon ending the
# line or followed by a space - so `NAME=http://somewhere` is no key.
YAML_KEY = re.compile(r"""^("[^"]*"|'[^']*'|[^\s"'#][^\s:]*):(?:\s+(.*))?$""")
YAML_ALIAS = re.compile(r"\*([^\s,\]]+)")
YAML_ANCHOR = re.compile(r"^&(\S+)$")


def _the_variables_assigned(text: str) -> list[tuple[int, str]]:
    """Each variable an env file assigns, as its line and name."""
    return [(number, match.group(1)) for number, line in enumerate(text.splitlines(), 1)
            if (match := ASSIGNMENT.match(line))]


def _the_variables_composed(text: str) -> tuple[list[tuple[int, str]], list[str]]:
    """Each variable a compose file sets in a container's environment, as its
    line and name, and each env file it loads, as written.

    Read as the block YAML compose files are written in, by indentation - no
    YAML library is a dependency of this workspace. A container's
    `environment:` is a mapping or a list of `NAME=value`, written out or
    merged in from an anchor (`environment: *addresses`, `<<: *addresses`); a
    variable an anchor holds is said on the anchor's line. `env_file:` is a
    path, a list of paths or a list of `path:` entries.
    """
    # Each open key, as its indentation, its name and the anchor it defines.
    open_keys: list[tuple[int, str, str | None]] = []
    variables: set[tuple[int, str]] = set()
    anchored: dict[str, list[tuple[int, str]]] = {}
    merged: list[str] = []
    loaded: list[str] = []

    for number, line in enumerate(text.splitlines(), 1):
        said = line.strip()

        if not said or said.startswith("#"):
            continue

        indent = len(line) - len(line.lstrip(" "))
        item = said == "-" or said.startswith("- ")

        while open_keys and (open_keys[-1][0] > indent
                             or (open_keys[-1][0] == indent and not item)):
            open_keys.pop()

        parent, anchor = (open_keys[-1][1], open_keys[-1][2]) if open_keys else ("", None)
        content = said[1:].strip() if item else said
        key = YAML_KEY.match(content)
        name = key.group(1).strip("'\"") if key else None
        value = (key.group(2) or "").strip() if key else content

        variable: str | None = None

        if item and key is None:
            variable = content.split("=", 1)[0].strip("'\" ")
        elif not item and name is not None and name != MERGE:
            variable = name

        if variable and parent == ENVIRONMENT:
            variables.add((number, variable))

        if variable and anchor is not None:
            anchored.setdefault(anchor, []).append((number, variable))

        if (parent == ENVIRONMENT and name == MERGE) or name == ENVIRONMENT:
            merged.extend(YAML_ALIAS.findall(value))

        if parent == ENV_FILE and item:
            loaded.append(value if name == ENV_FILE_PATH else content.strip("'\" "))
        elif name == ENV_FILE and value:
            loaded.extend(path.strip("'\" ") for path in value.strip("[]").split(",")
                          if path.strip())

        if key is not None:
            defined = YAML_ANCHOR.match(value)
            open_keys.append((indent + 2 if item else indent, name or "",
                              defined.group(1) if defined else None))

    for alias in merged:
        variables.update(anchored.get(alias, []))

    return sorted(variables), loaded
