"""What a Python file defines: where each definition is, and what it is called.

Two readings of what a definition is. A file is cut at those directly in the module
or in a class; a name is looked for at any depth.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from code_reading import Definition
from code_reading.python.definitions import definitions_directly_in, names_defined_in

A_BYTE_ORDER_MARK = "\ufeff"


@pytest.mark.unit
def test_each_top_level_function_is_a_definition_with_its_lines() -> None:
    Scenario() \
        .given(
            some_source := "\n".join([
                "LIMIT = 3",                     # 1
                "def first() -> None:",          # 2
                "    return None",               # 3
                "",                              # 4
                "async def second(",             # 5
                "        count: int) -> int:",   # 6
                "    return count"               # 7
            ])
        ) \
        .when(lambda: definitions_directly_in(some_source)) \
        .then(the_answer_was([
            Definition(name="first", first_line=2, last_line=3, signature_last_line=2),
            Definition(name="second", first_line=5, last_line=7, signature_last_line=6)
        ]))


@pytest.mark.unit
def test_a_class_holds_the_definitions_in_it_each_named_for_every_class_around_it() -> None:
    Scenario() \
        .given(
            some_source := "\n".join([
                "class Outer:",                          # 1
                "    LIMIT = 3",                         # 2
                "    class Inner:",                      # 3
                "        def method(self) -> None:",     # 4
                "            return None"                # 5
            ])
        ) \
        .when(lambda: definitions_directly_in(some_source)) \
        .then(the_answer_was([
            Definition(
                name="Outer", first_line=1, last_line=5, signature_last_line=1,
                within=(Definition(
                    name="Outer.Inner", first_line=3, last_line=5, signature_last_line=3,
                    within=(Definition(name="Outer.Inner.method", first_line=4, last_line=5,
                                       signature_last_line=4),)
                ),)
            )
        ]))


@pytest.mark.unit
def test_a_function_defined_inside_a_function_stays_inside_it() -> None:
    # The inner one is part of what the outer one does, and read alone it is
    # a helper with no caller.
    Scenario() \
        .given(
            some_source := "\n".join([
                "def outer() -> None:",          # 1
                "    def inner() -> None:",      # 2
                "        return None",           # 3
                "    return inner()"             # 4
            ])
        ) \
        .when(lambda: definitions_directly_in(some_source)) \
        .then(the_answer_was([
            Definition(name="outer", first_line=1, last_line=4, signature_last_line=1)
        ]))


@pytest.mark.unit
def test_a_function_under_an_if_is_not_directly_in_the_module() -> None:
    # It stays with the lines around it, which say when it is the one defined.
    Scenario() \
        .given(some_source := "if FAST:\n    def total(): ...\nelse:\n    def total(): ...\n") \
        .when(lambda: definitions_directly_in(some_source)) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_a_decorated_function_starts_at_its_first_decorator() -> None:
    # A route or a fixture cut away from what registers it is a passage that no
    # longer says what it is for.
    Scenario() \
        .given(
            some_source := "\n".join([
                "@app.get(SUMMARY_ROUTE)",     # 1
                "@traced",                     # 2
                "def summary() -> None:",      # 3
                "    return None"              # 4
            ])
        ) \
        .when(lambda: definitions_directly_in(some_source)) \
        .then(the_answer_was([
            Definition(name="summary", first_line=1, last_line=4, signature_last_line=3)
        ]))


@pytest.mark.unit
def test_a_class_whose_first_method_is_decorated_has_its_class_line_alone_for_a_signature() -> None:
    # A class's body opens at its first statement's first line, decorators
    # included. Read from the `def` instead, the class's signature would take
    # the `@property` above it, as though the class were that property.
    Scenario() \
        .given(
            some_source := "\n".join([
                "class Spend:",                  # 1
                "    @property",                 # 2
                "    def total(self) -> int:",   # 3
                "        return 0"               # 4
            ])
        ) \
        .when(lambda: definitions_directly_in(some_source)) \
        .then(the_answer_was([
            Definition(
                name="Spend", first_line=1, last_line=4, signature_last_line=1,
                within=(Definition(name="Spend.total", first_line=2, last_line=4,
                                   signature_last_line=3),)
            )
        ]))


@pytest.mark.unit
def test_a_definition_on_one_line_has_that_line_for_a_signature() -> None:
    Scenario() \
        .given(some_source := "def total(): return 0\n") \
        .when(lambda: definitions_directly_in(some_source)) \
        .then(the_answer_was([
            Definition(name="total", first_line=1, last_line=1, signature_last_line=1)
        ]))


@pytest.mark.unit
def test_a_file_that_opens_with_a_byte_order_mark_is_cut_where_it_would_be_without_it() -> None:
    Scenario() \
        .when(lambda: definitions_directly_in(f"{A_BYTE_ORDER_MARK}def total(): return 0\n")) \
        .then(the_answer_was([
            Definition(name="total", first_line=1, last_line=1, signature_last_line=1)
        ]))


@pytest.mark.unit
def test_a_module_with_no_definitions_is_told_from_a_text_that_is_no_module() -> None:
    # One has a body that is all one passage, and the other a structure nobody can
    # say anything of.
    Scenario() \
        .when(lambda: [definitions_directly_in("LIMIT = 3\n"),
                       definitions_directly_in("def (((")]) \
        .then(the_answer_was([[], None]))


@pytest.mark.unit
def test_a_name_defined_at_any_depth_is_named_once_and_by_itself() -> None:
    # Whoever names an inner helper, or one of two behind an `if`, names code of the
    # file all the same.
    Scenario() \
        .given(
            some_source := "\n".join([
                "class Summary:",
                "    def total(self):",
                "        def priced(sale): ...",
                "if FAST:",
                "    def average(): ...",
                "else:",
                "    def average(): ..."
            ])
        ) \
        .when(lambda: sorted(names_defined_in(some_source) or [])) \
        .then(the_answer_was(["Summary", "average", "priced", "total"]))


@pytest.mark.unit
def test_a_text_that_is_no_module_names_nothing_and_says_so() -> None:
    Scenario() \
        .when(lambda: [names_defined_in("LIMIT = 3\n"), names_defined_in("def (((")]) \
        .then(the_answer_was([[], None]))
