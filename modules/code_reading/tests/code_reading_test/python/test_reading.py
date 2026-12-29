"""A Python file's text and its tree, and which texts have none.

One place says what cannot be read, so that no two readers of one file say two
things of it.
"""

from __future__ import annotations

import ast

import pytest
from argus_testkit import Assertion, Scenario, all_of, on_a_small_stack, the_answer_was
from code_reading.python.reading import Read, read, the_lines_of, where_it_starts

SOME_SOURCE = "def average(sales):\n    return sum(sales) // len(sales)\n"
A_BYTE_ORDER_MARK = "\ufeff"

# Past what the parser follows: a sign on a sign, of which it follows a fixed number,
# and a sum of so many terms, each deeper than the one before it, of which it follows
# what the stack it runs on holds.
NESTED_TOO_DEEP_FOR_THE_PARSER = f"total = {'-' * 10_000}1\n"
NESTED_TOO_DEEP_FOR_ITS_TREE = f"total = {'+'.join('1' * 100_000)}\n"


@pytest.mark.unit
@pytest.mark.parametrize(("text", "lines"), [
    ("a = 1\nb = 2\n", ["a = 1", "b = 2"]),
    ("a = 1\nb = 2", ["a = 1", "b = 2"]),
    ("a = 1\r\nb = 2\r\n", ["a = 1", "b = 2"]),
    ("a = 1\r\r\nb = 2\r\r\n", ["a = 1", "", "b = 2", ""]),
    ("a = 1\f\nb = '\v\u2028'\n", ["a = 1\f", "b = '\v\u2028'"]),
    ("", [])
], ids=["each-ended", "the-last-not-ended", "ended-for-windows", "ended-twice-over",
        "with-what-ends-none", "none"])
def test_a_text_s_lines_are_the_ones_the_parser_counts(text: str, lines: list[str]) -> None:
    Scenario() \
        .when(lambda: the_lines_of(text)) \
        .then(the_answer_was(lines))


@pytest.mark.unit
def test_what_was_read_is_the_text_and_its_tree() -> None:
    Scenario() \
        .when(lambda: read(SOME_SOURCE)) \
        .then(all_of(_its_text_is(SOME_SOURCE), _it_defines("average")))


@pytest.mark.unit
def test_a_file_that_opens_with_a_byte_order_mark_is_read_without_it() -> None:
    # Some editors write one. It says how the file is encoded, and every position in
    # the tree is counted without it.
    Scenario() \
        .when(lambda: read(f"{A_BYTE_ORDER_MARK}{SOME_SOURCE}")) \
        .then(all_of(_its_text_is(SOME_SOURCE), _it_defines("average")))


@pytest.mark.unit
@pytest.mark.parametrize("source", [
    "(see above)",
    "total = 1\0\n",
    "name = '\udc80'\n",
    NESTED_TOO_DEEP_FOR_THE_PARSER,
    NESTED_TOO_DEEP_FOR_ITS_TREE
], ids=["prose", "a-null", "a-character-no-encoding-holds", "nested-too-deep-for-the-parser",
        "nested-too-deep-for-its-tree"])
def test_a_text_the_parser_cannot_read_is_not_read_whatever_it_raises(source: str) -> None:
    # Four things are raised for these five, and one let through ends the pass, or the
    # walk, that asked about the file.
    Scenario() \
        .when(on_a_small_stack(lambda: read(source))) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_a_definition_starts_at_its_first_decorator() -> None:
    # `ast` puts a function's `lineno` on the `def`, so the obvious reading silently
    # drops what registers it.
    [a_function] = ast.parse("@app.get(ROUTE)\n@traced\ndef summary(): ...\n").body
    assert isinstance(a_function, ast.FunctionDef)

    Scenario() \
        .when(lambda: where_it_starts(a_function)) \
        .then(the_answer_was(1))


def _its_text_is(text: str) -> Assertion[Read | None]:
    def its_text_is(file: Read | None) -> bool:
        if file is None:
            raise AssertionError(f"Expected the text [{text}], and the file was not read.")

        if file.text != text:
            raise AssertionError(f"Expected the text [{text}], got [{file.text}].")

        return True

    return its_text_is


def _it_defines(name: str) -> Assertion[Read | None]:
    def it_defines(file: Read | None) -> bool:
        if file is None:
            raise AssertionError(f"Expected a tree defining [{name}], and the file was not read.")

        defined = [node.name for node in file.tree.body if isinstance(node, ast.FunctionDef)]

        if defined != [name]:
            raise AssertionError(f"Expected a tree defining [{name}], got one defining {defined}")

        return True

    return it_defines
