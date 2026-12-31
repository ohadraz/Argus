"""How the Python outside a patch uses what the patch changes, said by the syntax
tree rather than by a model.

Code-Fix said of the code it did not change that every reader of a stored figure
trusts it, and one of those readers compares the figure with the purchases to
catch it being wrong. What each line outside the patch does with what the patch
changes is a fact the tree holds, so the tree says it: the fields the patch's
changed functions now write, every read of them outside the patch, and every use
of a function whose definition the patch changes - called, passed on as a value, or
reached by its name as text.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from code_reading import Use
from code_reading.python.uses import uses_outside

LEDGER = "src/shop/ledger.py"
SUMMARY = "src/shop/summary.py"
RECONCILIATION = "src/shop/reconciliation.py"
PAGE = "src/shop/page.py"

A_BYTE_ORDER_MARK = "\ufeff"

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


def _is_a_test(path: str) -> bool:
    """The shop's suite is pytest's, whose files are named so."""
    return path.rpartition("/")[2].startswith("test_")


@pytest.mark.unit
def test_every_read_outside_the_patch_of_a_field_it_now_writes_says_what_its_line_does() -> None:
    # The reconciliation reads the figure to check it, which is not what the
    # summary does with it - and the patch's own read of it is the patch's.
    Scenario() \
        .when(
            lambda: uses_outside(THE_SHOP, {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                                 _is_a_test)
        ) \
        .then(
            the_answer_was([
                Use(name="month", path=RECONCILIATION, line=2, function="reconcile",
                    does="compares it with bought(account)"),
                Use(name="month", path=SUMMARY, line=2, function="average",
                    does="divides with it: account.month // count")
            ])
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
            lambda: uses_outside({**THE_SHOP, LEDGER: some_ledger_setting_the_total},
                                 {LEDGER: some_ledger_setting_the_month},
                                 _is_a_test)
        ) \
        .then(
            the_answer_was([
                Use(name="month", path=RECONCILIATION, line=2, function="reconcile",
                    does="compares it with bought(account)"),
                Use(name="month", path=SUMMARY, line=2, function="average",
                    does="divides with it: account.month // count")
            ])
        )


@pytest.mark.unit
def test_a_field_now_added_to_where_it_was_set_is_one_the_patch_writes() -> None:
    setting_the_month = "def record(account, price):\n    account.month = price\n"
    adding_to_the_month = "def record(account, price):\n    account.month += price\n"

    Scenario() \
        .when(
            lambda: [use.path for use in uses_outside(
                {**THE_SHOP, LEDGER: setting_the_month}, {LEDGER: adding_to_the_month},
                _is_a_test)]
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
            lambda: uses_outside(
                {**THE_SHOP, SUMMARY: some_summary_reading_the_total},
                {LEDGER: some_ledger_writing_the_total_unchanged_in_a_reworded_function},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([])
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
            lambda: uses_outside(
                {**THE_SHOP, SUMMARY: some_summary_reading_the_total},
                {LEDGER: some_ledger_writing_the_total_through_a_local},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([
                Use(name="month", path=RECONCILIATION, line=2, function="reconcile",
                    does="compares it with bought(account)")
            ])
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
            lambda: uses_outside(
                {LEDGER: some_ledger.format(""), SUMMARY: some_summary_reading_the_total},
                {LEDGER: some_ledger.format(" - account.refunded")},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([
                Use(name="total", path=SUMMARY, line=2, function="average",
                    does="divides with it: account.total // count")
            ])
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
            lambda: uses_outside(
                {LEDGER: some_ledger_as_it_was, SUMMARY: some_summary_reading_the_total},
                {LEDGER: some_ledger_only_logging_more},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([])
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
            lambda: uses_outside(
                {LEDGER: some_ledger_assigning_the_total,
                 SUMMARY: some_summary_reading_the_total},
                {LEDGER: some_ledger_assigning_it_through_a_local},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([])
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
            lambda: uses_outside(
                THE_SHOP,
                {LEDGER: some_ledger_with_a_function_added,
                 "tests/shop/test_ledger.py": some_test_the_patch_adds},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([])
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
            lambda: uses_outside({**THE_SHOP, PAGE: some_page_calling_the_summary},
                                 {SUMMARY: some_guarded_summary},
                                 _is_a_test)
        ) \
        .then(
            the_answer_was([
                Use(name="average", path=PAGE, line=5, function="render",
                    does="calls it: figure = average(account, 3)")
            ])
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
            lambda: uses_outside({**THE_SHOP, PAGE: some_page},
                                 {SUMMARY: some_guarded_summary},
                                 _is_a_test)
        ) \
        .then(
            the_answer_was([])
        )


A_GUARDED_SUMMARY = (
    "def average(account, count):\n"
    "    return account.month // count if count else 0\n"
)


@pytest.mark.unit
@pytest.mark.parametrize(("some_import", "some_line", "does"), [
    ("from shop.summary import average as avg", "figure = avg(account, 3)",
     "calls it by its other name, avg"),
    ("from shop.summary import average", "figures = map(average, accounts, counts)",
     "passes it on as a value"),
    ("from shop.summary import average", "figure = priced(account, by=average)",
     "passes it on as a value"),
    ("from shop.summary import average", "return average", "passes it on as a value"),
    ("from shop.summary import average", "FIGURES = {'average': average}",
     "passes it on as a value"),
    ("from shop.summary import average", "figure = (by or average)(account, 3)",
     "passes it on as a value"),
    ("from shop.summary import average", "figure = priced(account, average if by else None)",
     "passes it on as a value"),
    ("from shop.summary import average as avg", "figures = map(avg, accounts, counts)",
     "passes it on as a value by its other name, avg"),
    ("from shop import summary", "figures = map(summary.average, accounts, counts)",
     "passes it on as a value"),
    ("from shop import summary", 'figure = getattr(summary, "average")(account, 3)',
     "reaches it by its name as text"),
    ("import shop.summary as figures", 'work_out = getattr(figures, "average", None)',
     "reaches it by its name as text")
], ids=["called-by-another-name", "handed-to-a-map", "handed-by-keyword", "returned",
        "kept-in-a-table", "one-of-two-called", "handed-on-where-a-condition-says",
        "handed-on-by-another-name", "handed-on-through-its-module",
        "reached-by-text", "reached-by-text-with-a-default"])
def test_a_changed_function_used_without_a_call_of_its_name_is_said_as_what_is_done(
        some_import: str, some_line: str, does: str) -> None:
    # A fix that changes what a function takes breaks each of these, and none of them
    # calls it by its name: unsaid, the fix looks safer than it is.
    Scenario() \
        .when(
            lambda: uses_outside(
                {**THE_SHOP, PAGE: f"{some_import}\n\n\ndef render(account):\n    {some_line}\n"},
                {SUMMARY: A_GUARDED_SUMMARY},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="average", path=PAGE, line=5, function="render",
                                does=f"{does}: {some_line}")])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("some_import", "some_line"), [
    ("from shop.other import average as avg", "figure = avg(account, 3)"),
    ("from shop.summary import total as average", "figure = average(account, 3)"),
    ("from shop.other import average", "figures = map(average, accounts, counts)"),
    ("from shop import other", "figures = map(other.average, accounts, counts)"),
    ("from shop import summary", "figures = map(account.average, counts)"),
    ("from shop import other", 'figure = getattr(other, "average")(account, 3)'),
    ("from shop import summary", 'figure = getattr(summary, "total")(account)'),
    ("from shop import summary", 'figure = getattr(account, "average")'),
    ("from shop import summary", "figure = getattr(summary, average)"),
    ("from shop import summary", 'figure = found(summary, "average")'),
    ("from shop.summary import average", 'figure = "average"'),
    ("from shop.summary import average", '__all__ = ["average"]'),
    ("from shop.summary import average", "average.cache_clear()"),
    ("from shop.summary import average", "figure = account.priced(average=3)")
], ids=["another-module-s-by-another-name", "another-function-by-its-name",
        "another-module-s-handed-on", "handed-on-through-another-module",
        "an-object-s-handed-on", "another-module-s-by-text", "another-function-by-text",
        "an-object-s-by-text", "a-name-worked-out-as-the-code-runs",
        "text-handed-to-something-else", "its-name-in-a-text", "its-name-in-a-list-of-texts",
        "something-of-the-function-s-own", "a-keyword-of-its-name"])
def test_another_of_a_changed_function_s_name_and_its_name_alone_are_no_use_of_it(
        some_import: str, some_line: str) -> None:
    Scenario() \
        .when(
            lambda: uses_outside(
                {**THE_SHOP, PAGE: f"{some_import}\n\n\ndef render(account):\n    {some_line}\n"},
                {SUMMARY: A_GUARDED_SUMMARY},
                _is_a_test
            )
        ) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize("some_line", [
    "if average is None: pass",
    "found = by is average",
    "found = not average",
    "if average: pass",
    "while account and (by or average): pass",
    "figure = 3 if average else 0",
    "assert average",
    "figures = [each for each in accounts if average]",
    "match account:\n        case _ if average: pass"
], ids=["compared", "compared-with", "negated", "an-if", "a-loop-by-one-of-three",
        "a-choice-of-value", "an-assertion", "a-comprehension-s-if", "a-case-s-guard"])
def test_a_changed_function_only_looked_at_is_not_used(some_line: str) -> None:
    # Nobody is handed it, so a fix that changes what it takes breaks none of these.
    Scenario() \
        .when(
            lambda: uses_outside(
                {**THE_SHOP, PAGE: "from shop.summary import average\n\n\n"
                                   f"def render(account, accounts, by):\n    {some_line}\n"},
                {SUMMARY: A_GUARDED_SUMMARY},
                _is_a_test
            )
        ) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_a_changed_function_of_a_package_s_own_file_is_found_by_the_package_s_name() -> None:
    some_package_s_file = "src/shop/summary/__init__.py"

    Scenario() \
        .when(
            lambda: uses_outside(
                {some_package_s_file: SUMMARY_DIVIDING_THE_MONTH,
                 PAGE: "from shop.summary import average\n\nFIGURE = average(ACCOUNT, 3)\n"},
                {some_package_s_file: A_GUARDED_SUMMARY},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="average", path=PAGE, line=3, function=None,
                                does="calls it: FIGURE = average(ACCOUNT, 3)")])
        )


@pytest.mark.unit
def test_a_field_written_behind_more_paths_than_can_be_followed_is_found() -> None:
    # Forty functions, each calling the next twice, are a million million ways from the
    # first to the last, which is the one that writes the month.
    the_last = 40
    some_functions_calling_one_another = "".join(
        f"def step_{n}(account, price):\n"
        f"    step_{n + 1}(account, price)\n"
        f"    return step_{n + 1}(account, price)\n\n\n"
        for n in range(the_last)
    )
    the_last_writing_the_month = (
        f"def step_{the_last}(account, price):\n"
        f"    return replace(account, month=account.month + price)\n\n\n"
    )
    a_ledger_handing_the_work_on = (
        "def record(account, price):\n"
        "    return step_0(account, price)\n"
    )

    Scenario() \
        .when(
            lambda: uses_outside(
                THE_SHOP,
                {LEDGER: (f"{some_functions_calling_one_another}{the_last_writing_the_month}"
                          f"{a_ledger_handing_the_work_on}")},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([
                Use(name="month", path=RECONCILIATION, line=2, function="reconcile",
                    does="compares it with bought(account)"),
                Use(name="month", path=SUMMARY, line=2, function="average",
                    does="divides with it: account.month // count")
            ])
        )


@pytest.mark.unit
def test_a_changed_function_of_more_branches_than_python_calls_deep_is_followed() -> None:
    # Each `elif` is a level deeper than the one before it, and the parser reads them all.
    some_long_choice = "".join(f"    elif count == {n}:\n        return {n}\n"
                               for n in range(1, 400))
    a_long_average = ("def average(account, count):\n    if count == 0:\n        return 0\n"
                      f"{some_long_choice}")

    Scenario() \
        .when(
            lambda: uses_outside(
                {SUMMARY: a_long_average,
                 PAGE: "from shop.summary import average\n\nFIGURE = average(ACCOUNT, 3)\n"},
                {SUMMARY: a_long_average.replace("return 399", "return 0")},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="average", path=PAGE, line=3, function=None,
                                does="calls it: FIGURE = average(ACCOUNT, 3)")])
        )


@pytest.mark.unit
@pytest.mark.parametrize("no_line_s_end", ["\f", "\v", "\u2028"],
                         ids=["a-form-feed", "a-vertical-tab", "a-line-separator"])
def test_a_line_is_quoted_whole_past_what_ends_none_in_python(no_line_s_end: str) -> None:
    Scenario() \
        .when(
            lambda: uses_outside(
                {SUMMARY: SUMMARY_DIVIDING_THE_MONTH,
                 PAGE: "from shop.summary import average\n"
                       f"# The page.{no_line_s_end}\nFIGURE = average(ACCOUNT, 3)\n"},
                {SUMMARY: A_GUARDED_SUMMARY},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="average", path=PAGE, line=3, function=None,
                                does="calls it: FIGURE = average(ACCOUNT, 3)")])
        )


@pytest.mark.unit
@pytest.mark.parametrize("some_page", [
    "from shop.summary import average as avg\n\n\ndef render(avg):\n    return avg(3)\n",
    "from shop.summary import average\n\n\ndef render(average):\n    return average(3)\n",
    "from shop.summary import average\n\n\ndef render(rows, average):\n"
    "    return map(average, rows)\n",
    "from shop import summary\n\n\ndef render(rows, summary):\n"
    "    return map(summary.average, rows)\n",
    "from shop import summary\n\n\ndef render(summary):\n"
    '    return getattr(summary, "average")\n',
    "from shop import summary\n\n\ndef getattr(of, name): ...\n\n\ndef render():\n"
    '    return getattr(summary, "average")\n'
], ids=["another-name-called", "its-name-called", "handed-on", "its-module-s-handed-on",
        "reached-by-text", "a-getattr-of-the-file-s-own"])
def test_a_name_the_file_takes_for_something_else_is_no_use_of_the_changed_function(
        some_page: str) -> None:
    Scenario() \
        .when(
            lambda: uses_outside({**THE_SHOP, PAGE: some_page}, {SUMMARY: A_GUARDED_SUMMARY},
                                 _is_a_test)
        ) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_a_changed_function_that_decorates_another_is_called() -> None:
    # What a decorator is handed is the function below it, and it is called with it.
    Scenario() \
        .when(
            lambda: uses_outside(
                {**THE_SHOP, PAGE: "from shop.summary import average\n\n\n@average\n"
                                   "def render(account): ...\n"},
                {SUMMARY: A_GUARDED_SUMMARY},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="average", path=PAGE, line=4, function="render",
                                does="calls it: @average")])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("some_definition", "does"), [
    ("def render(account: Annotated[str, Depends(average(3))]): ...", "calls it"),
    ("def render(account: Annotated[str, Depends(average)]): ...", "passes it on as a value"),
    ("def render(account) -> Annotated[str, Depends(average(3))]: ...", "calls it")
], ids=["called-in-a-parameter-s", "handed-on-in-a-parameter-s", "called-in-what-it-returns"])
def test_a_changed_function_an_annotation_uses_is_said_as_what_is_done(
        some_definition: str, does: str) -> None:
    # A web framework is told in an annotation what to call before the page is.
    Scenario() \
        .when(
            lambda: uses_outside(
                {**THE_SHOP,
                 PAGE: f"from shop.summary import average\n\n\n{some_definition}\n"},
                {SUMMARY: A_GUARDED_SUMMARY},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="average", path=PAGE, line=4, function="render",
                                does=f"{does}: {some_definition}")])
        )


@pytest.mark.unit
def test_two_changed_functions_of_one_name_are_each_found_where_they_are_used() -> None:
    some_other = "src/shop/other.py"

    Scenario() \
        .when(
            lambda: uses_outside(
                {SUMMARY: SUMMARY_DIVIDING_THE_MONTH, some_other: SUMMARY_DIVIDING_THE_MONTH,
                 PAGE: "from shop.summary import average\nfrom shop import other\n\n\n"
                       "FIGURE = average(ACCOUNT, 3)\nOTHER = other.average(ACCOUNT, 3)\n"},
                {SUMMARY: A_GUARDED_SUMMARY, some_other: A_GUARDED_SUMMARY},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([
                Use(name="average", path=PAGE, line=5, function=None,
                    does="calls it: FIGURE = average(ACCOUNT, 3)"),
                Use(name="average", path=PAGE, line=6, function=None,
                    does="calls it: OTHER = other.average(ACCOUNT, 3)")
            ])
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
            lambda: uses_outside(
                {**THE_SHOP,
                 some_accounts: "class Account:\n    pass\n",
                 some_test: "def an_account():\n    return Account(owner='a')\n"},
                {some_test: "def an_account():\n    return Account(owner='a', month=0)\n"},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([])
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
            lambda: uses_outside(
                {**THE_SHOP,
                 some_accounts: "class Account:\n    pass\n",
                 some_test: "def an_account():\n    return Account(owner='a')\n"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO,
                 some_test: "def an_account():\n    return Account(owner='a', month=0)\n"},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([
                Use(name="month", path=RECONCILIATION, line=2, function="reconcile",
                    does="compares it with bought(account)"),
                Use(name="month", path=SUMMARY, line=2, function="average",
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
            lambda: uses_outside(
                {**THE_SHOP, LEDGER: some_ledger_writing_both + "\n\n" + LEDGER_WRITING_THE_TOTAL},
                {LEDGER: some_ledger_writing_both + (
                    "\n\ndef record(account, price):\n"
                    "    return record_both(account, price)\n"
                )},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([
                Use(name="month", path=RECONCILIATION, line=2, function="reconcile",
                    does="compares it with bought(account)"),
                Use(name="month", path=SUMMARY, line=2, function="average",
                    does="divides with it: account.month // count")
            ])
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
            lambda: uses_outside(THE_SHOP,
                                 {LEDGER: some_ledger_handing_the_sale_on_twice},
                                 _is_a_test)
        ) \
        .then(
            the_answer_was([
                Use(name="month", path=RECONCILIATION, line=2, function="reconcile",
                    does="compares it with bought(account)"),
                Use(name="month", path=SUMMARY, line=2, function="average",
                    does="divides with it: account.month // count")
            ])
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
            lambda: uses_outside({**THE_SHOP, LEDGER: some_ledger_handing_the_sale_on},
                                 {LEDGER: some_ledger_writing_both_itself},
                                 _is_a_test)
        ) \
        .then(
            the_answer_was([])
        )


@pytest.mark.unit
def test_a_keyword_passed_to_a_call_that_builds_nothing_is_no_field() -> None:
    # `key=` to `sorted` is not a field of anything, and read as one every
    # `.key` in the service would be a row.
    some_reader = "src/shop/reader.py"

    Scenario() \
        .when(
            lambda: uses_outside(
                {**THE_SHOP, some_reader: "def first(entry):\n    return entry.key\n"},
                {LEDGER: "def record(account, price):\n"
                         "    ordered = sorted(account.items, key=len)\n"
                         "    return replace(account, total=account.total + price)\n"},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([])
        )


@pytest.mark.unit
def test_a_keyword_passed_to_a_class_the_source_defines_is_a_field() -> None:
    some_accounts = "src/shop/accounts.py"

    Scenario() \
        .when(
            lambda: uses_outside(
                {**THE_SHOP,
                 LEDGER: "def open_account(owner):\n    return Account(owner=owner)\n",
                 some_accounts: "class Account:\n    pass\n"},
                {LEDGER: "def open_account(owner):\n    return Account(owner=owner, month=0)\n"},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([
                Use(name="month", path=RECONCILIATION, line=2, function="reconcile",
                    does="compares it with bought(account)"),
                Use(name="month", path=SUMMARY, line=2, function="average",
                    does="divides with it: account.month // count")
            ])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("before", "after"), [
    ("account._replace(total=price)", "account._replace(total=price, month=price)"),
    ("dataclasses.replace(account, total=price)",
     "dataclasses.replace(account, total=price, month=price)"),
    ("models.Account(total=price)", "models.Account(total=price, month=price)")
], ids=["a-named-tuple-s-own", "through-its-module", "a-class-through-its-module"])
def test_a_field_written_by_a_call_made_through_a_dot_is_one_the_patch_writes(
        before: str, after: str) -> None:
    some_models = "src/shop/models.py"

    Scenario() \
        .when(
            lambda: uses_outside(
                {SUMMARY: SUMMARY_DIVIDING_THE_MONTH,
                 some_models: "class Account:\n    pass\n",
                 LEDGER: f"def record(account, price):\n    return {before}\n"},
                {LEDGER: f"def record(account, price):\n    return {after}\n"},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="month", path=SUMMARY, line=2, function="average",
                                does="divides with it: account.month // count")])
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
            lambda: uses_outside({**THE_SHOP, PAGE: some_page_calling_a_cache},
                                 {SUMMARY: some_guarded_summary},
                                 _is_a_test)
        ) \
        .then(
            the_answer_was([])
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
            lambda: uses_outside(
                {**THE_SHOP, PAGE: some_page_calling_through_the_module},
                {SUMMARY: some_guarded_summary},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="average", path=PAGE, line=5, function="render",
                          does="calls it: return summary.average(account, 3)")])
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
            lambda: uses_outside(
                {**THE_SHOP, SUMMARY: some_summary_before, PAGE: some_page_calling_the_method},
                {SUMMARY: some_summary_after},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="average", path=PAGE, line=2, function="render",
                          does="calls it: return summary.average(account)")])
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
    ("figure = account.month", "reads it: figure = account.month"),
    ("return account.month % 100", "reads it: return account.month % 100"),
    ("if ledger.bought(account) != account.month: pass",
     "compares it with ledger.bought(account)")
], ids=["divides", "adds", "subtracts", "multiplies", "returns", "compares",
        "compares-on-the-left", "passes", "passes-by-keyword", "sets", "reads",
        "an-operator-with-no-word-for-it", "compares-with-a-method-s-answer"])
def test_what_a_line_does_with_a_field_is_said_by_the_kind_of_expression_it_sits_in(
        statement: str, does: str) -> None:
    some_reader = "src/shop/reader.py"

    Scenario() \
        .when(
            lambda: uses_outside(
                {LEDGER: LEDGER_WRITING_THE_TOTAL,
                 some_reader: f"def reader(account, limit):\n    {statement}\n"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="month", path=some_reader, line=2, function="reader",
                          does=does)])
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
            lambda: uses_outside(
                {LEDGER: LEDGER_WRITING_THE_TOTAL,
                 some_reader: "def bought(account):\n"
                              "    return sum(account.purchases)\n"
                              "\n\n"
                              f"def reader(account):\n    {statement}\n"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="month", path=some_reader, line=6, function="reader",
                          does=does, set_against_a_call=True)])
        )


@pytest.mark.unit
def test_what_a_function_returns_is_quoted_as_its_source_spells_it_on_one_line() -> None:
    # A lone generator argument came back from the tree in two pairs of
    # brackets where the source has one.
    some_reader = "src/shop/reader.py"

    Scenario() \
        .when(
            lambda: uses_outside(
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
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="month", path=some_reader, line=9, function="reader",
                          does="compares it with bought(account), where bought(account) "
                               "returns sum(purchase.price for purchase in "
                               "account.purchases)", set_against_a_call=True)])
        )


@pytest.mark.unit
def test_a_field_divided_by_a_one_line_function_of_its_file_is_not_set_against_it() -> None:
    # Dividing by what a function returns uses the figure: only comparing it
    # with what the function returns, or subtracting one from the other,
    # checks it.
    some_reader = "src/shop/reader.py"

    Scenario() \
        .when(
            lambda: uses_outside(
                {LEDGER: LEDGER_WRITING_THE_TOTAL,
                 some_reader: "def bought(account):\n"
                              "    return len(account.purchases)\n"
                              "\n\n"
                              "def reader(account):\n"
                              "    return account.month // bought(account)\n"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="month", path=some_reader, line=6, function="reader",
                          does="divides with it: account.month // bought(account), where "
                               "bought(account) returns len(account.purchases)")])
        )


@pytest.mark.unit
def test_a_field_set_against_a_function_of_more_than_a_return_says_only_the_call() -> None:
    # A body of several statements is no one expression the row could quote.
    some_reader = "src/shop/reader.py"

    Scenario() \
        .when(
            lambda: uses_outside(
                {LEDGER: LEDGER_WRITING_THE_TOTAL,
                 some_reader: "def bought(account):\n"
                              "    log(account)\n"
                              "    return sum(account.purchases)\n"
                              "\n\n"
                              "def reader(account):\n"
                              "    if bought(account) != account.month: pass\n"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="month", path=some_reader, line=7, function="reader",
                          does="compares it with bought(account)")])
        )


@pytest.mark.unit
def test_a_read_outside_any_function_has_no_function_to_name() -> None:
    some_module = "src/shop/constants.py"

    Scenario() \
        .when(
            lambda: uses_outside(
                {LEDGER: LEDGER_WRITING_THE_TOTAL, some_module: "FIGURE = ACCOUNT.month\n"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="month", path=some_module, line=1, function=None,
                          does="reads it: FIGURE = ACCOUNT.month")])
        )


@pytest.mark.unit
def test_what_a_line_under_a_byte_order_mark_does_is_quoted_without_it() -> None:
    # Every position in the tree is counted without the mark, and the line quoted is
    # the one it stands on.
    some_module = "src/shop/constants.py"

    Scenario() \
        .when(
            lambda: uses_outside(
                {LEDGER: LEDGER_WRITING_THE_TOTAL,
                 some_module: f"{A_BYTE_ORDER_MARK}THE_FIGURE = 1 + ACCOUNT.month\n"},
                {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="month", path=some_module, line=1, function=None,
                                does="adds with it: 1 + ACCOUNT.month")])
        )


@pytest.mark.unit
def test_a_changed_file_under_a_byte_order_mark_is_followed() -> None:
    Scenario() \
        .when(
            lambda: [use.path for use in uses_outside(
                {**THE_SHOP, LEDGER: f"{A_BYTE_ORDER_MARK}{LEDGER_WRITING_THE_TOTAL}"},
                {LEDGER: f"{A_BYTE_ORDER_MARK}{LEDGER_WRITING_THE_MONTH_TOO}"},
                _is_a_test
            )]
        ) \
        .then(the_answer_was([RECONCILIATION, SUMMARY]))


@pytest.mark.unit
def test_a_file_that_does_not_parse_is_passed_over() -> None:
    # A file the tree cannot read says nothing it could be wrong about.
    Scenario() \
        .when(
            lambda: uses_outside({**THE_SHOP, "src/shop/broken.py": "def (account:\n"},
                                 {LEDGER: LEDGER_WRITING_THE_MONTH_TOO},
                                 _is_a_test)
        ) \
        .then(
            the_answer_was([
                Use(name="month", path=RECONCILIATION, line=2, function="reconcile",
                    does="compares it with bought(account)"),
                Use(name="month", path=SUMMARY, line=2, function="average",
                    does="divides with it: account.month // count")
            ])
        )


@pytest.mark.unit
@pytest.mark.parametrize("its_body", [
    "    price: int\n    price = 1\n    entry.total = price\n",
    "    price = 1\n    entry.total += price\n"
], ids=["a-local-declared-with-no-value", "a-field-added-to"])
def test_what_gives_no_local_a_value_is_read_past(its_body: str) -> None:
    whole = f"def record(entry):\n{its_body}"

    Scenario() \
        .when(
            lambda: uses_outside({LEDGER: whole},
                                 {LEDGER: whole.replace("price = 1", "price = 2")},
                                 _is_a_test)
        ) \
        .then(the_answer_was([]))


TWO_CLASSES_WITH_A_METHOD_OF_ONE_NAME = (
    "class Summary:\n"
    "    def average(self, account):\n"
    "        return 'the first'\n"
    "\n"
    "\n"
    "class Forecast:\n"
    "    def average(self, account):\n"
    "        return 'the second'\n"
)


@pytest.mark.unit
@pytest.mark.parametrize("changed", ["'the first'", "'the second'"],
                         ids=["the-first-of-them", "the-second-of-them"])
def test_a_changed_method_is_found_whichever_class_of_its_file_has_it(changed: str) -> None:
    # Each is compared with its own: by its name alone, the last class's would stand for
    # every other, and a change to the first would read as no change.
    some_page_calling_the_method = (
        "def render(account, summary):\n"
        "    return summary.average(account)\n"
    )

    Scenario() \
        .when(
            lambda: uses_outside(
                {SUMMARY: TWO_CLASSES_WITH_A_METHOD_OF_ONE_NAME,
                 PAGE: some_page_calling_the_method},
                {SUMMARY: TWO_CLASSES_WITH_A_METHOD_OF_ONE_NAME.replace(changed, "'another'")},
                _is_a_test
            )
        ) \
        .then(
            the_answer_was([Use(name="average", path=PAGE, line=2, function="render",
                                does="calls it: return summary.average(account)")])
        )


@pytest.mark.unit
def test_two_methods_of_one_name_neither_of_them_changed_have_no_use_to_say() -> None:
    some_page_calling_the_method = (
        "def render(account, summary):\n"
        "    return summary.average(account)\n"
    )

    Scenario() \
        .when(
            lambda: uses_outside(
                {SUMMARY: TWO_CLASSES_WITH_A_METHOD_OF_ONE_NAME,
                 PAGE: some_page_calling_the_method},
                {SUMMARY: f"{TWO_CLASSES_WITH_A_METHOD_OF_ONE_NAME}\n\nA_CONSTANT = 1\n"},
                _is_a_test
            )
        ) \
        .then(the_answer_was([]))


# Two files of one name, in packages of two names.
THE_STATISTICS = "src/shop/stats.py"
THE_BILLING_STATISTICS = "src/billing/stats.py"


@pytest.mark.unit
@pytest.mark.parametrize(("some_page", "some_import"), [
    (PAGE, "from shop.stats import average"),
    (PAGE, "from src.shop.stats import average"),
    (PAGE, "from stats import average"),
    (PAGE, "from .stats import average"),
    ("src/shop/__init__.py", "from .stats import average"),
    ("src/shop/pages/monthly.py", "from ..stats import average"),
    ("src/billing/page.py", "from ..shop.stats import average")
], ids=["from-its-package", "from-the-repository", "from-its-directory", "from-beside-it",
        "from-the-package-s-own-file", "from-a-package-below", "from-the-package-beside"])
def test_a_function_is_the_changed_one_where_its_import_gives_the_path_of_its_file(
        some_page: str, some_import: str) -> None:
    Scenario() \
        .when(lambda: _the_lines_that_use(THE_STATISTICS,
                                          was="def average(rows): return 1\n",
                                          is_now="def average(rows): return 2\n",
                                          in_page=(some_page, f"{some_import}\naverage(ROWS)\n"))) \
        .then(the_answer_was([2]))


@pytest.mark.unit
@pytest.mark.parametrize(("some_page", "some_import", "some_line"), [
    (PAGE, "from billing.stats import average", "average(ROWS)"),
    (PAGE, "from billing import stats", "stats.average(ROWS)"),
    (PAGE, "import billing.stats as stats", "stats.average(ROWS)"),
    (PAGE, "from ..billing.stats import average", "average(ROWS)"),
    ("src/billing/page.py", "from .stats import average", "average(ROWS)"),
    ("src/billing/page.py", "from . import stats", "stats.average(ROWS)"),
    (PAGE, "from workshop.stats import average", "average(ROWS)")
], ids=["by-name", "through-its-module", "through-its-module-by-another-name",
        "by-name-up-and-down",
        "by-name-from-beside-it", "through-its-module-from-beside-it",
        "a-package-whose-name-ends-the-same"])
def test_a_function_of_another_file_of_the_same_name_is_not_the_changed_one(
        some_page: str, some_import: str, some_line: str) -> None:
    # `from billing.stats import average` was listed as a call of the `average` a
    # patch changed in `shop/stats.py`: a row that is false, on a pull request that
    # says it was read off the code.
    Scenario() \
        .when(lambda: _the_lines_that_use(THE_STATISTICS,
                                          was="def average(rows): return 1\n",
                                          is_now="def average(rows): return 2\n",
                                          in_page=(some_page, f"{some_import}\n{some_line}\n"))) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_an_import_that_gives_the_path_of_two_files_is_taken_for_either() -> None:
    # Which directory an absolute import starts at is not something the text says.
    some_page = (PAGE, "from stats import average\naverage(ROWS)\n")

    Scenario() \
        .when(lambda: [_the_lines_that_use(changed,
                                           was="def average(rows): return 1\n",
                                           is_now="def average(rows): return 2\n",
                                           in_page=some_page)
                       for changed in (THE_STATISTICS, THE_BILLING_STATISTICS)]) \
        .then(the_answer_was([[2], [2]]))


@pytest.mark.unit
@pytest.mark.parametrize(("definition", "some_import", "some_line", "name", "does"), [
    ("class Summary:\n    @property\n    def total(self): return {}\n",
     "", "figure = summary.total // count",
     "total", "divides with it: summary.total // count"),
    ("class Summary:\n    @functools.cached_property\n    def total(self): return {}\n",
     "", "figure = figured(summary.total)", "total", "passes it to figured"),
    ("class Summary:\n    @property\n    def total(self): ...\n\n"
     "    @total.setter\n    def total(self, to): self._total = {}\n",
     "", "summary.total = figure", "total", "sets it: summary.total = figure"),
    ("@dataclass\nclass Summary:\n    total: int = {}\n",
     "", "figure = figured(total=summary.total)", "total", "passes it to figured as total"),
    ("class Status(Enum):\n    OPEN = {}\n",
     "from shop.stats import Status", "is_open = status == Status.OPEN",
     "OPEN", "compares it with status"),
    ("LIMIT = {}\n", "from shop.stats import LIMIT", "is_over = figure > LIMIT",
     "LIMIT", "compares it with figure"),
    ("LIMIT: int = {}\n", "from shop.stats import LIMIT as MOST", "figure = priced(MOST)",
     "LIMIT", "passes it to priced"),
    ("LIMIT = {}\n", "from shop import stats", "figure = count * stats.LIMIT",
     "LIMIT", "multiplies with it: count * stats.LIMIT"),
    ("LIMIT = {}\n", "from shop import stats", 'figure = getattr(stats, "LIMIT")',
     "LIMIT", 'reaches it by its name as text: figure = getattr(stats, "LIMIT")'),
    ("class Summary:\n    def __init__(self, rows): self.rows = {}\n",
     "from shop.stats import Summary", "summary = Summary(ROWS)",
     "Summary", "calls it: summary = Summary(ROWS)"),
    ("class Summary:\n    def __init__(self, rows): self.rows = {}\n",
     "from shop import stats", "summary = stats.Summary(ROWS)",
     "Summary", "calls it: summary = stats.Summary(ROWS)"),
    ("try:\n    from fast import average\nexcept ImportError:\n"
     "    def average(rows): return {}\n",
     "from shop.stats import average", "figure = average(ROWS)",
     "average", "calls it: figure = average(ROWS)"),
    ("if FAST:\n    def average(rows): return {}\nelse:\n    def average(rows): return 0\n",
     "from shop.stats import average", "figure = average(ROWS)",
     "average", "calls it: figure = average(ROWS)")
], ids=["a-property", "a-cached-property", "a-property-s-setter", "a-field-s-default",
        "a-member", "a-constant", "a-constant-by-another-name", "a-constant-through-its-module",
        "a-constant-by-text", "a-class-s-init", "a-class-s-init-through-its-module",
        "a-function-under-a-try", "a-function-on-one-branch"])
def test_what_uses_each_kind_of_definition_a_patch_changes_is_said(
        definition: str, some_import: str, some_line: str, name: str, does: str) -> None:
    # Each had no use to say, wherever it was used, and the person who read the pull
    # request saw no list at all.
    Scenario() \
        .when(
            lambda: uses_outside({THE_STATISTICS: definition.format("ROWS"),
                                  PAGE: f"{some_import}\n{some_line}\n"},
                                 {THE_STATISTICS: definition.format("SOLD")},
                                 _is_a_test)
        ) \
        .then(the_answer_was([Use(name=name, path=PAGE, line=2, function=None, does=does)]))


@pytest.mark.unit
@pytest.mark.parametrize(("definition", "some_import", "some_line"), [
    ("LIMIT = {}\n", "from billing.stats import LIMIT", "is_over = figure > LIMIT"),
    ("LIMIT = {}\n", "LIMIT = 3", "is_over = figure > LIMIT"),
    ("class Summary:\n    def __init__(self, rows): self.rows = {}\n",
     "from shop.stats import Summary", "def shown(summary: Summary): ..."),
    ("def outer():\n    LIMIT = {}\n", "from shop.stats import LIMIT", "is_over = figure > LIMIT")
], ids=["another-file-s-constant", "a-constant-of-its-own", "a-class-an-annotation-names",
        "what-a-function-keeps-to-itself"])
def test_what_only_shares_the_name_of_a_changed_definition_is_no_use_of_it(
        definition: str, some_import: str, some_line: str) -> None:
    Scenario() \
        .when(lambda: _the_lines_that_use(THE_STATISTICS,
                                          was=definition.format("ROWS"),
                                          is_now=definition.format("SOLD"),
                                          in_page=(PAGE, f"{some_import}\n{some_line}\n"))) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_a_method_made_a_property_breaks_who_calls_it_and_changes_who_reads_it() -> None:
    Scenario() \
        .when(lambda: _the_lines_that_use(
            THE_STATISTICS,
            was="class Summary:\n    def total(self): return 1\n",
            is_now="class Summary:\n    @property\n    def total(self): return 1\n",
            in_page=(PAGE, "figure = summary.total()\nfigures = map(summary.total, ROWS)\n"))) \
        .then(the_answer_was([1, 2]))


@pytest.mark.unit
@pytest.mark.parametrize("definition", [
    "class Fixture:\n    @property\n    def total(self): return {}\n",
    "class Fixture:\n    total = {}\n"
], ids=["a-property", "a-field"])
def test_what_a_test_s_own_class_sets_is_read_by_nothing_of_the_service(definition: str) -> None:
    Scenario() \
        .when(lambda: _the_lines_that_use("tests/shop/test_stats.py",
                                          was=definition.format("ROWS"),
                                          is_now=definition.format("SOLD"),
                                          in_page=(PAGE, "figure = summary.total\n"))) \
        .then(the_answer_was([]))


def _the_lines_that_use(changed: str,
                        *,
                        was: str,
                        is_now: str,
                        in_page: tuple[str, str]) -> list[int]:
    """The lines of one page said to use what a patch changes in the file `changed`,
    beside another file of its name that the patch leaves alone."""
    path, page = in_page
    beside = {each: was for each in (THE_STATISTICS, THE_BILLING_STATISTICS)}

    return [use.line for use in uses_outside({**beside, changed: was, path: page},
                                             {changed: is_now}, _is_a_test)
            if use.path == path]
