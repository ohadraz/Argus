"""Which language a file is written in, by the ending of its name.

The one place an ending is read: whoever asks holds a path and is answered with a
language, or with none.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from code_reading import Language, the_language_of


@pytest.mark.unit
@pytest.mark.parametrize("path", [
    "src/io_shop/spend_summary.py", "conftest.py", "src/io_shop/__init__.py"
], ids=["in-a-directory", "at-the-root", "a-package-s-own"])
def test_a_file_named_as_python_is_read_as_python(path: str) -> None:
    Scenario() \
        .when(lambda: the_language_of(path)) \
        .then(_it_is_called("Python"))


@pytest.mark.unit
@pytest.mark.parametrize("path", [
    "deploy/values-production.yaml", "README.md", "Dockerfile", "src/io_shop/summary.py.txt",
    "src/io_shop/summary.pyc", "src/happy"
], ids=["configuration", "prose", "no-ending", "python-kept-as-text", "python-compiled",
        "the-letters-with-no-dot"])
def test_a_file_named_as_nothing_read_here_is_in_no_language(path: str) -> None:
    Scenario() \
        .when(lambda: the_language_of(path)) \
        .then(the_answer_was(None))


def _it_is_called(name: str) -> Assertion[Language | None]:
    def it_is_called(language: Language | None) -> bool:
        if language is None:
            raise AssertionError(f"Expected the language to be [{name}], got none.")

        if language.name != name:
            raise AssertionError(f"Expected the language to be [{name}], got [{language.name}].")

        return True

    return it_is_called
