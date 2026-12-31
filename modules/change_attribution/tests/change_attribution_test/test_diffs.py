"""What one deploy's diff did to a setting or a definition, read off the lines of its patch:
whose key a line sets, which values it went between, which definition it lies in, and what
says nothing - a comment, a key of the same last name elsewhere, a value inside a longer one.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario
from change_attribution.diffs import it_carries
from evidence_contract import FileRead, FileStatus

SOME_FILE = "deploy/values-production.yaml"
ANOTHER_FILE = "deploy/values-staging.yaml"
NO_FILE_NAMED = None
NO_KEY_NAMED = ""

A_HEADER = "@@ -1,3 +1,3 @@"
UNDER_THE_CACHE = "@@ -24,4 +24,4 @@ cache:"
THE_PORT_MOVED = ["-  port: 6379", "+  port: 6380"]

SOME_SOURCE_FILE = "src/io_shop/purchase_ledger.py"
SOME_FUNCTION = "record_purchase"
ITS_DEFINITION = " def record_purchase(account, cents):"
ANOTHER_DEFINITION = " def refund_purchase(account, cents):"
# A line of a body, taken away.
A_LINE_CHANGED = "-    account.month += cents"

# A deploy that renames a section and moves a setting in it: where git shows a line that
# did not change between the two, and where it does not.
A_SECTION_RENAMED = [
    A_HEADER, " services:", "-  checkout:", "+  orders:", "     retries: 3",
    "-    timeout: 5", "+    timeout: 1"
]
A_SECTION_RENAMED_WITH_ITS_FIRST_LINE = [
    A_HEADER, " services:", "-  checkout:", "-    timeout: 5", "+  orders:", "+    timeout: 1"
]
A_SECTION_RENAMED_BELOW_A_NEW_ONE = [
    A_HEADER, " services:", "-  checkout:", "+  billing:", "+    retries: 2", "+  orders:",
    "     retries: 3", "-    timeout: 5", "+    timeout: 1"
]
A_SECTION_RENAMED_ABOVE_A_NEW_ONE = [
    A_HEADER, " services:", "-  checkout:", "-    timeout: 5", "+  orders:", "+    timeout: 1",
    "+  billing:", "+    retries: 2"
]
A_SECTION_RENAMED_ABOVE_ONE_TAKEN_OUT = [
    A_HEADER, " services:", "-  checkout:", "-    timeout: 5", "-  billing:", "-    retries: 2",
    "+  orders:", "+    timeout: 1"
]
_WHERE_A_SECTION_IS_RENAMED = pytest.mark.parametrize("patch", [
    A_SECTION_RENAMED, A_SECTION_RENAMED_WITH_ITS_FIRST_LINE, A_SECTION_RENAMED_BELOW_A_NEW_ONE,
    A_SECTION_RENAMED_ABOVE_A_NEW_ONE, A_SECTION_RENAMED_ABOVE_ONE_TAKEN_OUT
], ids=["with-a-line-between", "with-no-line-between", "below-a-new-section",
        "above-a-new-section", "above-a-section-taken-out"])


@pytest.mark.unit
@pytest.mark.parametrize("patch", [
    [A_HEADER, " cache:", *THE_PORT_MOVED],
    [A_HEADER, "-cache.port: 6379", "+cache.port: 6380"],
    [UNDER_THE_CACHE, "   host: some-host", *THE_PORT_MOVED],
    [A_HEADER, " cache:", " # queue: another section", "", *THE_PORT_MOVED],
    [A_HEADER, " cache:", "-  port: 6379  # the primary", "+  port: 6380  # the replica"]
], ids=["nested", "flat", "its-section-in-the-header", "a-comment-and-a-blank-line-between",
        "its-values-followed-by-comments"])
def test_a_setting_moving_between_its_states_is_carried(patch: list[str]) -> None:
    Scenario() \
        .given(files := [_a_file_with(patch)]) \
        .when(lambda: it_carries(files, NO_FILE_NAMED, "cache.port", "6379", "6380")) \
        .then(_it_was_carried(expected=True))


@pytest.mark.unit
@pytest.mark.parametrize("patch", [
    [A_HEADER, " queue:", *THE_PORT_MOVED],
    ["@@ -24,4 +24,4 @@ queue:", "   host: some-host", *THE_PORT_MOVED],
    [UNDER_THE_CACHE, " queue:", *THE_PORT_MOVED],
    [A_HEADER, " cache:", "-  port: 16379", "+  port: 16380"],
    [A_HEADER, " cache:", "-  port: 6380", "+  port: 6379"],
    [A_HEADER, " cache:", "-  # port: 6379", "+  # port: 6380"],
    [A_HEADER, " cache:", "-  port: 6379", A_HEADER, " cache:", "+  port: 6380"]
], ids=["under-another-section", "another-section-in-the-header", "a-later-section-opens",
        "between-longer-values", "the-other-way", "in-a-comment", "half-in-each-of-two-hunks"])
def test_a_setting_that_did_not_move_between_its_states_is_not_carried(patch: list[str]) -> None:
    Scenario() \
        .given(files := [_a_file_with(patch)]) \
        .when(lambda: it_carries(files, NO_FILE_NAMED, "cache.port", "6379", "6380")) \
        .then(_it_was_carried(expected=False))


@pytest.mark.unit
@_WHERE_A_SECTION_IS_RENAMED
@pytest.mark.parametrize(("path", "setting", "carried"), [
    (NO_FILE_NAMED, "checkout.timeout", True),
    (NO_FILE_NAMED, "orders.timeout", True),
    (NO_FILE_NAMED, "services.checkout.timeout", True),
    (NO_FILE_NAMED, "billing.timeout", False),
    (NO_FILE_NAMED, "checkout timeout", True),
    (NO_FILE_NAMED, "orders timeout", True),
    (NO_FILE_NAMED, "billing timeout", False),
    (SOME_FILE, NO_KEY_NAMED, True)
], ids=["its-old-name", "its-new-name", "from-the-top", "another-section", "its-old-name-in-words",
        "its-new-name-in-words", "another-section-in-words", "its-file-alone"])
def test_a_setting_that_moved_in_a_renamed_section_is_carried_under_either_name(
        patch: list[str], path: str | None, setting: str, *, carried: bool) -> None:
    Scenario() \
        .given(files := [_a_file_with(patch)]) \
        .when(lambda: it_carries(files, path, setting, "5", "1")) \
        .then(_it_was_carried(expected=carried))


@pytest.mark.unit
@pytest.mark.parametrize(("setting", "carried"), [
    ("checkout.timeout", True), ("orders.timeout", True), ("billing.timeout", False)
], ids=["its-old-name", "its-new-name", "another-section"])
def test_a_setting_taken_out_of_a_renamed_section_is_a_change_to_it(
        setting: str, *, carried: bool) -> None:
    patch = [A_HEADER, " services:", "-  checkout:", "+  orders:", "     retries: 3",
             "-    timeout: 5"]

    Scenario() \
        .given(files := [_a_file_with(patch)]) \
        .when(lambda: it_carries(files, SOME_FILE, setting, None, None)) \
        .then(_it_was_carried(expected=carried))


@pytest.mark.unit
@pytest.mark.parametrize(("patch", "carried"), [
    ([A_HEADER, " metrics:", "-  portName: metrics", "+  portName: http-metrics"], True),
    ([A_HEADER, " monitoring:", "-  scrapeTarget: metrics", "+  scrapeTarget: http-metrics"],
     False)
], ids=["a-key-of-two-of-its-words", "a-key-of-none-of-them"])
def test_a_setting_named_in_words_is_carried_by_a_key_that_shares_them(
        patch: list[str], *, carried: bool) -> None:
    # The two states alone would credit any key that moved between them.
    Scenario() \
        .given(files := [_a_file_with(patch)]) \
        .when(lambda: it_carries(files, NO_FILE_NAMED, "metrics port name",
                                 "metrics", "http-metrics")) \
        .then(_it_was_carried(expected=carried))


@pytest.mark.unit
@pytest.mark.parametrize(("setting", "patch", "carried"), [
    ("timeout", [A_HEADER, " gateway:", "-  requestTimeout: 5", "+  requestTimeout: 1"], True),
    ("orders timeout", [A_HEADER, " services:", "   checkout:", "     retries: 3",
                        "-  orders:", "-    timeout: 5", "+    timeout: 1"], False)
], ids=["a-name-of-one-word", "a-section-taken-out-right-above-it"])
def test_a_setting_named_in_words_is_looked_for_in_a_key_and_the_section_it_is_in(
        setting: str, patch: list[str], *, carried: bool) -> None:
    # A name of one word has no second to share. And the timeout added is checkout's:
    # the line that opened orders is above it in the diff, and in no file.
    Scenario() \
        .given(files := [_a_file_with(patch)]) \
        .when(lambda: it_carries(files, NO_FILE_NAMED, setting, "5", "1")) \
        .then(_it_was_carried(expected=carried))


@pytest.mark.unit
@pytest.mark.parametrize(("path", "carried"), [(SOME_FILE, True), (ANOTHER_FILE, False)],
                         ids=["the-file-it-moved-in", "another-file"])
@pytest.mark.parametrize("states", [("6379", "6380"), (None, None)],
                         ids=["between-its-states", "with-no-states"])
def test_a_setting_named_with_its_file_is_looked_for_in_that_file_alone(
        path: str, states: tuple[str | None, str | None], *, carried: bool) -> None:
    from_state, to_state = states

    Scenario() \
        .given(files := [_a_file_with([A_HEADER, " cache:", *THE_PORT_MOVED]),
                         FileRead(path=ANOTHER_FILE, status=FileStatus.MODIFIED,
                                  patch=[A_HEADER, " cache:", "-  ttl: 60", "+  ttl: 90"])]) \
        .when(lambda: it_carries(files, path, "cache.port", from_state, to_state)) \
        .then(_it_was_carried(expected=carried))


@pytest.mark.unit
@pytest.mark.parametrize(("moved", "carried"), [
    (THE_PORT_MOVED, True),
    ([*THE_PORT_MOVED, "-  replicaPort: 6379", "+  replicaPort: 6380"], False),
    (["-  ttl: 60", "+  ttl: 90"], False)
], ids=["one-key", "two-keys", "no-key"])
def test_a_file_named_with_states_is_carried_where_one_of_its_keys_moved_between_them(
        moved: list[str], *, carried: bool) -> None:
    # Two such keys, and the diff cannot say which of them was meant.
    Scenario() \
        .given(files := [_a_file_with([A_HEADER, " cache:", *moved])]) \
        .when(lambda: it_carries(files, SOME_FILE, NO_KEY_NAMED, "6379", "6380")) \
        .then(_it_was_carried(expected=carried))


@pytest.mark.unit
@pytest.mark.parametrize(("path", "carried"), [(SOME_FILE, True), (ANOTHER_FILE, False)],
                         ids=["a-file-it-names", "a-file-it-does-not"])
def test_a_file_named_alone_is_carried_by_the_diff_that_names_it(
        path: str, *, carried: bool) -> None:
    # Its patch not shown: the name alone says that the deploy touched it.
    Scenario() \
        .given(files := [FileRead(path=SOME_FILE, status=FileStatus.MODIFIED)]) \
        .when(lambda: it_carries(files, path, NO_KEY_NAMED, None, None)) \
        .then(_it_was_carried(expected=carried))


@pytest.mark.unit
@pytest.mark.parametrize(("from_state", "to_state", "carried"), [
    ("month total kept", "month total dropped", True),
    ("6379", "6380", False),
    ("kept", "dropped", False),
    ("30 seconds", "5 seconds", False),
    ("month total kept", "5 seconds", False),
    ("5 seconds", "month total kept", False),
    ("month total kept", "dropped", False),
    ("kept", "month total dropped", False)
], ids=["words", "values", "one-word-each", "words-with-a-figure", "a-figure-it-went-to",
        "a-figure-it-left", "one-word-it-went-to", "one-word-it-left"])
def test_a_file_is_carried_by_its_name_alone_only_where_its_states_are_words(
        from_state: str, to_state: str, *, carried: bool) -> None:
    # Words say nothing a diff can check, so the file is all that is named. A state that
    # could be a value can be checked, and this diff moved another setting.
    Scenario() \
        .given(files := [_a_file_with([A_HEADER, " cache:", "-  ttl: 60", "+  ttl: 90"])]) \
        .when(lambda: it_carries(files, SOME_FILE, NO_KEY_NAMED, from_state, to_state)) \
        .then(_it_was_carried(expected=carried))


@pytest.mark.unit
@pytest.mark.parametrize(("states", "carried"), [
    ((None, None), True),
    (("month total kept", "month total dropped"), True),
    (("kept", "dropped"), False),
    (("1", "0"), False)
], ids=["no-states", "words", "one-word-each", "values"])
def test_a_function_is_carried_by_a_line_changed_in_it_where_no_value_is_named(
        states: tuple[str | None, str | None], *, carried: bool) -> None:
    from_state, to_state = states

    Scenario() \
        .given(files := [_a_source_file_with([A_HEADER, ITS_DEFINITION, A_LINE_CHANGED])]) \
        .when(lambda: it_carries(files, SOME_SOURCE_FILE, SOME_FUNCTION,
                                 from_state, to_state)) \
        .then(_it_was_carried(expected=carried))


@pytest.mark.unit
def test_a_function_whose_states_are_words_is_not_carried_by_its_file_alone() -> None:
    # The function is named, so the file having changed says too little.
    Scenario() \
        .given(files := [_a_source_file_with([A_HEADER, ANOTHER_DEFINITION, A_LINE_CHANGED])]) \
        .when(lambda: it_carries(files, SOME_SOURCE_FILE, SOME_FUNCTION,
                                 "month total kept", "month total dropped")) \
        .then(_it_was_carried(expected=False))


@pytest.mark.unit
@pytest.mark.parametrize(("path", "carried"), [
    (SOME_SOURCE_FILE, True), ("src/io_shop/another.py", False), (NO_FILE_NAMED, False)
], ids=["its-file", "another-file", "no-file"])
def test_a_function_is_looked_for_in_the_file_named_with_it_alone(
        path: str | None, *, carried: bool) -> None:
    Scenario() \
        .given(files := [_a_source_file_with([A_HEADER, ITS_DEFINITION, A_LINE_CHANGED]),
                         FileRead(path="src/io_shop/another.py", status=FileStatus.MODIFIED,
                                  patch=[A_HEADER, ANOTHER_DEFINITION, A_LINE_CHANGED])]) \
        .when(lambda: it_carries(files, path, SOME_FUNCTION, None, None)) \
        .then(_it_was_carried(expected=carried))


@pytest.mark.unit
@pytest.mark.parametrize("patch", [
    [f"@@ -40,4 +40,3 @@{ITS_DEFINITION}", "     account.check()", A_LINE_CHANGED],
    [A_HEADER, ITS_DEFINITION, "     if cents:", "-        account.month += cents"],
    [A_HEADER, ITS_DEFINITION, "+    account.month += cents"],
    [A_HEADER, "-def record_purchase(account):", "+def record_purchase(account, cents):"],
    [A_HEADER, "-def record_purchase(account):", "-    account.month += 1"],
    [A_HEADER, ITS_DEFINITION, "", " # set in less far than what it is about",
     A_LINE_CHANGED],
    [A_HEADER, " class Ledger:", "     async def record_purchase(self, cents):",
     "-        self.month += cents"],
    [A_HEADER, " func (ledger *Ledger) record_purchase(cents int) {", "-\tledger.month += cents"],
    [A_HEADER, " export function record_purchase(account, cents) {", "-  account.month += cents"],
    [A_HEADER, " pub fn record_purchase<T: Account>(account: T) {", "-    account.add();"]
], ids=["the-header-names-it", "under-a-block-of-its-own", "a-line-added", "its-opening-line",
        "a-definition-taken-away-whole", "past-a-blank-line-and-a-comment", "a-method",
        "a-method-with-a-receiver", "exported", "generic"])
def test_a_function_is_carried_by_a_line_changed_inside_it(patch: list[str]) -> None:
    Scenario() \
        .given(files := [_a_source_file_with(patch)]) \
        .when(lambda: it_carries(files, SOME_SOURCE_FILE, SOME_FUNCTION, None, None)) \
        .then(_it_was_carried(expected=True))


@pytest.mark.unit
@pytest.mark.parametrize("patch", [
    [A_HEADER, ITS_DEFINITION, "     account.save()", "", ANOTHER_DEFINITION, A_LINE_CHANGED],
    [f"@@ -40,4 +40,3 @@{ITS_DEFINITION}", "     account.save()", "", ANOTHER_DEFINITION,
     A_LINE_CHANGED],
    [f"@@ -40,4 +40,3 @@{ITS_DEFINITION}", "-MONTHS_KEPT = 12", "+MONTHS_KEPT = 6"],
    [f"@@ -40,4 +40,3 @@{ANOTHER_DEFINITION}", "     account.check()", A_LINE_CHANGED]
], ids=["the-one-after-it", "the-one-after-it-and-the-header-names-it",
        "past-its-end-and-the-header-names-it", "the-header-names-another"])
def test_a_function_is_not_carried_by_a_line_changed_in_another(patch: list[str]) -> None:
    Scenario() \
        .given(files := [_a_source_file_with(patch)]) \
        .when(lambda: it_carries(files, SOME_SOURCE_FILE, SOME_FUNCTION, None, None)) \
        .then(_it_was_carried(expected=False))


@pytest.mark.unit
@pytest.mark.parametrize("patch", [
    [A_HEADER, ITS_DEFINITION, "     account.check()", "+def refund_purchase(account, cents):",
     A_LINE_CHANGED],
    [A_HEADER, ITS_DEFINITION, "     account.check()", "-def refund_purchase(account, cents):",
     "+    account.save()"]
], ids=["taken-away-where-another-now-begins", "added-where-another-began"])
def test_a_line_lies_in_the_function_its_own_side_of_the_diff_shows_it_in(
        patch: list[str]) -> None:
    # A line taken away lay where the file as it was had it, and one added lies where
    # the file as it became does.
    Scenario() \
        .given(files := [_a_source_file_with(patch)]) \
        .when(lambda: it_carries(files, SOME_SOURCE_FILE, SOME_FUNCTION, None, None)) \
        .then(_it_was_carried(expected=True))


@pytest.mark.unit
@pytest.mark.parametrize("patch", [
    [A_HEADER, " def record_purchase(", "     account: Account, cents: int", " ) -> Receipt:",
     A_LINE_CHANGED],
    ["@@ -40,4 +40,3 @@ def record_purchase(", "     account: Account, cents: int",
     " ) -> Receipt:", A_LINE_CHANGED],
    [A_HEADER, " def record_purchase(", "     account: Account, cents: int", "-) -> Receipt:",
     "+) -> Receipt | None:"]
], ids=["shown-whole", "opened-in-the-header", "its-closing-line-changed"])
def test_a_function_whose_signature_closes_at_the_margin_is_carried_by_a_line_in_its_body(
        patch: list[str]) -> None:
    # The line that closes a bracket is part of what opened it, however far it is set in.
    Scenario() \
        .given(files := [_a_source_file_with(patch)]) \
        .when(lambda: it_carries(files, SOME_SOURCE_FILE, SOME_FUNCTION, None, None)) \
        .then(_it_was_carried(expected=True))


@pytest.mark.unit
@pytest.mark.parametrize("patch", [
    [A_HEADER, ANOTHER_DEFINITION, "     if record_purchase(account, -cents):",
     "-        account.month -= cents"],
    [A_HEADER, ANOTHER_DEFINITION, "     with record_purchase(account, -cents):",
     "-        account.month -= cents"],
    [A_HEADER, ANOTHER_DEFINITION, "-    record_purchase(account, -cents)"],
    [A_HEADER, " def record_purchase_again(account, cents):", A_LINE_CHANGED],
    [A_HEADER, " def undo_record_purchase(account, cents):", A_LINE_CHANGED],
    [A_HEADER, ITS_DEFINITION, "-    # was in cents", "-", "+", "+    # is in cents"]
], ids=["under-a-call-that-opens-a-block", "under-a-call-in-a-with", "a-call-to-it-changed",
        "a-longer-name", "a-name-that-ends-as-it-does", "only-a-comment-in-it"])
def test_a_function_is_not_carried_by_a_line_that_is_not_of_its_definition(
        patch: list[str]) -> None:
    Scenario() \
        .given(files := [_a_source_file_with(patch)]) \
        .when(lambda: it_carries(files, SOME_SOURCE_FILE, SOME_FUNCTION, None, None)) \
        .then(_it_was_carried(expected=False))


@pytest.mark.unit
@pytest.mark.parametrize(("named", "carried"), [
    ("Ledger.record_purchase", True), ("Ledger", True), ("Ledger.refund_purchase", False),
    ("Purchase", False)
], ids=["the-method-with-its-class", "the-class", "another-method", "a-part-of-a-name"])
def test_a_method_and_its_class_are_carried_by_a_line_changed_in_the_method(
        named: str, *, carried: bool) -> None:
    Scenario() \
        .given(files := [_a_source_file_with(
            [A_HEADER, " class Ledger(Purchases):", "     def record_purchase(self, cents):",
             "-        self.month += cents"])]) \
        .when(lambda: it_carries(files, SOME_SOURCE_FILE, named, None, None)) \
        .then(_it_was_carried(expected=carried))


@pytest.mark.unit
@pytest.mark.parametrize("line", [
    "PORT: 6379", "PORT = 6379", "    PORT=6379", "- PORT: 6379", '  "PORT": 6379,',
    "'PORT': 6379", "export PORT=6379", "const PORT = 6379;", "let PORT = 6379;",
    "var PORT = 6379;", "export const PORT = 6379;", "PORT: int = 6379",
    "- name: PORT", '  name: "PORT"', "- name: 'PORT'", '  "name": "PORT",'
], ids=["a-key", "an-assignment", "set-in", "in-a-list", "in-json", "in-single-quotes",
        "exported-by-a-shell", "a-const", "a-let", "a-var", "an-exported-const", "annotated",
        "an-environment-variable", "one-in-quotes", "one-in-single-quotes", "one-in-json"])
def test_a_setting_with_no_states_is_carried_by_a_changed_line_that_sets_it(line: str) -> None:
    Scenario() \
        .given(files := [_a_file_with([A_HEADER, f"-{line}"])]) \
        .when(lambda: it_carries(files, SOME_FILE, "PORT", None, None)) \
        .then(_it_was_carried(expected=True))


@pytest.mark.unit
@pytest.mark.parametrize("line", [
    "import Page", "from pages import Page", "    if isinstance(shown, Page):",
    "    page: Page = the_page()", ") -> Page:", "    page = Page", "    return Page",
    "    Page(title)", "    page = env('Page', 1)", "    Page == shown", "    Page::new()",
    "  title: the Page", "  - Page", "  rename: Page", "  name: the Page",
    "  name: Page title"
], ids=["imported", "imported-from", "asked-after", "an-annotation", "what-is-returned",
        "assigned", "returned", "called", "read-by-its-name", "compared", "a-path-through-it",
        "in-a-value", "in-a-list", "the-value-of-another-key", "at-the-end-of-a-name",
        "at-the-start-of-a-name"])
def test_a_name_with_no_states_is_not_carried_by_a_changed_line_that_only_mentions_it(
        line: str) -> None:
    # Another change that happens to spell it. Credited, a rollback would return a deploy
    # that left what was blamed as it was.
    Scenario() \
        .given(files := [_a_source_file_with([A_HEADER, f"-{line}"])]) \
        .when(lambda: it_carries(files, SOME_SOURCE_FILE, "Page", None, None)) \
        .then(_it_was_carried(expected=False))


@pytest.mark.unit
@pytest.mark.parametrize(("patch", "carried"), [
    ([A_HEADER, " cache:", "-  port: 6379"], True),
    ([A_HEADER, "-cache.port: 6379"], True),
    ([A_HEADER, " queue:", "-  port: 6379"], False),
    ([A_HEADER, "-  url: cache.port"], False)
], ids=["nested", "flat", "under-another-section", "mentioned-whole"])
def test_a_setting_of_a_section_with_no_states_is_carried_by_its_own_line(
        patch: list[str], *, carried: bool) -> None:
    Scenario() \
        .given(files := [_a_file_with(patch)]) \
        .when(lambda: it_carries(files, SOME_FILE, "cache.port", None, None)) \
        .then(_it_was_carried(expected=carried))


@pytest.mark.unit
def test_a_class_that_extends_another_is_carried_by_a_line_changed_in_it() -> None:
    Scenario() \
        .given(files := [_a_source_file_with(
            [A_HEADER, " class Ledger extends Purchases {", "-  months = 12;"])]) \
        .when(lambda: it_carries(files, SOME_SOURCE_FILE, "Ledger", None, None)) \
        .then(_it_was_carried(expected=True))


@pytest.mark.unit
def test_a_section_of_a_values_file_is_no_definition() -> None:
    # A setting named with no states is carried by its own line alone, and a line under
    # it is another setting.
    Scenario() \
        .given(files := [_a_file_with([UNDER_THE_CACHE, "-  ttl: 60", "+  ttl: 90"])]) \
        .when(lambda: it_carries(files, SOME_FILE, "cache", None, None)) \
        .then(_it_was_carried(expected=False))


def _a_file_with(patch: list[str]) -> FileRead:
    return FileRead(path=SOME_FILE, status=FileStatus.MODIFIED, patch=patch)


def _a_source_file_with(patch: list[str]) -> FileRead:
    return FileRead(path=SOME_SOURCE_FILE, status=FileStatus.MODIFIED, patch=patch)


def _it_was_carried(*, expected: bool) -> Assertion[bool]:
    def assertion(carried: object) -> bool:
        if carried is not expected:
            raise AssertionError(
                f"Expected the diff {'to carry' if expected else 'not to carry'} what was "
                f"blamed, and it was read as one that {'does' if carried else 'does not'}."
            )

        return True

    return assertion
