"""What the text written for a file is: Python at all, and a word standing in for
the file rather than the file.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from code_reading.python.content import is_a_placeholder, is_one_bare_word, is_source

SOME_MODULE = "def average(sales):\n    return sum(sales) // len(sales)\n"
A_BYTE_ORDER_MARK = "\ufeff"


@pytest.mark.unit
@pytest.mark.parametrize(("content", "source"), [
    (SOME_MODULE, True),
    (f"{A_BYTE_ORDER_MARK}{SOME_MODULE}", True),
    ("", True),
    ("PLACEHOLDER", True),
    ("(see above)", False),
    ("def average(sales):\n    return sum(\n", False),
    (f"total = {'-' * 10_000}1\n", False)
], ids=["a-module", "a-module-under-a-byte-order-mark", "nothing", "a-word", "prose",
        "cut-mid-statement", "nested-too-deep"])
def test_what_python_can_read_is_source_whatever_it_says(content: str, *,
                                                         source: bool) -> None:
    Scenario() \
        .when(lambda: is_source(content)) \
        .then(the_answer_was(source))


@pytest.mark.unit
@pytest.mark.parametrize(("content", "placeholder"), [
    ("PLACEHOLDER", True),
    ("TODO\n", True),
    ("...\n", True),
    ('"""What a shopper has spent."""\n\n...\n', True),
    ("rest_of_the_file()\n", True),
    (f"{A_BYTE_ORDER_MARK}PLACEHOLDER\n", True),
    (SOME_MODULE, False),
    ('"""The shop\'s pricing."""\n', False),
    ("", False),
    ("# ... the rest is unchanged ...\n", False),
    ("(see above)", False)
], ids=["a-word", "another-word", "an-ellipsis", "a-docstring-and-an-ellipsis", "a-call",
        "a-word-under-a-byte-order-mark", "a-module", "a-docstring-alone", "nothing",
        "comments-alone", "not-source"])
def test_a_module_of_nothing_but_bare_expressions_is_a_placeholder(content: str, *,
                                                                   placeholder: bool) -> None:
    # A module somebody wrote always does something: an import, a definition, an
    # assignment. A package's own file is often a docstring and nothing else, or
    # nothing at all, and what does not parse is no file to judge.
    Scenario() \
        .when(lambda: is_a_placeholder(content)) \
        .then(the_answer_was(placeholder))


@pytest.mark.unit
@pytest.mark.parametrize(("content", "one_word"), [
    ("PLACEHOLDER\n", True),
    ("PLACEHOLDER  # the rest is unchanged\n", True),
    ("flask\nnumpy\n", False),
    ("port: metrics\n", False),
    ("...\n", False),
    ("", False),
    ("a: b: c\n", False)
], ids=["a-word", "a-word-and-a-comment", "two-words", "a-setting", "an-ellipsis", "nothing",
        "not-read"])
def test_one_bare_word_is_one_name_and_nothing_else(content: str, *,
                                                    one_word: bool) -> None:
    # Asked of files that are not Python, where a list of requirements reads as bare
    # expressions too and is a file somebody wrote.
    Scenario() \
        .when(lambda: is_one_bare_word(content)) \
        .then(the_answer_was(one_word))
