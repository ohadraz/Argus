"""What holds of every settings class a process of Argus's can build.

The base they are all declared on says it once (`core.DeclaredSettings`), and a class
may set its own configuration beside its fields, so whether each still says it is asked
here, where every process is installed.
"""

from __future__ import annotations

import importlib
import pkgutil
from types import ModuleType

import apps
import pytest
from argus_testkit import Assertion, Scenario
from core import DeclaredSettings


@pytest.mark.unit
def test_no_settings_class_says_what_it_was_handed_when_it_is_refused() -> None:
    # One that did would print the rest of `.env`, every credential in it included.
    Scenario() \
        .given(_every_module_of_a_process()) \
        .when(lambda: _every_class_declared_on(DeclaredSettings)) \
        .then(_each_hides_what_it_was_handed())


def _every_module_of_a_process() -> list[ModuleType]:
    """Each, imported, and with it whatever declares a setting the process reads. All
    but `__main__`, which starts one."""
    return [importlib.import_module(module.name)
            for module in pkgutil.walk_packages(apps.__path__, f"{apps.__name__}.")
            if not module.name.endswith(".__main__")]


def _every_class_declared_on(base: type[DeclaredSettings]) -> set[type[DeclaredSettings]]:
    return {base}.union(*(_every_class_declared_on(below) for below in base.__subclasses__()))


def _each_hides_what_it_was_handed() -> Assertion[set[type[DeclaredSettings]]]:
    def assertion(declared: set[type[DeclaredSettings]]) -> bool:
        if declared == {DeclaredSettings}:
            raise AssertionError("Expected settings classes to ask about, and found none.")

        saying = sorted(f"{settings.__module__}.{settings.__name__}" for settings in declared
                        if not settings.model_config.get("hide_input_in_errors"))

        if saying:
            raise AssertionError(f"Expected every settings class to hide what it was handed "
                                 f"where it is refused, and these say it: {saying}.")

        return True

    return assertion
