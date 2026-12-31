"""What each name in a Python file stands for where it is read, as Python looks a name
up: which import it is, where it is another thing of the file's own, and where the
file binds it nowhere.
"""

from __future__ import annotations

import ast

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from code_reading.python.names import Imported, what_each_name_is

AVERAGE = Imported(module="shop.stats", name="average")
AN_IMPORT = "from shop.stats import average\n"

# Something of the file's own, whatever it is.
ITS_OWN = None


def _what_average_is_where_it_is_read_last(source: str) -> tuple[Imported | None, ...] | None:
    """What `average` may be at its last read in `source`, `None` where nothing in it
    binds the name."""
    tree = ast.parse(source)
    names = what_each_name_is(tree)
    reads = [node for node in ast.walk(tree) if isinstance(node, ast.Name)
             and node.id == "average" and isinstance(node.ctx, ast.Load)]

    return names.get(max(reads, key=lambda node: (node.lineno, node.col_offset)))


def _it_is_not(imported: Imported) -> Assertion[tuple[Imported | None, ...] | None]:
    def it_is_not(standing: tuple[Imported | None, ...] | None) -> bool:
        if standing is None or imported in standing:
            raise AssertionError(
                f"Expected something of the file's own and never [{imported}], got [{standing}]."
            )

        return True

    return it_is_not


@pytest.mark.unit
@pytest.mark.parametrize(("some_import", "imported"), [
    ("from stats import average", Imported("stats", "average")),
    ("from shop.stats import average", Imported("shop.stats", "average")),
    ("from stats import total as average", Imported("stats", "total")),
    ("from . import average", Imported(None, "average", level=1)),
    ("from ..stats import average", Imported("stats", "average", level=2)),
    ("import average", Imported(None, "average")),
    ("import shop.stats as average", Imported(None, "shop.stats")),
    ("import average.stats", Imported(None, "average"))
], ids=["a-function", "from-a-dotted-module", "under-another-name", "a-module-beside-it",
        "a-module-of-the-package-above", "a-module", "a-dotted-module-under-another-name",
        "a-dotted-module"])
def test_an_imported_name_is_what_its_import_takes_and_from_where(
    some_import: str, imported: Imported
) -> None:
    Scenario() \
        .when(lambda: _what_average_is_where_it_is_read_last(f"{some_import}\naverage(1)\n")) \
        .then(the_answer_was((imported,)))


@pytest.mark.unit
def test_a_name_the_file_binds_nowhere_is_left_out() -> None:
    Scenario() \
        .when(lambda: _what_average_is_where_it_is_read_last("average(1)\n")) \
        .then(the_answer_was(None))


@pytest.mark.unit
@pytest.mark.parametrize("its_reader", [
    "def f(average):\n    average(1)\n",
    "def f(*average):\n    average(1)\n",
    "def f():\n    average = min\n    average(1)\n",
    "def f():\n    average: int = 1\n    average(1)\n",
    "def f(rows):\n    for average in rows:\n        average(1)\n",
    "def f():\n    with open('rows') as average:\n        average(1)\n",
    "def f():\n    import statistics as average\n    average.mean(1)\n",
    "def f():\n    def average(row): ...\n    average(1)\n",
    "def f(rows):\n    if (average := min(rows)):\n        average(1)\n",
    "def f():\n    try:\n        g()\n    except ValueError as average:\n        average(1)\n",
    "def f(row):\n    match row:\n        case average:\n            average(1)\n",
    "def f(row):\n    match row:\n        case [*average]:\n            average(1)\n",
    "def f(row):\n    match row:\n        case {**average}:\n            average(1)\n",
    "def f(rows):\n    if rows:\n        average = min\n    average(1)\n",
    "g = lambda average: average(1)\n",
    "g = [average(1) for average in rows]\n",
    "def f(rows):\n    [average := row for row in rows]\n    average(1)\n",
    "def f(average):\n    def g():\n        average(1)\n",
    "average = min\naverage(1)\n",
    "def average(row): ...\naverage(1)\n",
    "class average: ...\naverage(1)\n",
    "class Page:\n    def average(self): ...\n    average = staticmethod(average)\n",
    "def f():\n    average: int\n    average(1)\n",
    "with LOCK:\n    average = min\naverage(1)\n",
    "try:\n    g()\nexcept ValueError as average:\n    average(1)\n",
    "match ROW:\n    case average:\n        average(1)\n",
    "def f():\n    average(1)\naverage = min\n"
], ids=["a-parameter", "a-starred-parameter", "a-local", "a-declared-local", "a-loop-s-name",
        "a-with-s-name", "another-import", "an-inner-function", "a-name-given-in-passing",
        "a-caught-error", "a-case", "a-case-s-rest", "a-case-s-other-keys",
        "a-local-given-under-an-if", "a-lambda-s-parameter", "a-comprehension-s-name",
        "a-name-given-inside-a-comprehension", "a-parameter-of-the-function-around",
        "taken-over-at-the-top", "defined-again-at-the-top", "a-class-of-its-name",
        "what-a-class-already-has", "a-local-only-declared", "taken-over-under-a-with",
        "a-caught-error-at-the-top", "a-case-at-the-top", "taken-over-before-a-function-runs"])
def test_a_name_the_file_binds_again_is_its_own_and_not_the_import(its_reader: str) -> None:
    Scenario() \
        .when(lambda: _what_average_is_where_it_is_read_last(f"{AN_IMPORT}{its_reader}")) \
        .then(_it_is_not(AVERAGE))


@pytest.mark.unit
@pytest.mark.parametrize("its_reader", [
    "def f():\n    average(1)\n",
    "def f(average):\n    ...\naverage(1)\n",
    "g = lambda row: average(row)\n",
    "g = [average(row) for row in rows]\n",
    "g = [average for average in average(1)]\n",
    "def f(average=average(1)): ...\n",
    "@average\ndef average(row): ...\n",
    "average = cached(average)\n",
    "average(1)\naverage = min\n",
    "class Page:\n    average = 1\n    def f(self):\n        average(1)\n",
    "class Page:\n    average(1)\n",
    "def f():\n    global average\n    average(1)\n",
    "def f(average):\n    def g():\n        global average\n        average(1)\n",
    "with open('rows'):\n    average(1)\n",
    "for row in rows:\n    average(row)\n",
    "for average in average(1): ...\n",
    "class Page:\n    average = average(1)\n",
    "class Page:\n    average: float = average(1)\n",
    "class Page:\n    @fixture(params=average(1))\n    def average(self): ...\n",
    "average: float\naverage(1)\n",
    "class Page:\n    average: float\n    total = average(1)\n"
], ids=["in-a-function", "a-parameter-elsewhere", "in-a-lambda", "in-a-comprehension",
        "what-a-comprehension-goes-over", "a-default", "a-decorator", "as-it-is-taken-over",
        "before-it-is-taken-over", "past-a-class-s-attribute", "in-a-class", "declared-global",
        "global-past-a-parameter", "under-a-with", "in-a-loop", "what-a-loop-of-its-name-goes-over",
        "a-class-s-attribute-of-its-name", "a-declared-attribute-of-its-name",
        "what-decorates-a-method-of-its-name", "only-declared-again",
        "an-attribute-only-declared"])
def test_a_name_nothing_nearer_binds_is_the_import(its_reader: str) -> None:
    Scenario() \
        .when(lambda: _what_average_is_where_it_is_read_last(f"{AN_IMPORT}{its_reader}")) \
        .then(the_answer_was((AVERAGE,)))


@pytest.mark.unit
@pytest.mark.parametrize(("source", "what_it_may_be"), [
    ("try:\n    from shop.stats import average\nexcept ImportError:\n    def average(row): ...\n"
     "average(1)\n", (AVERAGE, ITS_OWN)),
    ("average = None\nif FAST:\n    from shop.stats import average\naverage(1)\n",
     (ITS_OWN, AVERAGE)),
    ("try:\n    from fast import average\nexcept ImportError:\n    from shop.stats import average\n"
     "average(1)\n", (Imported("fast", "average"), AVERAGE)),
    (f"{AN_IMPORT}def f():\n    global average\n    average = min\naverage(1)\n",
     (AVERAGE, ITS_OWN)),
    (f"{AN_IMPORT}match ROW:\n    case [average]: ...\naverage(1)\n", (AVERAGE, ITS_OWN)),
    (f"{AN_IMPORT}for average in rows: ...\naverage(1)\n", (AVERAGE, ITS_OWN)),
    (f"{AN_IMPORT}class Page:\n    if FAST:\n        average = min\n    total = average(1)\n",
     (ITS_OWN, AVERAGE))
], ids=["a-stand-in-where-the-import-fails", "an-import-under-an-if", "either-of-two-imports",
        "taken-over-by-a-function-that-may-run", "taken-over-by-a-case-that-may-match",
        "taken-over-by-a-loop-that-may-not-run", "taken-over-in-a-class-under-an-if"])
def test_a_name_that_may_be_either_is_both(
    source: str, what_it_may_be: tuple[Imported | None, ...]
) -> None:
    # Which branch runs is not something the text says.
    Scenario() \
        .when(lambda: _what_average_is_where_it_is_read_last(source)) \
        .then(the_answer_was(what_it_may_be))


@pytest.mark.unit
def test_a_name_left_to_the_function_around_is_what_that_one_binds() -> None:
    Scenario() \
        .when(lambda: _what_average_is_where_it_is_read_last(
            f"{AN_IMPORT}def f():\n    average = min\n    def g():\n"
            "        nonlocal average\n        average(1)\n"
        )) \
        .then(the_answer_was((ITS_OWN,)))


@pytest.mark.unit
@pytest.mark.parametrize("its_definition", [
    "def f(average: average, /): ...\n",
    "def f(average: average): ...\n",
    "def f(*, average: average): ...\n",
    "def f(*average: average): ...\n",
    "def f(**average: average): ...\n",
    "def f(average) -> average: ...\n",
    "async def f(average) -> average: ...\n",
    "def f[T: average](average): ...\n",
    "def f[T = average](average): ...\n",
    "class Page[T: average]:\n    average = 1\n",
    "class Page[T = average]:\n    average = 1\n"
], ids=["a-parameter-by-place", "a-parameter", "a-parameter-by-keyword", "the-rest-by-place",
        "the-rest-by-keyword", "what-it-returns", "what-an-async-one-returns",
        "a-type-parameter-s-bound", "a-type-parameter-s-default",
        "a-class-s-type-parameter-s-bound", "a-class-s-type-parameter-s-default"])
def test_what_a_definition_says_of_its_types_is_read_outside_it(its_definition: str) -> None:
    # Each binds `average` inside, where the annotation is not read.
    Scenario() \
        .when(lambda: _what_average_is_where_it_is_read_last(f"{AN_IMPORT}{its_definition}")) \
        .then(the_answer_was((AVERAGE,)))


@pytest.mark.unit
def test_a_file_nested_deeper_than_python_calls_is_read() -> None:
    # A sum of so many terms parses, each a level deeper than the one before it.
    some_long_sum = " + ".join(["1"] * 3_000)

    Scenario() \
        .when(lambda: _what_average_is_where_it_is_read_last(
            f"{AN_IMPORT}total = average(1) + {some_long_sum}\n"
        )) \
        .then(the_answer_was((AVERAGE,)))
