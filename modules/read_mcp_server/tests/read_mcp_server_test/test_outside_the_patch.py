"""How the code outside a patch uses what the patch changes, said by the syntax
tree rather than by a model.

Code-Fix said of the code it did not change that every reader of a stored figure
trusts it, and one of those readers compares the figure with the purchases to
catch it being wrong. What each line outside the patch does with what the patch
changes is a fact the tree holds, so the tree says it: the fields the patch's
changed functions now write, every read of them outside the patch, every call of
a function whose definition the patch changes - and every name defined outside
the patch's files, which is how a sentence about code outside it is recognised.

And what a replaced file no longer defines, since a whole file sent with part of
its code left out is one that deletes it.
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
PAGE = "src/shop/page.py"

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

DONT_CARE_DEFINED = {"average": [SUMMARY], "reconcile": [RECONCILIATION]}

# The shop's suite is pytest's, collected under the names pytest looks for.
PYTEST_S_NAMING = SuiteNaming(PYTEST_COLLECTS)


@pytest.mark.unit
def test_every_read_outside_the_patch_of_a_field_it_now_writes_says_what_its_line_does() -> None:
    # The reconciliation reads the figure to check it, which is not what the
    # summary does with it - and the patch's own read of it is the patch's.
    Scenario() \
        .when(
            lambda: code_outside_the_patch(THE_SHOP, {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                                           PYTEST_S_NAMING)
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[
                    CodeUse(name="month", path=RECONCILIATION, line=2, function="reconcile",
                            does="compares it with bought(account)"),
                    CodeUse(name="month", path=SUMMARY, line=2, function="average",
                            does="divides with it: account.month // count")
                ],
                defined=DONT_CARE_DEFINED,
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
def test_a_field_the_patch_now_sets_by_assignment_is_one_it_writes() -> None:
    some_ledger_setting_the_month = (
        "def record(account, price):\n"
        "    account.total = account.total + price\n"
        "    account.month = account.month + price\n"
    )
    some_ledger_setting_the_total = (
        "def record(account, price):\n"
        "    account.total = account.total + price\n"
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch({**THE_SHOP, LEDGER: some_ledger_setting_the_total},
                                           {LEDGER: some_ledger_setting_the_month},
                                           PYTEST_S_NAMING)
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[
                    CodeUse(name="month", path=RECONCILIATION, line=2, function="reconcile",
                            does="compares it with bought(account)"),
                    CodeUse(name="month", path=SUMMARY, line=2, function="average",
                            does="divides with it: account.month // count")
                ],
                defined=DONT_CARE_DEFINED,
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
def test_a_field_now_added_to_where_it_was_set_is_one_the_patch_writes() -> None:
    setting_the_month = "def record(account, price):\n    account.month = price\n"
    adding_to_the_month = "def record(account, price):\n    account.month += price\n"

    Scenario() \
        .when(
            lambda: [use.path for use in code_outside_the_patch(
                {**THE_SHOP, LEDGER: setting_the_month}, {LEDGER: adding_to_the_month},
                PYTEST_S_NAMING).uses]
        ) \
        .then(the_answer_was([RECONCILIATION, SUMMARY]))


@pytest.mark.unit
def test_a_field_the_patch_writes_as_it_did_before_is_not_one_it_changes() -> None:
    some_ledger_writing_the_total_unchanged_in_a_reworded_function = (
        "def record(account, price):\n"
        "    log(price)\n"
        "    return replace(account, total=account.total + price)\n"
    )
    some_summary_reading_the_total = (
        "def average(account, count):\n"
        "    return account.total // count\n"
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {**THE_SHOP, SUMMARY: some_summary_reading_the_total},
                {LEDGER: some_ledger_writing_the_total_unchanged_in_a_reworded_function},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(uses=[], defined=DONT_CARE_DEFINED, gone={},
                                               unread=[]))
        )


@pytest.mark.unit
def test_a_field_written_through_a_local_is_written_as_the_locals_value() -> None:
    # The shop's fix moved the purchases into a local to sum them, and every
    # read of the purchases in the shop came back as a use of a field it
    # changed.
    some_ledger_writing_the_total_through_a_local = (
        "def record(account, price):\n"
        "    total = account.total + price\n"
        "    return replace(account, total=total, month=account.month + price)\n"
    )
    some_summary_reading_the_total = (
        "def average(account, count):\n"
        "    return account.total // count\n"
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {**THE_SHOP, SUMMARY: some_summary_reading_the_total},
                {LEDGER: some_ledger_writing_the_total_through_a_local},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[
                    CodeUse(name="month", path=RECONCILIATION, line=2, function="reconcile",
                            does="compares it with bought(account)")
                ],
                defined=DONT_CARE_DEFINED,
                gone={},
                unread=[]
            ))
        )


# A function writing the total through a local, in each way a local is given more
# than one plain value, with `{}` where a fix changes what the local comes to.
THE_TOTAL_THROUGH_A_LOCAL = [
    pytest.param("def record(account, prices):\n"
                 "    total: int = account.total + sum(prices){}\n"
                 "    return replace(account, total=total)\n",
                 id="typed"),
    pytest.param("def record(account, prices):\n"
                 "    total = account.total\n"
                 "    for price in prices:\n"
                 "        total += price{}\n"
                 "    return replace(account, total=total)\n",
                 id="added-to-in-a-loop"),
    pytest.param("def record(account, prices):\n"
                 "    if prices:\n"
                 "        total = account.total + sum(prices){}\n"
                 "    else:\n"
                 "        total = account.total\n"
                 "    return replace(account, total=total)\n",
                 id="set-on-two-branches"),
    pytest.param("def record(account, prices):\n"
                 "    total = account.total + sum(prices){}\n"
                 "    account.total = total\n"
                 "    return account\n",
                 id="set-once-and-assigned-to-the-field"),
    pytest.param("def record(account, prices):\n"
                 "    total = account.total\n"
                 "    for price in prices:\n"
                 "        total += price{}\n"
                 "    account.total = total\n"
                 "    return account\n",
                 id="added-to-in-a-loop-and-assigned-to-the-field")
]


@pytest.mark.unit
@pytest.mark.parametrize("some_ledger", THE_TOTAL_THROUGH_A_LOCAL)
def test_a_field_written_through_a_local_is_changed_where_what_the_local_is_given_is(
        some_ledger: str) -> None:
    some_summary_reading_the_total = (
        "def average(account, count):\n"
        "    return account.total // count\n"
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {LEDGER: some_ledger.format(""), SUMMARY: some_summary_reading_the_total},
                {LEDGER: some_ledger.format(" - account.refunded")},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[
                    CodeUse(name="total", path=SUMMARY, line=2, function="average",
                            does="divides with it: account.total // count")
                ],
                defined={"average": [SUMMARY]},
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
@pytest.mark.parametrize("some_ledger", THE_TOTAL_THROUGH_A_LOCAL)
def test_a_field_written_through_a_local_given_what_it_was_is_not_one_the_patch_changes(
        some_ledger: str) -> None:
    some_ledger_as_it_was = some_ledger.format("")
    some_ledger_only_logging_more = some_ledger_as_it_was.replace(
        "    return ", "    log(total)\n    return ")
    some_summary_reading_the_total = (
        "def average(account, count):\n"
        "    return account.total // count\n"
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {LEDGER: some_ledger_as_it_was, SUMMARY: some_summary_reading_the_total},
                {LEDGER: some_ledger_only_logging_more},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(uses=[], defined={"average": [SUMMARY]},
                                               gone={},
                                               unread=[]))
        )


@pytest.mark.unit
def test_a_field_assigned_a_local_is_written_as_the_locals_value() -> None:
    some_ledger_assigning_the_total = (
        "def record(account, price):\n"
        "    account.total = account.total + price\n"
        "    return account\n"
    )
    some_ledger_assigning_it_through_a_local = (
        "def record(account, price):\n"
        "    total = account.total + price\n"
        "    account.total = total\n"
        "    return account\n"
    )
    some_summary_reading_the_total = (
        "def average(account, count):\n"
        "    return account.total // count\n"
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {LEDGER: some_ledger_assigning_the_total,
                 SUMMARY: some_summary_reading_the_total},
                {LEDGER: some_ledger_assigning_it_through_a_local},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(uses=[], defined={"average": [SUMMARY]},
                                               gone={},
                                               unread=[]))
        )


@pytest.mark.unit
def test_a_function_the_patch_adds_changes_nothing_the_code_outside_it_uses() -> None:
    # Nothing outside the patch was written against a function that did not
    # exist. A test builds its fixtures by keyword, and every one of those read
    # as a field the patch writes buried the rows that mattered on the shop.
    some_ledger_with_a_function_added = LEDGER_WRITING_THE_TOTAL + (
        "\n\ndef reset(account):\n"
        "    return replace(account, month=0)\n"
    )
    some_test_the_patch_adds = (
        "def test_record():\n"
        "    record(Account(month=3), 1)\n"
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                THE_SHOP,
                {LEDGER: some_ledger_with_a_function_added,
                 "tests/shop/test_ledger.py": some_test_the_patch_adds},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(uses=[], defined=DONT_CARE_DEFINED, gone={},
                                               unread=[]))
        )


@pytest.mark.unit
def test_every_call_outside_the_patch_of_a_function_whose_definition_it_changes_is_listed() -> None:
    some_guarded_summary = (
        "def average(account, count):\n"
        "    return account.month // count if count else 0\n"
    )
    some_page_calling_the_summary = (
        "from shop.summary import average\n"
        "\n"
        "\n"
        "def render(account):\n"
        "    figure = average(account, 3)\n"
        "    return figure\n"
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch({**THE_SHOP, PAGE: some_page_calling_the_summary},
                                           {SUMMARY: some_guarded_summary},
                                           PYTEST_S_NAMING)
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[
                    CodeUse(name="average", path=PAGE, line=5, function="render",
                            does="calls it: figure = average(account, 3)")
                ],
                defined={"record": [LEDGER], "reconcile": [RECONCILIATION],
                         "render": [PAGE]},
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
@pytest.mark.parametrize("some_page", [
    "def average(account, count):\n"
    "    return 0\n"
    "\n"
    "\n"
    "def render(account):\n"
    "    return average(account, 3)\n",
    "from shop.other import average\n"
    "\n"
    "\n"
    "def render(account):\n"
    "    return average(account, 3)\n"
], ids=["its-own", "imported-from-elsewhere"])
def test_a_bare_call_of_a_name_not_imported_from_the_changed_module_is_not_a_call_of_it(
        some_page: str) -> None:
    # Two recorded walks listed a test file's own helper, named as the helper the
    # patch changed in another test file, as a call of the changed one - three
    # rows each. A bare name is the changed function only where its file
    # imported it from the module that defines it.
    some_guarded_summary = (
        "def average(account, count):\n"
        "    return account.month // count if count else 0\n"
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch({**THE_SHOP, PAGE: some_page},
                                           {SUMMARY: some_guarded_summary},
                                           PYTEST_S_NAMING).uses
        ) \
        .then(
            the_answer_was([])
        )


@pytest.mark.unit
def test_a_changed_function_in_a_test_file_writes_no_field() -> None:
    # A test the patch changes builds its fixtures by keyword, as a test it adds
    # does - read as fields the patch writes, its fixture keywords listed every
    # read of the same names across the service as code the fix affects.
    some_accounts = "src/shop/accounts.py"
    some_test = "tests/shop/test_ledger.py"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {**THE_SHOP,
                 some_accounts: "class Account:\n    pass\n",
                 some_test: "def an_account():\n    return Account(owner='a')\n"},
                {some_test: "def an_account():\n    return Account(owner='a', month=0)\n"},
                PYTEST_S_NAMING
            ).uses
        ) \
        .then(
            the_answer_was([])
        )


@pytest.mark.unit
def test_which_file_is_a_test_is_what_the_suite_says_its_files_are_named() -> None:
    # The same change to the same file, in a repository whose suite is collected
    # under another name: there it is no test, so what it writes is a field.
    some_accounts = "src/shop/accounts.py"
    some_file = "tests/shop/test_ledger.py"
    another_naming = SuiteNaming(("check_*.py",))

    Scenario() \
        .when(
            lambda: [use.name for use in code_outside_the_patch(
                {**THE_SHOP,
                 some_accounts: "class Account:\n    pass\n",
                 some_file: "def an_account():\n    return Account(owner='a')\n"},
                {some_file: "def an_account():\n    return Account(owner='a', month=0)\n"},
                another_naming
            ).uses]
        ) \
        .then(
            the_answer_was(["month", "month"])
        )


@pytest.mark.unit
def test_a_field_the_services_change_writes_is_listed_beside_a_changed_test_writing_it() -> None:
    # The half of the rule above that must not move: a patch fixes a source file
    # and its test together, and what the source now writes is read across the
    # service whatever the test writes.
    some_accounts = "src/shop/accounts.py"
    some_test = "tests/shop/test_ledger.py"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {**THE_SHOP,
                 some_accounts: "class Account:\n    pass\n",
                 some_test: "def an_account():\n    return Account(owner='a')\n"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO,
                 some_test: "def an_account():\n    return Account(owner='a', month=0)\n"},
                PYTEST_S_NAMING
            ).uses
        ) \
        .then(
            the_answer_was([
                CodeUse(name="month", path=RECONCILIATION, line=2, function="reconcile",
                        does="compares it with bought(account)"),
                CodeUse(name="month", path=SUMMARY, line=2, function="average",
                        does="divides with it: account.month // count")
            ])
        )


@pytest.mark.unit
def test_a_changed_function_writes_what_the_functions_of_its_file_it_calls_write() -> None:
    # Two of six rewrites made the changed function hand the sale to another in
    # its file, and with nothing written by the changed function itself the
    # rows came out at none.
    some_ledger_writing_both = (
        "def record_both(account, price):\n"
        "    return replace(account, total=account.total + price, month=account.month + price)\n"
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {**THE_SHOP, LEDGER: some_ledger_writing_both + "\n\n" + LEDGER_WRITING_THE_TOTAL},
                {LEDGER: some_ledger_writing_both + (
                    "\n\ndef record(account, price):\n"
                    "    return record_both(account, price)\n"
                )},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[
                    CodeUse(name="month", path=RECONCILIATION, line=2, function="reconcile",
                            does="compares it with bought(account)"),
                    CodeUse(name="month", path=SUMMARY, line=2, function="average",
                            does="divides with it: account.month // count")
                ],
                defined=DONT_CARE_DEFINED,
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
def test_a_changed_function_writes_what_a_chain_of_functions_of_its_file_writes() -> None:
    # Handed on twice is handed on all the same: the field is written two calls
    # down rather than one.
    some_ledger_handing_the_sale_on_twice = (
        "def record_both(account, price):\n"
        "    return replace(account, total=account.total + price, month=account.month + price)\n"
        "\n\n"
        "def apply(account, price):\n"
        "    return record_both(account, price)\n"
        "\n\n"
        "def record(account, price):\n"
        "    return apply(account, price)\n"
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch(THE_SHOP,
                                           {LEDGER: some_ledger_handing_the_sale_on_twice},
                                           PYTEST_S_NAMING)
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[
                    CodeUse(name="month", path=RECONCILIATION, line=2, function="reconcile",
                            does="compares it with bought(account)"),
                    CodeUse(name="month", path=SUMMARY, line=2, function="average",
                            does="divides with it: account.month // count")
                ],
                defined=DONT_CARE_DEFINED,
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
def test_a_field_a_function_wrote_through_another_before_is_written_as_it_was() -> None:
    # What the function wrote before is read the way what it writes now is. A
    # fix that stopped handing the sale on and wrote the same fields itself
    # changed nothing about them.
    some_ledger_writing_both = (
        "def record_both(account, price):\n"
        "    return replace(account, total=account.total + price, month=account.month + price)\n"
    )
    some_ledger_handing_the_sale_on = some_ledger_writing_both + (
        "\n\ndef record(account, price):\n"
        "    return record_both(account, price)\n"
    )
    some_ledger_writing_both_itself = some_ledger_writing_both + (
        "\n\ndef record(account, price):\n"
        "    log(price)\n"
        "    return replace(account, total=account.total + price, month=account.month + price)\n"
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch({**THE_SHOP, LEDGER: some_ledger_handing_the_sale_on},
                                           {LEDGER: some_ledger_writing_both_itself},
                                           PYTEST_S_NAMING)
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(uses=[], defined=DONT_CARE_DEFINED, gone={},
                                               unread=[]))
        )


@pytest.mark.unit
def test_a_keyword_passed_to_a_call_that_builds_nothing_is_no_field() -> None:
    # `key=` to `sorted` is not a field of anything, and read as one every
    # `.key` in the service would be a row.
    some_reader = "src/shop/reader.py"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {**THE_SHOP, some_reader: "def first(entry):\n    return entry.key\n"},
                {LEDGER: "def record(account, price):\n"
                         "    ordered = sorted(account.items, key=len)\n"
                         "    return replace(account, total=account.total + price)\n"},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[], defined={**DONT_CARE_DEFINED, "first": [some_reader]}, gone={}, unread=[]
            ))
        )


@pytest.mark.unit
def test_a_keyword_passed_to_a_class_the_source_defines_is_a_field() -> None:
    some_accounts = "src/shop/accounts.py"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {**THE_SHOP,
                 LEDGER: "def open_account(owner):\n    return Account(owner=owner)\n",
                 some_accounts: "class Account:\n    pass\n"},
                {LEDGER: "def open_account(owner):\n    return Account(owner=owner, month=0)\n"},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[
                    CodeUse(name="month", path=RECONCILIATION, line=2, function="reconcile",
                            does="compares it with bought(account)"),
                    CodeUse(name="month", path=SUMMARY, line=2, function="average",
                            does="divides with it: account.month // count")
                ],
                defined={**DONT_CARE_DEFINED, "Account": [some_accounts]},
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
def test_a_method_of_a_changed_functions_name_is_not_that_function() -> None:
    # `cache.average(...)` calls whatever the cache's `average` is; the changed
    # one is a function of a module, called by its name or through its module.
    some_guarded_summary = (
        "def average(account, count):\n"
        "    return account.month // count if count else 0\n"
    )
    some_page_calling_a_cache = (
        "def render(account, cache):\n"
        "    return cache.average(account)\n"
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch({**THE_SHOP, PAGE: some_page_calling_a_cache},
                                           {SUMMARY: some_guarded_summary},
                                           PYTEST_S_NAMING)
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[],
                defined={"record": [LEDGER], "reconcile": [RECONCILIATION],
                         "render": [PAGE]},
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
@pytest.mark.parametrize("some_import", [
    "from shop import summary", "import summary", "import shop.summary as summary"
], ids=["from-its-package", "by-its-own-name", "by-its-dotted-name"])
def test_a_changed_function_called_through_its_module_is_called(some_import: str) -> None:
    some_guarded_summary = (
        "def average(account, count):\n"
        "    return account.month // count if count else 0\n"
    )
    some_page_calling_through_the_module = (
        f"{some_import}\n"
        "\n"
        "\n"
        "def render(account):\n"
        "    return summary.average(account, 3)\n"
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {**THE_SHOP, PAGE: some_page_calling_through_the_module},
                {SUMMARY: some_guarded_summary},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[CodeUse(name="average", path=PAGE, line=5, function="render",
                              does="calls it: return summary.average(account, 3)")],
                defined={"record": [LEDGER], "reconcile": [RECONCILIATION],
                         "render": [PAGE]},
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
def test_a_changed_method_called_through_an_object_is_called() -> None:
    some_summary_before = (
        "class Summary:\n"
        "    def average(self, account):\n"
        "        return 0\n"
    )
    some_summary_after = (
        "class Summary:\n"
        "    def average(self, account):\n"
        "        return account.month\n"
    )
    some_page_calling_the_method = (
        "def render(account, summary):\n"
        "    return summary.average(account)\n"
    )

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {**THE_SHOP, SUMMARY: some_summary_before, PAGE: some_page_calling_the_method},
                {SUMMARY: some_summary_after},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[CodeUse(name="average", path=PAGE, line=2, function="render",
                              does="calls it: return summary.average(account)")],
                defined={"record": [LEDGER], "reconcile": [RECONCILIATION],
                         "render": [PAGE]},
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("statement", "does"), [
    ("return account.month // 3", "divides with it: account.month // 3"),
    ("return account.month + 3", "adds with it: account.month + 3"),
    ("return account.month - 3", "subtracts with it: account.month - 3"),
    ("return account.month * 3", "multiplies with it: account.month * 3"),
    ("return account.month", "returns it"),
    ("if bought(account) != account.month: pass", "compares it with bought(account)"),
    ("if account.month > limit: pass", "compares it with limit"),
    ("show(account.month)", "passes it to show"),
    ("show(figure=account.month)", "passes it to show as figure"),
    ("account.month = 0", "sets it: account.month = 0"),
    ("figure = account.month", "reads it: figure = account.month")
], ids=["divides", "adds", "subtracts", "multiplies", "returns", "compares",
        "compares-on-the-left", "passes", "passes-by-keyword", "sets", "reads"])
def test_what_a_line_does_with_a_field_is_said_by_the_kind_of_expression_it_sits_in(
        statement: str, does: str) -> None:
    some_reader = "src/shop/reader.py"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {LEDGER: LEDGER_WRITING_THE_TOTAL,
                 some_reader: f"def reader(account, limit):\n    {statement}\n"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[CodeUse(name="month", path=some_reader, line=2, function="reader",
                              does=does)],
                defined={"reader": [some_reader]},
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("statement", "does"), [
    ("if bought(account) != account.month: pass",
     "compares it with bought(account), where bought(account) returns sum(account.purchases)"),
    ("return bought(account) - account.month",
     "subtracts with it: bought(account) - account.month, where bought(account) returns "
     "sum(account.purchases)")
], ids=["compares", "subtracts"])
def test_a_field_set_against_a_one_line_function_of_its_file_says_what_that_returns(
        statement: str, does: str) -> None:
    # The write-up counted the reconciliation among the readers that take the
    # stored figure as the month's, from a row that said only that it compares
    # the figure with a call. What the call returns is the purchases added up
    # again, and a function that is one return says that in the tree.
    some_reader = "src/shop/reader.py"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {LEDGER: LEDGER_WRITING_THE_TOTAL,
                 some_reader: "def bought(account):\n"
                              "    return sum(account.purchases)\n"
                              "\n\n"
                              f"def reader(account):\n    {statement}\n"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[CodeUse(name="month", path=some_reader, line=6, function="reader",
                              does=does, set_against_a_call=True)],
                defined={"bought": [some_reader], "reader": [some_reader]},
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
def test_what_a_function_returns_is_quoted_as_its_source_spells_it_on_one_line() -> None:
    # A lone generator argument came back from the tree in two pairs of
    # brackets where the source has one.
    some_reader = "src/shop/reader.py"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {LEDGER: LEDGER_WRITING_THE_TOTAL,
                 some_reader: "def bought(account):\n"
                              "    return sum(\n"
                              "        purchase.price\n"
                              "        for purchase in account.purchases\n"
                              "    )\n"
                              "\n\n"
                              "def reader(account):\n"
                              "    if bought(account) != account.month: pass\n"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[CodeUse(name="month", path=some_reader, line=9, function="reader",
                              does="compares it with bought(account), where bought(account) "
                                   "returns sum(purchase.price for purchase in "
                                   "account.purchases)", set_against_a_call=True)],
                defined={"bought": [some_reader], "reader": [some_reader]},
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
def test_a_field_divided_by_a_one_line_function_of_its_file_is_not_set_against_it() -> None:
    # Dividing by what a function returns uses the figure: only comparing it
    # with what the function returns, or subtracting one from the other,
    # checks it.
    some_reader = "src/shop/reader.py"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {LEDGER: LEDGER_WRITING_THE_TOTAL,
                 some_reader: "def bought(account):\n"
                              "    return len(account.purchases)\n"
                              "\n\n"
                              "def reader(account):\n"
                              "    return account.month // bought(account)\n"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[CodeUse(name="month", path=some_reader, line=6, function="reader",
                              does="divides with it: account.month // bought(account), where "
                                   "bought(account) returns len(account.purchases)")],
                defined={"bought": [some_reader], "reader": [some_reader]},
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
def test_a_field_set_against_a_function_of_more_than_a_return_says_only_the_call() -> None:
    # A body of several statements is no one expression the row could quote.
    some_reader = "src/shop/reader.py"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {LEDGER: LEDGER_WRITING_THE_TOTAL,
                 some_reader: "def bought(account):\n"
                              "    log(account)\n"
                              "    return sum(account.purchases)\n"
                              "\n\n"
                              "def reader(account):\n"
                              "    if bought(account) != account.month: pass\n"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[CodeUse(name="month", path=some_reader, line=7, function="reader",
                              does="compares it with bought(account)")],
                defined={"bought": [some_reader], "reader": [some_reader]},
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
def test_a_read_outside_any_function_has_no_function_to_name() -> None:
    some_module = "src/shop/constants.py"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {LEDGER: LEDGER_WRITING_THE_TOTAL, some_module: "FIGURE = ACCOUNT.month\n"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                PYTEST_S_NAMING
            )
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[CodeUse(name="month", path=some_module, line=1, function=None,
                              does="reads it: FIGURE = ACCOUNT.month")],
                defined={},
                gone={},
                unread=[]
            ))
        )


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
def test_a_file_that_does_not_parse_is_passed_over() -> None:
    # A file the tree cannot read says nothing it could be wrong about.
    Scenario() \
        .when(
            lambda: code_outside_the_patch({**THE_SHOP, "src/shop/broken.py": "def (account:\n"},
                                           {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                                           PYTEST_S_NAMING)
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[
                    CodeUse(name="month", path=RECONCILIATION, line=2, function="reconcile",
                            does="compares it with bought(account)"),
                    CodeUse(name="month", path=SUMMARY, line=2, function="average",
                            does="divides with it: account.month // count")
                ],
                defined=DONT_CARE_DEFINED,
                gone={},
                unread=[]
            ))
        )


@pytest.mark.unit
def test_a_patch_to_files_that_are_not_python_changes_nothing_the_tree_can_follow() -> None:
    Scenario() \
        .when(
            lambda: code_outside_the_patch(THE_SHOP, {"deploy/scrape.yaml": "port: metrics\n"},
                                           PYTEST_S_NAMING)
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[],
                defined={"record": [LEDGER], **DONT_CARE_DEFINED},
                gone={},
                unread=[]
            ))
        )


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
            lambda: code_outside_the_patch(
                {LEDGER: f"{LEDGER_WRITING_THE_TOTAL}\n\n{left_out}"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                PYTEST_S_NAMING
            ).gone
        ) \
        .then(the_answer_was({LEDGER: gone}))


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
            lambda: code_outside_the_patch({LEDGER: the_whole_class},
                                           {LEDGER: the_class_without_its_refund},
                                           PYTEST_S_NAMING).gone
        ) \
        .then(the_answer_was({LEDGER: ["Ledger.refund"]}))


@pytest.mark.unit
@pytest.mark.parametrize("elided", [
    "# ... rest of the file is unchanged ...\n",
    '"""Unchanged."""\n',
    ""
], ids=["a-comment", "a-docstring", "nothing"])
def test_a_replaced_file_sent_as_no_code_at_all_has_lost_all_it_defined(elided: str) -> None:
    Scenario() \
        .when(
            lambda: code_outside_the_patch(THE_SHOP, {LEDGER: elided}, PYTEST_S_NAMING).gone
        ) \
        .then(the_answer_was({LEDGER: ["record"]}))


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
            lambda: code_outside_the_patch(THE_SHOP, {LEDGER: still_there}, PYTEST_S_NAMING).gone
        ) \
        .then(the_answer_was({}))


@pytest.mark.unit
def test_an_import_a_module_no_longer_needs_is_not_something_it_defined() -> None:
    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {LEDGER: f"from dataclasses import replace\n\n{LEDGER_WRITING_THE_TOTAL}"},
                {LEDGER: LEDGER_WRITING_THE_TOTAL},
                PYTEST_S_NAMING
            ).gone
        ) \
        .then(the_answer_was({}))


@pytest.mark.unit
def test_what_a_package_no_longer_imports_is_gone_from_it() -> None:
    # A package's own file is read for what it imports, so leaving an import out
    # breaks whoever imports it from there as leaving out a function does.
    a_package = "src/shop/__init__.py"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {a_package: "from shop.ledger import record\nfrom shop.summary import average\n"},
                {a_package: "from shop.ledger import record\n"},
                PYTEST_S_NAMING
            ).gone
        ) \
        .then(the_answer_was({a_package: ["average"]}))


@pytest.mark.unit
def test_a_test_file_with_as_many_tests_has_lost_none_whatever_they_are_called() -> None:
    # A renamed test is not a lost one, and a fix renames the test of the
    # behaviour it changes. Its helpers are its own business too.
    a_test_file = "tests/shop/test_ledger.py"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {a_test_file: "def an_account():\n    ...\n\n\n"
                              "def test_a_sale_fails_on_an_empty_month():\n    ...\n"},
                {a_test_file: "def test_a_sale_is_recorded_in_an_empty_month():\n    ...\n"},
                PYTEST_S_NAMING
            ).gone
        ) \
        .then(the_answer_was({}))


@pytest.mark.unit
def test_a_test_file_with_fewer_tests_has_lost_the_ones_no_longer_there() -> None:
    a_test_file = "tests/shop/test_ledger.py"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {a_test_file: "def test_a_sale_is_recorded():\n    ...\n\n\n"
                              "class TestRefunds:\n"
                              "    def test_a_refund_is_recorded(self):\n        ...\n\n\n"
                              "def test_a_sale_keeps_its_day():\n    ...\n"},
                {a_test_file: "def test_a_sale_is_recorded():\n    ...\n\n\n"
                              "# ... the other tests are unchanged ...\n\n\n"
                              "def test_a_sale_in_an_empty_month():\n    ...\n"},
                PYTEST_S_NAMING
            ).gone
        ) \
        .then(the_answer_was({
            a_test_file: ["TestRefunds.test_a_refund_is_recorded", "test_a_sale_keeps_its_day"]
        }))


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
            lambda: code_outside_the_patch({LEDGER: the_whole_file},
                                           {LEDGER: the_file_with_no_bodies},
                                           PYTEST_S_NAMING).gone
        ) \
        .then(the_answer_was({LEDGER: ["record (its body)", "Ledger.refund (its body)"]}))


@pytest.mark.unit
def test_a_test_sent_as_its_name_alone_has_lost_its_body_whatever_the_count() -> None:
    # A test with no body passes, so an emptied one is worse than one left out -
    # and the file holds as many tests as it did.
    a_test_file = "tests/shop/test_ledger.py"
    a_test_with_a_body = "def test_a_sale_is_recorded():\n    assert record(3) == 3\n"

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {a_test_file: f"{a_test_with_a_body}\n\n"
                              "def test_a_refund_is_recorded():\n    assert refund(3) == -3\n"},
                {a_test_file: f"{a_test_with_a_body}\n\n"
                              "def test_a_refund_is_recorded():\n    ...\n"},
                PYTEST_S_NAMING
            ).gone
        ) \
        .then(the_answer_was({a_test_file: ["test_a_refund_is_recorded (its body)"]}))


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
            lambda: code_outside_the_patch(
                {LEDGER: A_WHOLE_FILE},
                {LEDGER: A_WHOLE_FILE.replace(whole, sent)},
                PYTEST_S_NAMING
            ).gone
        ) \
        .then(the_answer_was({LEDGER: [gone]}))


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
    ("}\n\n\nclass Sale:\n", "}\n# What the shop sold.\nclass Sale:\n")
], ids=["a-line-for-a-line-with-a-comment", "a-plain-removal", "a-comment-added",
        "a-fix-with-a-comment", "a-string-s-own-lines", "an-ellipsis-inside-a-line",
        "a-comment-where-blank-lines-were"])
def test_a_change_that_leaves_nothing_out_has_lost_nothing(whole: str, sent: str) -> None:
    # Each sent back costs a turn, and an ordinary fix is commented.
    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {LEDGER: A_WHOLE_FILE},
                {LEDGER: A_WHOLE_FILE.replace(whole, sent)},
                PYTEST_S_NAMING
            ).gone
        ) \
        .then(the_answer_was({}))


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
            lambda: code_outside_the_patch({LEDGER: whole}, {LEDGER: sent}, PYTEST_S_NAMING).gone
        ) \
        .then(the_answer_was({LEDGER: [gone]}))


@pytest.mark.unit
@pytest.mark.parametrize("its_body", [
    "    price: int\n    price = 1\n    entry.total = price\n",
    "    price = 1\n    entry.total += price\n"
], ids=["a-local-declared-with-no-value", "a-field-added-to"])
def test_what_gives_no_local_a_value_is_read_past(its_body: str) -> None:
    whole = f"def record(entry):\n{its_body}"

    Scenario() \
        .when(
            lambda: code_outside_the_patch({LEDGER: whole},
                                           {LEDGER: whole.replace("price = 1", "price = 2")},
                                           PYTEST_S_NAMING).gone
        ) \
        .then(the_answer_was({}))


@pytest.mark.unit
def test_a_function_left_with_no_body_is_not_said_to_have_lost_part_of_it_too() -> None:
    # One loss, said once and as the larger.
    its_body = A_WHOLE_FILE[A_WHOLE_FILE.index("    total = 0\n"):]

    Scenario() \
        .when(
            lambda: code_outside_the_patch(
                {LEDGER: A_WHOLE_FILE},
                {LEDGER: A_WHOLE_FILE.replace(its_body, "    # unchanged\n    ...\n")},
                PYTEST_S_NAMING
            ).gone
        ) \
        .then(the_answer_was({LEDGER: ["average (its body)"]}))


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
            lambda: code_outside_the_patch(
                {LEDGER: f"{the_same_before_and_after}\n\n{LEDGER_WRITING_THE_TOTAL}"},
                {LEDGER: f"{the_same_before_and_after}\n\n{LEDGER_WRITING_THE_MONTH_TOO}"},
                PYTEST_S_NAMING
            ).gone
        ) \
        .then(the_answer_was({}))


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
    (LEDGER_WRITING_THE_TOTAL, "def (account:\n")
], ids=["the-one-replaced", "the-one-replacing-it"])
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
            lambda: code_outside_the_patch({LEDGER: A_WHOLE_FILE},
                                           {LEDGER: LEDGER_WRITING_THE_TOTAL},
                                           PYTEST_S_NAMING).unread
        ) \
        .then(the_answer_was([]))
