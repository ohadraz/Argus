"""What a replaced Python file no longer holds.

A whole file sent with part of its code left out is one that deletes it, and valid
Python: the file it replaces is all that says so. By name where a name is gone, and
by line where a comment or a bare `...` stands in for what was there.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from code_reading.python.lost import what_it_lost

LEDGER = "src/shop/ledger.py"

A_BYTE_ORDER_MARK = "\ufeff"
# Past what the parser follows.
NESTED_TOO_DEEP = f"total = {'-' * 10_000}1\n"

LEDGER_WRITING_THE_TOTAL = (
    "def record(account, price):\n"
    "    return replace(account, total=account.total + price)\n"
)
LEDGER_WRITING_THE_MONTH_TOO = (
    "def record(account, price):\n"
    "    return replace(account, total=account.total + price, month=account.month + price)\n"
)

# A file whose every part can lose some of its lines and still be valid Python: its
# imports, a table, a class's fields and a function's body.
A_WHOLE_FILE = (
    "import logging\n"
    "from datetime import date\n"
    "\n"
    "RATES = {\n"
    '    "book": 5,\n'
    '    "food": 8,\n'
    "}\n"
    "\n"
    "\n"
    "class Sale:\n"
    "    price: int\n"
    "    day: date\n"
    "    shop: str\n"
    "\n"
    "\n"
    "def average(sales):\n"
    "    total = 0\n"
    "    for sale in sales:\n"
    "        total += sale.price\n"
    "    logging.info(total)\n"
    "    return total // len(sales)\n"
)
# How what a file lost outside any function or class is said.
SOME_OF_ITS_OWN_CODE = "some of the code outside its functions and classes"


@pytest.mark.unit
@pytest.mark.parametrize(("left_out", "gone"), [
    ("def refund(account, price):\n    return account\n", ["refund"]),
    ("class LedgerClosed(Exception):\n    pass\n", ["LedgerClosed"]),
    ("class Entry:\n    def price(self):\n        return 0\n\n"
     "    def day(self):\n        return 1\n", ["Entry"]),
    ("ROUNDING: int = 2\n", ["ROUNDING"]),
    ("OPENS, CLOSES = 9, 17\n", ["OPENS", "CLOSES"]),
    ("type Cents = int\n", ["Cents"]),
    ("try:\n    from fast import total\nexcept ImportError:\n    def total(account):\n"
     "        return 0\n", ["total"])
], ids=["function", "class", "class-with-methods", "constant", "unpacked", "type-alias",
        "defined-under-a-try"])
def test_what_a_replaced_file_no_longer_defines_is_named(left_out: str, gone: list[str]) -> None:
    # A patch is whole files. One sent with part of its code left out is valid
    # Python that deletes that part, and the file it replaces is all that says so.
    Scenario() \
        .when(
            lambda: what_it_lost(
                LEDGER,
                held=f"{LEDGER_WRITING_THE_TOTAL}\n\n{left_out}",
                sent=LEDGER_WRITING_THE_MONTH_TOO,
                is_a_test=False
            )
        ) \
        .then(the_answer_was(gone))


@pytest.mark.unit
def test_a_method_a_replaced_file_no_longer_defines_is_named_with_its_class() -> None:
    the_whole_class = (
        "class Ledger:\n"
        "    def record(self, price):\n"
        "        return price\n\n"
        "    def refund(self, price):\n"
        "        return -price\n"
    )
    the_class_without_its_refund = (
        "class Ledger:\n"
        "    def record(self, price):\n"
        "        return price + 0\n\n"
        "    # ... the rest of the class is unchanged ...\n"
    )

    Scenario() \
        .when(
            lambda: what_it_lost(
                LEDGER,
                held=the_whole_class,
                sent=the_class_without_its_refund,
                is_a_test=False
            )
        ) \
        .then(the_answer_was(["Ledger.refund"]))


@pytest.mark.unit
@pytest.mark.parametrize("elided", [
    "# ... rest of the file is unchanged ...\n",
    '"""Unchanged."""\n',
    ""
], ids=["a-comment", "a-docstring", "nothing"])
def test_a_replaced_file_sent_as_no_code_at_all_has_lost_all_it_defined(elided: str) -> None:
    Scenario() \
        .when(
            lambda: what_it_lost(
                LEDGER,
                held=LEDGER_WRITING_THE_TOTAL,
                sent=elided,
                is_a_test=False
            )
        ) \
        .then(the_answer_was(["record"]))


@pytest.mark.unit
@pytest.mark.parametrize("still_there", [
    "from shop.summary import record\n",
    "from shop.summary import record_a_sale as record\n",
    "record = print\n"
], ids=["imported-back", "imported-under-its-name", "assigned"])
def test_a_name_a_replaced_file_still_binds_is_not_gone(still_there: str) -> None:
    # What matters to a caller is that the name is there: a function moved to
    # another module and imported back is one its callers still find.
    Scenario() \
        .when(
            lambda: what_it_lost(
                LEDGER,
                held=LEDGER_WRITING_THE_TOTAL,
                sent=still_there,
                is_a_test=False
            )
        ) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_a_method_replaced_by_an_attribute_of_its_name_is_not_gone() -> None:
    Scenario() \
        .when(
            lambda: what_it_lost(
                LEDGER,
                held="class Ledger:\n"
                     "    def total(self):\n"
                     "        return sum(self.prices)\n",
                sent="class Ledger:\n"
                     "    total = property(_the_total_of)\n",
                is_a_test=False
            )
        ) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_an_import_a_module_no_longer_needs_is_not_something_it_defined() -> None:
    Scenario() \
        .when(
            lambda: what_it_lost(
                LEDGER,
                held=f"from dataclasses import replace\n\n{LEDGER_WRITING_THE_TOTAL}",
                sent=LEDGER_WRITING_THE_TOTAL,
                is_a_test=False
            )
        ) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_what_a_package_no_longer_imports_is_gone_from_it() -> None:
    # A package's own file is read for what it imports, so leaving an import out
    # breaks whoever imports it from there as leaving out a function does.
    a_package = "src/shop/__init__.py"

    Scenario() \
        .when(
            lambda: what_it_lost(
                a_package,
                held="from shop.ledger import record\nfrom shop.summary import average\n",
                sent="from shop.ledger import record\n",
                is_a_test=False
            )
        ) \
        .then(the_answer_was(["average"]))


@pytest.mark.unit
def test_a_test_file_with_as_many_tests_has_lost_none_whatever_they_are_called() -> None:
    # A renamed test is not a lost one, and a fix renames the test of the
    # behaviour it changes. Its helpers are its own business too.
    a_test_file = "tests/shop/test_ledger.py"

    Scenario() \
        .when(
            lambda: what_it_lost(
                a_test_file,
                held="def an_account():\n    ...\n\n\n"
                     "def test_a_sale_fails_on_an_empty_month():\n    ...\n",
                sent="def test_a_sale_is_recorded_in_an_empty_month():\n    ...\n",
                is_a_test=True
            )
        ) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_a_test_file_with_fewer_tests_has_lost_the_ones_no_longer_there() -> None:
    a_test_file = "tests/shop/test_ledger.py"

    Scenario() \
        .when(
            lambda: what_it_lost(
                a_test_file,
                held="def test_a_sale_is_recorded():\n    ...\n\n\n"
                     "class TestRefunds:\n"
                     "    def test_a_refund_is_recorded(self):\n        ...\n\n\n"
                     "def test_a_sale_keeps_its_day():\n    ...\n",
                sent="def test_a_sale_is_recorded():\n    ...\n\n\n"
                     "# ... the other tests are unchanged ...\n\n\n"
                     "def test_a_sale_in_an_empty_month():\n    ...\n",
                is_a_test=True
            )
        ) \
        .then(the_answer_was(["TestRefunds.test_a_refund_is_recorded",
                              "test_a_sale_keeps_its_day"]))


@pytest.mark.unit
@pytest.mark.parametrize("hollow", [
    "...", "pass", '"""Unchanged."""', '"""Unchanged."""\n        ...'
], ids=["an-ellipsis", "pass", "a-docstring", "a-docstring-and-an-ellipsis"])
def test_a_function_sent_as_its_name_alone_has_lost_its_body(hollow: str) -> None:
    # Its name is still there for whoever calls it, and what it did is not: valid
    # Python that names all the file did, and answers every call with nothing.
    the_whole_file = (
        "def record(price):\n"
        "    if price:\n"
        "        return price\n\n\n"
        "class Ledger:\n"
        "    def refund(self, price):\n"
        "        return -price\n"
    )
    the_file_with_no_bodies = (
        "def record(price):\n"
        f"        {hollow}\n\n\n"
        "class Ledger:\n"
        "    def refund(self, price):\n"
        f"        {hollow}\n"
    )

    Scenario() \
        .when(
            lambda: what_it_lost(
                LEDGER,
                held=the_whole_file,
                sent=the_file_with_no_bodies,
                is_a_test=False
            )
        ) \
        .then(the_answer_was(["record (its body)", "Ledger.refund (its body)"]))


@pytest.mark.unit
def test_a_function_whose_whole_body_is_a_call_has_a_body_to_lose() -> None:
    # A test written as one chained call is such a function, and emptied it passes.
    Scenario() \
        .when(
            lambda: what_it_lost(
                "tests/shop/test_ledger.py",
                held="def test_a_sale_is_recorded():\n"
                     "    the_ledger().given(a_sale).then(it_is_recorded)\n",
                sent="def test_a_sale_is_recorded():\n    ...\n",
                is_a_test=True
            )
        ) \
        .then(the_answer_was(["test_a_sale_is_recorded (its body)"]))


@pytest.mark.unit
def test_a_test_sent_as_its_name_alone_has_lost_its_body_whatever_the_count() -> None:
    # A test with no body passes, so an emptied one is worse than one left out -
    # and the file holds as many tests as it did.
    a_test_file = "tests/shop/test_ledger.py"
    a_test_with_a_body = "def test_a_sale_is_recorded():\n    assert record(3) == 3\n"

    Scenario() \
        .when(
            lambda: what_it_lost(
                a_test_file,
                held=f"{a_test_with_a_body}\n\n"
                     "def test_a_refund_is_recorded():\n    assert refund(3) == -3\n",
                sent=f"{a_test_with_a_body}\n\n"
                     "def test_a_refund_is_recorded():\n    ...\n",
                is_a_test=True
            )
        ) \
        .then(the_answer_was(["test_a_refund_is_recorded (its body)"]))


@pytest.mark.unit
@pytest.mark.parametrize(("whole", "sent", "gone"), [
    ("    total = 0\n    for sale in sales:\n        total += sale.price\n",
     "    # ... as before ...\n", "average (part of its body)"),
    ("    logging.info(total)\n    return total // len(sales)\n",
     "    return total // max(len(sales), 1)\n    # the rest is unchanged\n",
     "average (part of its body)"),
    ("    logging.info(total)\n    return total // len(sales)\n",
     "    # Nothing sold averages nothing.\n    return total // max(len(sales), 1)\n",
     "average (part of its body)"),
    ("    total = 0\n    for sale in sales:\n        total += sale.price\n",
     "    ...\n", "average (part of its body)"),
    ("    price: int\n    day: date\n", "    # the other fields\n", "Sale (part of its body)"),
    ('    "book": 5,\n    "food": 8,\n', "    # the rates as they are\n", SOME_OF_ITS_OWN_CODE),
    ("import logging\nfrom datetime import date\n", "# imports unchanged\n",
     SOME_OF_ITS_OWN_CODE)
], ids=["the-first-lines", "the-last-lines", "beside-the-line-that-is-fixed", "an-ellipsis",
        "a-class-s-fields", "a-table-s-entries", "the-imports"])
def test_lines_left_out_where_a_comment_or_an_ellipsis_now_stands_are_named_by_what_held_them(
        whole: str, sent: str, gone: str) -> None:
    # Every name is still there and every function still does something, so nothing
    # but the lines says what went. Found by what is missing and never by what the
    # comment says: one that says nothing of it deletes as much.
    Scenario() \
        .when(
            lambda: what_it_lost(
                LEDGER,
                held=A_WHOLE_FILE,
                sent=A_WHOLE_FILE.replace(whole, sent),
                is_a_test=False
            )
        ) \
        .then(the_answer_was([gone]))


@pytest.mark.unit
@pytest.mark.parametrize(("whole", "sent"), [
    ("    return total // len(sales)\n",
     "    # Nothing sold averages nothing.\n    return total // max(len(sales), 1)\n"),
    ("    logging.info(total)\n", ""),
    ("    total = 0\n", "    # In cents.\n    total = 0\n"),
    ("    return total // len(sales)\n",
     "    # Nothing sold averages nothing.\n    if not sales:\n        return 0\n"
     "    return total // len(sales)\n"),
    ("    logging.info(total)\n", '    logging.info("""\n# total\n...\n""")\n'),
    ("    total = 0\n    for sale in sales:\n        total += sale.price\n",
     "    prices: tuple[int, ...] = tuple(sale.price for sale in sales)\n"
     "    total = sum(prices)\n"),
    ("}\n\n\nclass Sale:\n", "}\n# What the shop sold.\nclass Sale:\n"),
    ("    total = 0\n    for sale in sales:\n        total += sale.price\n",
     "    total = sum(sale.price for sale in sales)  # in cents\n")
], ids=["a-line-for-a-line-with-a-comment", "a-plain-removal", "a-comment-added",
        "a-fix-with-a-comment", "a-string-s-own-lines", "an-ellipsis-inside-a-line",
        "a-comment-where-blank-lines-were", "fewer-lines-and-a-comment-at-the-end-of-one"])
def test_a_change_that_leaves_nothing_out_has_lost_nothing(whole: str, sent: str) -> None:
    # Each sent back costs a turn, and an ordinary fix is commented.
    Scenario() \
        .when(
            lambda: what_it_lost(
                LEDGER,
                held=A_WHOLE_FILE,
                sent=A_WHOLE_FILE.replace(whole, sent),
                is_a_test=False
            )
        ) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize(("whole", "sent", "gone"), [
    ("@cached\ndef average(sales):\n    return sum(sales) // len(sales)\n",
     "# as before\ndef average(sales):\n    return sum(sales) // len(sales)\n",
     "average (part of its body)"),
    ("def report(sales):\n"
     "    def priced(sale):\n        total = sale.price\n        return total + sale.tax\n\n"
     "    return [priced(sale) for sale in sales]\n",
     "def report(sales):\n"
     "    def priced(sale):\n        # as before\n        return sale.price + sale.tax\n\n"
     "    return [priced(sale) for sale in sales]\n",
     "report (part of its body)")
], ids=["a-decorator", "inside-a-function-of-its-own"])
def test_what_is_left_out_is_named_by_the_function_it_belongs_to(
        whole: str, sent: str, gone: str) -> None:
    Scenario() \
        .when(
            lambda: what_it_lost(
                LEDGER,
                held=whole,
                sent=sent,
                is_a_test=False
            )
        ) \
        .then(the_answer_was([gone]))


@pytest.mark.unit
def test_a_function_left_with_no_body_is_not_said_to_have_lost_part_of_it_too() -> None:
    # One loss, said once and as the larger.
    its_body = A_WHOLE_FILE[A_WHOLE_FILE.index("    total = 0\n"):]

    Scenario() \
        .when(
            lambda: what_it_lost(
                LEDGER,
                held=A_WHOLE_FILE,
                sent=A_WHOLE_FILE.replace(its_body, "    # unchanged\n    ...\n"),
                is_a_test=False
            )
        ) \
        .then(the_answer_was(["average (its body)"]))


@pytest.mark.unit
@pytest.mark.parametrize("the_same_before_and_after", [
    "class Source(Protocol):\n    def read(self) -> str: ...\n",
    "@overload\ndef total(of: int) -> int: ...\n@overload\ndef total(of: str) -> str: ...\n"
    "def total(of):\n    return of\n"
], ids=["a-port", "overloads"])
def test_a_function_that_was_a_stub_already_has_lost_nothing(
        the_same_before_and_after: str) -> None:
    # What a stub does is somewhere else, and a file defining one is whole.
    Scenario() \
        .when(
            lambda: what_it_lost(
                LEDGER,
                held=f"{the_same_before_and_after}\n\n{LEDGER_WRITING_THE_TOTAL}",
                sent=f"{the_same_before_and_after}\n\n{LEDGER_WRITING_THE_MONTH_TOO}",
                is_a_test=False
            )
        ) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize(("held", "sent"), [
    (f"{A_BYTE_ORDER_MARK}{A_WHOLE_FILE}", A_WHOLE_FILE),
    (A_WHOLE_FILE, f"{A_BYTE_ORDER_MARK}{A_WHOLE_FILE}")
], ids=["the-one-replaced", "the-one-replacing-it"])
def test_a_byte_order_mark_on_one_side_is_nothing_lost(held: str, sent: str) -> None:
    Scenario() \
        .when(lambda: what_it_lost(LEDGER, held=held, sent=sent, is_a_test=False)) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_what_a_file_under_a_byte_order_mark_lost_is_named() -> None:
    Scenario() \
        .when(
            lambda: what_it_lost(
                LEDGER,
                held=f"{A_BYTE_ORDER_MARK}{A_WHOLE_FILE}",
                sent=f"{A_BYTE_ORDER_MARK}{LEDGER_WRITING_THE_TOTAL}",
                is_a_test=False
            )
        ) \
        .then(the_answer_was(["RATES", "Sale", "average"]))


@pytest.mark.unit
@pytest.mark.parametrize(("held", "sent"), [
    ("def (account:\n", LEDGER_WRITING_THE_TOTAL),
    (LEDGER_WRITING_THE_TOTAL, "def (account:\n"),
    (LEDGER_WRITING_THE_TOTAL, NESTED_TOO_DEEP)
], ids=["the-one-replaced", "the-one-replacing-it", "one-nested-too-deep"])
def test_a_file_that_cannot_be_read_is_not_said_to_have_lost_nothing(held: str, sent: str) -> None:
    # Nobody looked, which is another answer than having looked and found nothing gone.
    Scenario() \
        .when(lambda: what_it_lost(LEDGER, held=held, sent=sent, is_a_test=False)) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_what_a_file_of_doubled_line_ends_lost_is_named() -> None:
    # What an editor leaves that ends each line for Windows twice over, and Python reads.
    a_doubled_end = "\r\r\n"
    some_functions = "def record():\n    return 1\n\n\ndef refund():\n    return 2\n"

    Scenario() \
        .when(
            lambda: what_it_lost("src/shop/ledger.py",
                                 held=some_functions.replace("\n", a_doubled_end),
                                 sent="def record():\n    return 1\n".replace("\n", a_doubled_end),
                                 is_a_test=False)
        ) \
        .then(the_answer_was(["refund"]))


@pytest.mark.unit
def test_what_a_file_of_more_branches_than_python_calls_deep_lost_is_named() -> None:
    # Each `elif` is a level deeper than the one before it, and the parser reads them all.
    some_long_choice = "if RATE == 0:\n    NAME = 'none'\n" + "".join(
        f"elif RATE == {n}:\n    NAME = '{n}'\n" for n in range(1, 1500)
    )
    the_last_branch = "else:\n    def refund():\n        return -1\n"

    Scenario() \
        .when(
            lambda: what_it_lost(
                LEDGER,
                held=f"{some_long_choice}{the_last_branch}",
                sent=some_long_choice,
                is_a_test=False
            )
        ) \
        .then(the_answer_was(["refund"]))
