"""The import-linter contracts as `pyproject.toml` declares them, and that they can
see every module, in the checkout they are read from.
"""
import sys
import tomllib
from collections.abc import Mapping
from importlib import util
from pathlib import Path
from typing import Any

import grimp
from grimp import ImportGraph

from scripts.layering.workspace import MODULES, REPOSITORY

CONFIGURATION = REPOSITORY / "pyproject.toml"

INDEPENDENCE_CONTRACT = "an agent knows the kernel and its own sources, never another agent"
WALK_CONTRACT = "the walk writes to no store the fence cannot reach"
AUTONOMY_CONTRACT = "only the walk, the worker's root and the Mitigator reach the autonomy policy"


def _the_modules_on_disk() -> set[str]:
    """Every package under `modules/` that a contract could have an opinion about.

    `modules/` alone: what lives in `test_support/` - the testkit and the doubles -
    is never imported by anything that ships, and a contract naming it would be a
    contract about the suites.
    """
    return {
        directory.name
        for directory in MODULES.iterdir()
        if directory.is_dir() and (directory / "pyproject.toml").exists()
    }


def _the_contracts() -> list[dict[str, object]]:
    """The contracts as `pyproject.toml` declares them."""
    with CONFIGURATION.open("rb") as configuration:
        contracts = tomllib.load(configuration)["tool"]["importlinter"]["contracts"]

        return list(contracts)


def the_modules_the_contracts_see() -> set[str]:
    """What `root_packages` names - the whole of what import-linter will analyze."""
    with CONFIGURATION.open("rb") as configuration:
        return set(tomllib.load(configuration)["tool"]["importlinter"]["root_packages"])


def the_independent_modules() -> set[str]:
    """The packages the independence contract says know nothing of each other.

    Read from the contract because the contract is where the membership is
    argued, and a second list here is the one that goes stale the day a sixth
    agent is written.
    """
    for contract in _the_contracts():
        if contract.get("name") != INDEPENDENCE_CONTRACT:
            continue

        modules = contract.get("modules", [])

        if isinstance(modules, list):
            return {str(module) for module in modules}

        break

    print(
        f"no contract named [{INDEPENDENCE_CONTRACT}] in pyproject.toml, so the "
        "agents cannot be read and their suites cannot be held apart.",
        file=sys.stderr
    )
    sys.exit(1)


def the_autonomy_contract() -> Mapping[str, Any]:
    """The autonomy contract as `pyproject.toml` declares it.

    Read whole rather than restated here, for the reason the agents are:
    who may reach the policy is argued in the contract, and the suites are held
    to that one list of allowances.
    """
    for contract in _the_contracts():
        if contract.get("name") == AUTONOMY_CONTRACT:
            return contract

    print(
        f"no contract named [{AUTONOMY_CONTRACT}] in pyproject.toml, so who may "
        "reach the autonomy policy cannot be read and the suites cannot be held to it.",
        file=sys.stderr
    )
    sys.exit(1)


def the_walk() -> set[str]:
    """The packages that walk an incident, as the walk's contract names them.

    Read from the contract for the reason the agents are: the contract is where
    the membership is argued, and the rule over the SDKs is the same rule's
    other half.
    """
    for contract in _the_contracts():
        if contract.get("name") != WALK_CONTRACT:
            continue

        modules = contract.get("source_modules", [])

        if isinstance(modules, list):
            return {str(module) for module in modules}

        break

    print(
        f"no contract named [{WALK_CONTRACT}] in pyproject.toml, so the packages "
        "that walk an incident cannot be read and held to it.",
        file=sys.stderr
    )
    sys.exit(1)


def the_whole_graph() -> ImportGraph:
    """The workspace's import graph with the third parties in it - built here
    and nowhere else, because import-linter's would then hold every one of its
    contracts against them too."""
    return grimp.build_graph(
        *sorted(the_modules_the_contracts_see()),
        include_external_packages=True,
        cache_dir=None
    )


def every_module_is_analyzed() -> None:
    """Refuses to report on a graph that does not contain the whole workspace.

    Reported as a failure rather than added silently, because which layer a new
    module belongs to is a decision somebody has to make: adding it here would
    mean guessing, and guessing it into the analysis is how a module ends up
    quietly allowed to import anything.
    """
    unseen = _the_modules_on_disk() - the_modules_the_contracts_see()

    if unseen:
        print(
            "these modules are not named in `root_packages`, so no contract can "
            "see them:\n"
            + "\n".join(f"  {module}" for module in sorted(unseen))
            + "\nAdd them to `[tool.importlinter] root_packages` in pyproject.toml.",
            file=sys.stderr
        )
        sys.exit(1)


def every_package_is_this_checkouts() -> None:
    """Refuses to report on code from another checkout than the contracts'.

    Both graphs import the packages from whichever interpreter runs this, and
    each checkout's environment finds them in its own `modules/` - so this
    script run with another checkout's interpreter would hold that checkout's
    code to these contracts, while the rules that read files read these. A
    verdict about a mix can pass when neither checkout would.
    """
    elsewhere: dict[str, Path | None] = {}

    for package in sorted(the_modules_the_contracts_see()):
        spec = util.find_spec(package)
        origin = None if spec is None or spec.origin is None else Path(spec.origin).resolve()

        if origin is None or not origin.is_relative_to(MODULES.resolve()):
            elsewhere[package] = origin

    if elsewhere:
        print(
            f"these packages are not imported from this checkout's `{MODULES}`, so "
            "the graphs would be of other code than the contracts and files read here:\n"
            + "\n".join(f"  {package}: {origin or 'not importable'}"
                        for package, origin in elsewhere.items())
            + "\nRun this with this checkout's own interpreter (`uv run` from its root).",
            file=sys.stderr
        )
        sys.exit(1)
