"""The definitions of a Python file, as everything that compares two texts of one walks
them: under an `if` or a `try` too, and never inside a function."""

from __future__ import annotations

import ast

import pytest
from argus_testkit import Scenario, the_answer_was
from code_reading.python.walking import definitions_in, names_assigned_by, statements_of


@pytest.mark.unit
def test_a_definition_is_named_by_the_classes_it_is_in_and_a_class_comes_before_its_own() -> None:
    some_file = (
        "def first(): ...\n"
        "class Ledger:\n"
        "    def total(self): ...\n"
        "    class Row:\n"
        "        async def price(self): ...\n"
        "def last(): ...\n"
    )

    Scenario() \
        .when(lambda: _the_names_defined_in(some_file)) \
        .then(the_answer_was(["first", "Ledger", "Ledger.total", "Ledger.Row",
                              "Ledger.Row.price", "last"]))


@pytest.mark.unit
@pytest.mark.parametrize("some_file", [
    "if FAST:\n    def average(): ...\n",
    "if FAST: ...\nelif SLOW: ...\nelse:\n    def average(): ...\n",
    "try:\n    def average(): ...\nexcept ImportError: ...\n",
    "try: ...\nexcept ImportError:\n    def average(): ...\n",
    "match PACE:\n    case 1:\n        def average(): ...\n",
    "with PACE:\n    def average(): ...\n",
    "for each in PACES:\n    def average(): ...\n"
], ids=["an-if", "an-else", "a-try", "an-except", "a-case", "a-with", "a-loop"])
def test_a_definition_on_any_branch_is_one_of_its_module(some_file: str) -> None:
    Scenario() \
        .when(lambda: _the_names_defined_in(some_file)) \
        .then(the_answer_was(["average"]))


@pytest.mark.unit
def test_what_a_function_defines_inside_itself_is_its_body() -> None:
    Scenario() \
        .when(lambda: _the_names_defined_in("def average():\n    def inner(): ...\n")) \
        .then(the_answer_was(["average"]))


@pytest.mark.unit
def test_every_name_a_statement_assigns_is_said_and_what_it_only_reaches_into_is_not() -> None:
    some_file = ("total = 1\n"
                 "first, (second, *rest) = ROWS\n"
                 "one = other = 2\n"
                 "typed: int\n"
                 "type Money = int\n"
                 "ROWS[0] = summary.total = 3\n")

    Scenario() \
        .when(lambda: [names_assigned_by(statement)
                       for _, statement in statements_of(ast.parse(some_file).body)
                       if isinstance(statement, ast.Assign | ast.AnnAssign | ast.TypeAlias)]) \
        .then(the_answer_was([["total"], ["first", "second", "rest"], ["one", "other"],
                              ["typed"], ["Money"], []]))


def _the_names_defined_in(source: str) -> list[str]:
    return [name for name, _ in definitions_in(ast.parse(source).body)]
