"""That every package is in a layer and imports only what is beneath it, and that
no package depends on itself through others.
"""
import sys
import tomllib
from collections.abc import Collection, Mapping, Sequence
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter
from typing import Any

from grimp import ImportGraph
from importlinter.contracts.layers import LayersContract

from scripts.layering.contracts import CONFIGURATION, the_modules_the_contracts_see
from scripts.layering.workspace import (
    MODULES,
    WORKSPACE_DISTRIBUTION,
    the_distribution_named_by,
)

# What tells apart the packages of one layer, in import-linter's own spelling: `:`
# where one may import another, `|` where none may.
_BESIDE_ONE_ANOTHER = (":", "|")


def the_packages_in_no_layer(layers: Sequence[str], packages: Collection[str]) -> list[str]:
    """Every one of `packages` that no layer names, given as the contract declares
    them: from the highest down, each a package or several with `:` or `|` between.

    A package in no layer is one the contract says nothing of. Empty where each is
    in one.
    """
    placed = {package.strip() for layer in layers for package in _each_beside_another(layer)}

    return sorted(set(packages) - placed)


def a_circle_among(dependencies: Mapping[str, Collection[str]]) -> list[str]:
    """One circle among what each package declares it depends on, from a package
    round to itself, or empty where there is none.

    The layers cannot say it: two packages of one layer may import one another there.
    One circle rather than every one, since taking one apart changes the rest.
    """
    try:
        TopologicalSorter(dependencies).prepare()
    except CycleError as circle:
        # Each is what the one after it depends on, so it is read from its end.
        return list(reversed(circle.args[1]))

    return []


def what_goes_against_the_layers(graph: ImportGraph) -> None:
    """Prints each way the workspace is not in layers: a package in none, a circle,
    and import-linter's own account of each import that goes up.

    Only says so, and fails nothing yet.
    """
    contract = _the_layers()
    unplaced = the_packages_in_no_layer(contract["layers"], the_modules_the_contracts_see())
    circle = a_circle_among(_what_each_package_depends_on())

    if unplaced:
        print(
            "REPORTED, NOT REFUSED: these packages are in no layer, so nothing says what "
            "they may import:\n"
            + "\n".join(f"  {package}" for package in unplaced)
            + "\nAdd each to the layers in pyproject.toml: the lowest that has everything it "
              "imports beside it or beneath it.",
            file=sys.stderr
        )

    if circle:
        print(
            "REPORTED, NOT REFUSED: these packages depend on one another in a circle: "
            + " -> ".join(circle),
            file=sys.stderr
        )

    layered = LayersContract(contract["name"], {}, contract)
    # A copy, since a contract may change the graph it is given.
    check = layered.check(deepcopy(graph), verbose=False)

    if check.kept:
        print(f"{contract['name']}: kept")
    else:
        print(f"REPORTED, NOT REFUSED: {contract['name']}")
        layered.render_broken_contract(check)


def _each_beside_another(layer: str) -> list[str]:
    for between in _BESIDE_ONE_ANOTHER:
        if between in layer:
            return layer.split(between)

    return [layer]


def _the_layers() -> dict[str, Any]:
    """The contract that says the layers, as `pyproject.toml` declares it."""
    with CONFIGURATION.open("rb") as configuration:
        contract: dict[str, Any] = tomllib.load(configuration)["tool"]["argus"]["layers"]

        return contract


def _what_each_package_depends_on() -> dict[str, set[str]]:
    """The workspace packages each package names, in its own dependencies or in an
    extra's."""
    named: dict[str, set[str]] = {}

    for path in sorted(MODULES.glob("*/pyproject.toml")):
        with path.open("rb") as configuration:
            project = tomllib.load(configuration)["project"]

        requirements = [*project.get("dependencies", []),
                        *(requirement
                          for extra in project.get("optional-dependencies", {}).values()
                          for requirement in extra)]
        distributions = {the_distribution_named_by(requirement) for requirement in requirements}
        # An extra may name its own package, for another of its extras.
        named[path.parent.name] = {
            distribution.removeprefix(WORKSPACE_DISTRIBUTION) for distribution in distributions
            if distribution.startswith(WORKSPACE_DISTRIBUTION)
        } - {path.parent.name}

    return named
