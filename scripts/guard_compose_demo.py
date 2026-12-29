#!/usr/bin/env python3
"""
Fails if the compose demos have fallen out of step with the stack `nox` runs.

The demos (`docker-compose.demo-free.yml`, `docker-compose.demo-paid.yml`)
start Argus's processes from `compose/demo.yml`, while `nox -s stack` and its
relatives start them on the host from `_LOCAL_SERVICES` in `noxfile.py`. The
two lists are written separately, and nothing but this notices a process added
to one and not the other - a demo that comes up healthy without it.

It also asks the question that went wrong the first time a demo was walked: a
setting whose default is an address on `localhost`, or that `.env.example` sets to
one, is right on the host, where every party is published there, and wrong in a
container, where `localhost` is the container itself: a container is handed `.env`
too. Every such setting has to be said again, by service name,
under `x-argus-addresses` in `compose/demo.yml`. The read tier's Grafana address
was not, and every alert-rule read was refused while the stack looked healthy.

And it holds every process to being started again when it ends of a fault, so
many times and no more (spec §19): a process with no such line stays down after
its first fault, and one started again without end hides that it never works.

Read as text and syntax trees rather than run: `noxfile.py` would import nox,
and `docker compose config` would want the `.env` a CI runner does not have.
"""
import ast
import re
import sys
from collections.abc import Mapping
from pathlib import Path

from guard_compose_roles import the_services

REPO_ROOT = Path(__file__).resolve().parent.parent
NOXFILE = REPO_ROOT / "noxfile.py"
DEMO_SERVICES = REPO_ROOT / "compose" / "demo.yml"
SOURCES = REPO_ROOT / "modules"
EXAMPLE_SETTINGS = REPO_ROOT / ".env.example"

# Where `noxfile.py` lists the processes a host stack starts.
LOCAL_SERVICES = "_LOCAL_SERVICES"

# How a process is named in each place: `-m apps.<process>` on the host, the
# image's `PROCESS` build argument in compose.
A_PROCESS_MODULE = re.compile(r"^apps\.(\w+)$")
A_PROCESS_ARGUMENT = re.compile(r"\bPROCESS:\s*(\w+)")

# What a service says becomes of it when it ends, the policy the services share by
# an anchor, and the one form of it accepted: after a failure, and so many times.
A_RESTART = re.compile(r"^    restart:\s*(\S+)\s*$", re.MULTILINE)
THE_SHARED_RESTART = re.compile(r"^x-restarted:\s*&(\w+)\s+(\S+)\s*$", re.MULTILINE)
A_CAPPED_RESTART = re.compile(r"^on-failure:[1-9]\d*$")

# The services built from a process's image that nothing starts again, each with
# why. One that no longer needs its line is refused too.
LEFT_ENDED: Mapping[str, str] = {
    "janitor": "runs a script from the write tier's image, and `up` stops where it fails"
}

# The anchor in `compose/demo.yml` that every Argus container's addresses are
# set under, and one setting of it: two spaces in, a name, a colon.
ADDRESSES_ANCHOR = "x-argus-addresses:"
AN_ADDRESS = re.compile(r"^  ([A-Z][A-Z0-9_]*):")

# One setting of `.env.example` that is not commented out, and its value.
A_SETTING = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")

# What makes a value an address only the host can use.
THE_HOST_ITSELF = ("localhost", "127.0.0.1")

# How pydantic-settings is told a class's prefix and a field's own name.
SETTINGS_CONFIG = "model_config"
ENV_PREFIX = "env_prefix"
FIELD = "Field"
DEFAULT = "default"
ALIASES = ("validation_alias", "alias")


def the_processes_nox_starts(noxfile: Path) -> set[str]:
    """Every `apps.<process>` named in `_LOCAL_SERVICES`, by process."""
    tree = ast.parse(noxfile.read_text(encoding="utf-8"), filename=str(noxfile))

    for node in tree.body:
        targets: list[ast.expr]
        value: ast.expr | None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        else:
            continue

        if value is not None and any(isinstance(target, ast.Name) and target.id == LOCAL_SERVICES
                                     for target in targets):
            return {
                found.group(1)
                for constant in ast.walk(value)
                if isinstance(constant, ast.Constant) and isinstance(constant.value, str)
                and (found := A_PROCESS_MODULE.match(constant.value))
            }

    raise SystemExit(f"{LOCAL_SERVICES} is no longer assigned in {NOXFILE.name}: "
                     f"point this guard at its new home.")


def the_processes_compose_starts(demo: str) -> set[str]:
    """Every process an image of `compose/demo.yml` is built for."""
    return set(A_PROCESS_ARGUMENT.findall(demo))


def the_services_not_started_again(demo: str, processes: set[str]) -> list[str]:
    """Each service of `demo` that runs one of `processes` and says nothing capped
    of being started again, but for those in `LEFT_ENDED` - and each line there that
    nothing needs any more. Said for a person."""
    shared = {f"*{name}": policy for name, policy in THE_SHARED_RESTART.findall(demo)}
    defects = []
    left_ended = set()

    for name, block in the_services(demo).items():
        process = A_PROCESS_ARGUMENT.search(block)

        if process is None or process.group(1) not in processes:
            continue

        said = A_RESTART.search(block)
        policy = shared.get(said.group(1), said.group(1)) if said else None

        if policy is not None and A_CAPPED_RESTART.match(policy):
            continue

        if name in LEFT_ENDED:
            left_ended.add(name)
            continue

        defects.append(f"service `{name}` runs `{process.group(1)}` and says "
                       f"{f'`restart: {policy}`' if policy else 'nothing of a restart'}")

    defects.extend(f"`{name}` has a line in LEFT_ENDED that nothing needs any more"
                   for name in sorted(set(LEFT_ENDED) - left_ended))

    return defects


def the_addresses_compose_sets(demo: str) -> set[str]:
    """Every setting under `x-argus-addresses`, up to the first line that is
    not one."""
    lines = demo.splitlines()
    start = next((index for index, line in enumerate(lines)
                  if line.startswith(ADDRESSES_ANCHOR)), None)

    if start is None:
        raise SystemExit(f"{ADDRESSES_ANCHOR} is gone from {DEMO_SERVICES.name}: "
                         f"point this guard at its new home.")

    names = set()
    for line in lines[start + 1:]:
        found = AN_ADDRESS.match(line)
        if found is None:
            break
        names.add(found.group(1))

    return names


def the_settings_defaulting_to_the_host(source_file: Path) -> list[tuple[str, int]]:
    """Each setting `source_file` declares whose default names `localhost`,
    as the environment variable that sets it, with its line."""
    tree = ast.parse(source_file.read_text(encoding="utf-8"), filename=str(source_file))
    found = []

    for cls in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
        prefix = _the_prefix_of(cls)

        for statement in cls.body:
            if not (isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name)
                    and statement.value is not None):
                continue

            default, alias = _the_default_and_alias(statement.value)
            if default is not None and any(host in default for host in THE_HOST_ITSELF):
                found.append((alias or f"{prefix}{statement.target.id}".upper(), statement.lineno))

    return found


def the_settings_the_example_puts_on_the_host(example: str) -> list[tuple[str, int]]:
    """Each setting `.env.example` sets to an address on `localhost`, with its line.
    One that is commented out is a default, and read where it is declared."""
    return [
        (found.group(1), number)
        for number, line in enumerate(example.splitlines(), start=1)
        if (found := A_SETTING.match(line)) is not None
        and any(host in found.group(2) for host in THE_HOST_ITSELF)
    ]


def _the_prefix_of(cls: ast.ClassDef) -> str:
    """The `env_prefix` a class's own `model_config` gives, or none."""
    for statement in cls.body:
        if (isinstance(statement, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == SETTINGS_CONFIG
                        for target in statement.targets)
                and isinstance(statement.value, ast.Call)):
            for keyword in statement.value.keywords:
                if keyword.arg == ENV_PREFIX and isinstance(keyword.value, ast.Constant):
                    return str(keyword.value.value)

    return ""


def _the_default_and_alias(value: ast.expr) -> tuple[str | None, str | None]:
    """A field's default when it is a string, and the name it is read by when
    it gives one."""
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return value.value, None

    if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == FIELD:
        default = next((keyword.value for keyword in value.keywords if keyword.arg == DEFAULT),
                       value.args[0] if value.args else None)
        alias = next((keyword.value for keyword in value.keywords if keyword.arg in ALIASES), None)

        return _a_string(default), _a_string(alias)

    return None, None


def _a_string(node: ast.expr | None) -> str | None:
    """The string `node` spells out, if it spells one."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value

    return None


def main() -> None:
    demo = DEMO_SERVICES.read_text(encoding="utf-8")
    compose_label = DEMO_SERVICES.relative_to(REPO_ROOT).as_posix()

    started = the_processes_nox_starts(NOXFILE)
    missing_processes = sorted(started - the_processes_compose_starts(demo))
    not_started_again = the_services_not_started_again(demo, started)

    set_there = the_addresses_compose_sets(demo)
    missing_addresses = sorted([
        *(f"{name}, defaulted at {source_file.relative_to(REPO_ROOT).as_posix()}:{lineno}"
          for source_file in sorted(SOURCES.glob("*/src/**/*.py"))
          for name, lineno in the_settings_defaulting_to_the_host(source_file)
          if name not in set_there),
        *(f"{name}, set at {EXAMPLE_SETTINGS.name}:{lineno}"
          for name, lineno in the_settings_the_example_puts_on_the_host(
              EXAMPLE_SETTINGS.read_text(encoding="utf-8"))
          if name not in set_there)
    ])

    if missing_processes:
        print(
            f"{NOXFILE.name} starts processes {compose_label} has no service for, so the compose "
            f"demos come up without them:\n"
            + "\n".join(f"  apps.{process}" for process in missing_processes),
            file=sys.stderr
        )

    if missing_addresses:
        print(
            f"Settings are given an address on the host itself and are not said again, by "
            f"service name, under {ADDRESSES_ANCHOR} in {compose_label} - in a container "
            f"`localhost` is the container, and each would be asked there:\n"
            + "\n".join(f"  {missing}" for missing in missing_addresses),
            file=sys.stderr
        )

    if not_started_again:
        print(
            f"Every process in {compose_label} is started again when it ends of a fault, so "
            f"many times and no more (`restart: on-failure:<how many>`):\n"
            + "\n".join(f"  {defect}" for defect in not_started_again),
            file=sys.stderr
        )

    if missing_processes or missing_addresses or not_started_again:
        sys.exit(1)


if __name__ == "__main__":
    main()
