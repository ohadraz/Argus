"""What the read tier answers of the code outside a patch, and of the files it
replaces.

How a file is read is its language's to say, and that package's suite holds it. Held
here is what is asked of which file - a use in every file the patch leaves alone, a
loss in every file it replaces, and which of them are tests - and what is said of a
file nobody could read.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from fix_contract import CodeOutsideThePatch, CodeUse
from read_mcp_server.outside_the_patch import code_outside_the_patch
from target_repository import PYTEST_COLLECTS, SuiteNaming

LEDGER = "src/shop/ledger.py"
SUMMARY = "src/shop/summary.py"
RECONCILIATION = "src/shop/reconciliation.py"

LEDGER_WRITING_THE_TOTAL = (
    "def record(account, price):\n"
    "    return replace(account, total=account.total + price)\n"
)
LEDGER_WRITING_THE_MONTH_TOO = (
    "def record(account, price):\n"
    "    return replace(account, total=account.total + price, month=account.month + price)\n"
)
SUMMARY_DIVIDING_THE_MONTH = (
    "def average(account, count):\n"
    "    return account.month // count\n"
)
RECONCILIATION_CHECKING_THE_MONTH = (
    "def reconcile(account):\n"
    "    if bought(account) != account.month:\n"
    "        return False\n"
    "    return True\n"
)

THE_SHOP = {
    LEDGER: LEDGER_WRITING_THE_TOTAL,
    SUMMARY: SUMMARY_DIVIDING_THE_MONTH,
    RECONCILIATION: RECONCILIATION_CHECKING_THE_MONTH
}

A_BYTE_ORDER_MARK = "\ufeff"
# Past what Python's parser follows.
NESTED_TOO_DEEP = f"total = {'-' * 10_000}1\n"

DEFINED_OUTSIDE_THE_LEDGER = {"average": [SUMMARY], "reconcile": [RECONCILIATION]}

# The shop's suite is pytest's, collected under the names pytest looks for.
PYTEST_S_NAMING = SuiteNaming(PYTEST_COLLECTS)


@pytest.mark.unit
def test_what_each_use_says_is_answered_in_the_words_of_the_contract() -> None:
    # Every field of it, and in the order of the paths and then of the lines.
    some_reader = "src/shop/reader.py"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {LEDGER: LEDGER_WRITING_THE_TOTAL,
                 SUMMARY: SUMMARY_DIVIDING_THE_MONTH,
                 some_reader: "def bought(account):\n"
                              "    return sum(account.purchases)\n"
                              "\n\n"
                              "def reader(account):\n"
                              "    if bought(account) != account.month: pass\n"
                              "\n\n"
                              "FIGURE = ACCOUNT.month\n"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[
                    CodeUse(name="month", path=some_reader, line=6, function="reader",
                            does="compares it with bought(account), where bought(account) "
                                 "returns sum(account.purchases)", set_against_a_call=True),
                    CodeUse(name="month", path=some_reader, line=9, function=None,
                            does="reads it: FIGURE = ACCOUNT.month"),
                    CodeUse(name="month", path=SUMMARY, line=2, function="average",
                            does="divides with it: account.month // count")
                ],
                defined={"average": [SUMMARY], "bought": [some_reader], "reader": [some_reader]},
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
def test_what_each_replaced_file_lost_is_answered_by_its_path() -> None:
    # One that lost nothing is not there, and a test file is held to how many tests it
    # has: its helper is its own business.
    a_test_file = "tests/shop/test_ledger.py"
    a_helper, a_test, another_test = (
        f"def {name}():\n    return 1\n\n\n"
        for name in ("an_account", "test_a_sale", "test_a_refund")
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {**THE_SHOP, a_test_file: f"{a_helper}{a_test}{another_test}"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO,
                 SUMMARY: "# as before\n",
                 a_test_file: a_test},
                PYTEST_S_NAMING
            ).gone
        ) \
        .then(the_answer_was({SUMMARY: ["average"], a_test_file: ["test_a_refund"]}))


@pytest.mark.unit
def test_a_replaced_file_that_opens_with_a_byte_order_mark_is_compared() -> None:
    # It is Python all the same, so what it lost is said and nobody is told it was not
    # looked at.
    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {LEDGER: f"{A_BYTE_ORDER_MARK}{LEDGER_WRITING_THE_TOTAL}"},
                {LEDGER: "# as before\n"},
                PYTEST_S_NAMING
            )
        ) \
        .then(the_answer_was(CodeOutsideThePatch(uses=[], defined={}, gone={LEDGER: ["record"]},
                                                 unread=[])))


@pytest.mark.unit
def test_a_file_outside_the_patch_that_cannot_be_read_defines_nothing() -> None:
    # It says nothing anybody could be wrong about, and the files beside it are read.
    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {**THE_SHOP, "src/shop/broken.py": "def (account:\n",
                 "src/shop/deep.py": NESTED_TOO_DEEP, "README.md": "def readme(): ...\n"},
                {LEDGER: LEDGER_WRITING_THE_TOTAL},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(uses=[], defined=DEFINED_OUTSIDE_THE_LEDGER,
                                               gone={}, unread=[]))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("the_naming", "used"), [
    (PYTEST_S_NAMING, []),
    (SuiteNaming(("check_*.py",)), ["month", "month"])
], ids=["a-test-by-pytest-s-names", "no-test-by-another-suite-s"])
def test_which_file_is_a_test_is_what_the_suite_says_its_files_are_named(
    the_naming: SuiteNaming, used: list[str]
) -> None:
    # The same change to the same file. A test's keywords build its fixtures; in a
    # repository whose suite is collected under another name it is no test, so what it
    # writes is a field.
    some_accounts = "src/shop/accounts.py"
    some_file = "tests/shop/test_ledger.py"

    Scenario() \
        .when(
            lambda: [use.name for use in code_outside_the_patch(
                {**THE_SHOP,
                 some_accounts: "class Account:\n    pass\n",
                 some_file: "def an_account():\n    return Account(owner='a')\n"},
                {some_file: "def an_account():\n    return Account(owner='a', month=0)\n"},
                the_naming
            ).uses]
        ) \
        .then(the_answer_was(used))


@pytest.mark.unit
def test_every_name_defined_outside_the_patch_is_listed_with_every_file_defining_it() -> None:
    # A name two files define is two pieces of code, and a sentence naming it
    # speaks of both.
    some_admin_summary = "src/admin/summary.py"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {**THE_SHOP, some_admin_summary: "class Summary:\n    def average(self):\n"
                                                 "        return 0\n"},
                {LEDGER: LEDGER_WRITING_THE_TOTAL},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[],
                defined={"Summary": [some_admin_summary],
                         "average": [some_admin_summary, SUMMARY],
                         "reconcile": [RECONCILIATION]},
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
def test_a_patch_to_files_no_language_reads_changes_nothing_the_code_uses() -> None:
    Scenario() \
        .when(
            lambda: code_outside_the_patch(THE_SHOP, {"deploy/scrape.yaml": "port: metrics\n"},
                                           PYTEST_S_NAMING)
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[],
                defined={"record": [LEDGER], **DEFINED_OUTSIDE_THE_LEDGER},
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("path", "before", "after"), [
    ("src/shop/refunds.py", None, "def refund(account):\n    ...\n"),
    ("deploy/scrape.yaml", "port: metrics\npath: /metrics\n", "port: metrics\n"),
    (LEDGER, "def (account:\n", LEDGER_WRITING_THE_TOTAL)
], ids=["a-new-file", "not-python", "replacing-what-does-not-parse"])
def test_a_file_there_is_nothing_to_compare_with_has_lost_nothing(
        path: str, before: str | None, after: str) -> None:
    source = {path: before} if before is not None else {}

    Scenario() \
        .when(
            lambda: code_outside_the_patch(source, {path: after}, PYTEST_S_NAMING).gone
        ) \
        .then(the_answer_was({}))


@pytest.mark.unit
def test_a_replaced_file_that_is_not_python_is_named_as_not_compared_and_a_new_one_is_not() -> None:
    # Sent cut in half, it is answered as one that lost nothing, and nobody is told that
    # nobody looked. A file the patch adds has nothing to lose.
    a_configuration, a_new_one = "deploy/scrape.yaml", "deploy/alerts.yaml"
    some_lines = "port: metrics\npath: /metrics\n"
    some_of_them = "port: metrics\n"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {**THE_SHOP, a_configuration: some_lines},
                {a_configuration: some_of_them, a_new_one: some_lines},
                PYTEST_S_NAMING
            ).unread
        ) \
        .then(the_answer_was([a_configuration]))


@pytest.mark.unit
@pytest.mark.parametrize(("before", "after"), [
    ("def (account:\n", LEDGER_WRITING_THE_TOTAL),
    (LEDGER_WRITING_THE_TOTAL, "def (account:\n"),
    (LEDGER_WRITING_THE_TOTAL, NESTED_TOO_DEEP)
], ids=["the-one-replaced", "the-one-replacing-it", "nested-too-deep"])
def test_a_python_file_that_does_not_parse_is_named_as_not_compared(before: str,
                                                                    after: str) -> None:
    Scenario() \
        .when(
            lambda: code_outside_the_patch({LEDGER: before}, {LEDGER: after},
                                           PYTEST_S_NAMING).unread
        ) \
        .then(the_answer_was([LEDGER]))


@pytest.mark.unit
def test_a_replaced_python_file_that_lost_something_is_compared() -> None:
    # The two are said apart: what it lost is there, and it is not among the unread.
    Scenario() \
        .when(
            lambda: code_outside_the_patch({LEDGER: SUMMARY_DIVIDING_THE_MONTH},
                                           {LEDGER: LEDGER_WRITING_THE_TOTAL},
                                           PYTEST_S_NAMING).unread
        ) \
        .then(the_answer_was([]))
