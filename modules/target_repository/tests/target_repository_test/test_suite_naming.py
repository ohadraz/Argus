"""Which of a repository's files are tests, by the names its suite is collected
under.

One rule in one place, because Code-Fix asks it of a patch it is sent and the
read tier asks it of a patch whose fields it reads, and two copies of it are two
chances to disagree. The names are the repository's to choose, so they are a value
handed to both rather than a rule written into either.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, an_error_was_raised, attempting, the_answer_was
from target_repository import PYTEST_COLLECTS, SuiteNaming


@pytest.mark.unit
@pytest.mark.parametrize(("path", "is_a_test"), [
    ("tests/io_shop/test_spend_summary.py", True),
    ("tests/io_shop/spend_summary_test.py", True),
    ("test_spend_summary.py", True),
    ("tests/io_shop/conftest.py", False),
    ("src/io_shop/spend_summary.py", False),
    ("tests/io_shop/test_data.json", False),
    ("tests/io_shop/Test_spend_summary.py", False),
    ("test_support/ledger.py", False)
], ids=["test-prefix", "test-suffix", "at-the-root", "conftest", "source", "not-python",
        "another-case", "a-directory-named-so"])
def test_a_test_is_known_by_the_name_pytest_collects_it_under(
    path: str, *, is_a_test: bool
) -> None:
    Scenario() \
        .given(
            naming := SuiteNaming(PYTEST_COLLECTS)
        ) \
        .when(
            lambda: naming.is_a_test_file(path)
        ) \
        .then(
            the_answer_was(is_a_test)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("path", "is_a_test"), [
    ("tests/io_shop/check_spend_summary.py", True),
    ("tests/io_shop/test_spend_summary.py", False)
], ids=["as-the-suite-names-them", "as-pytest-would"])
def test_a_suite_named_another_way_has_its_own_tests_and_no_others(
    path: str, *, is_a_test: bool
) -> None:
    Scenario() \
        .given(
            naming := SuiteNaming(("check_*.py",))
        ) \
        .when(
            lambda: naming.is_a_test_file(path)
        ) \
        .then(
            the_answer_was(is_a_test)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("path", "is_a_test"), [
    ("checks/spend_summary.py", True),
    ("services/billing/checks/spend_summary.py", True),
    ("src/io_shop/spend_summary.py", False),
    ("spot_checks/spend_summary.py", False),
    ("spend_summary.py", False)
], ids=["at-the-root", "deeper", "another-directory", "a-directory-ending-so",
        "in-no-directory"])
def test_a_pattern_that_names_a_directory_is_asked_of_the_whole_path(
    path: str, *, is_a_test: bool
) -> None:
    # As pytest asks it: a pattern holding a `/` is matched against where the file
    # is, at any depth, and one holding none against the file's name alone.
    Scenario() \
        .given(
            naming := SuiteNaming(("checks/*.py",))
        ) \
        .when(
            lambda: naming.is_a_test_file(path)
        ) \
        .then(
            the_answer_was(is_a_test)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("pattern", "path"), [
    ("**/check_*.py", "check_spend_summary.py"),
    ("**/check_*.py", "src/io_shop/check_spend_summary.py"),
    ("*/checks/*.py", "checks/spend_summary.py")
], ids=["any-directory-at-the-root", "any-directory-deeper", "a-directory-above-the-named-one"])
def test_a_pattern_that_asks_for_a_directory_above_finds_the_one_checked_out_into(
    pattern: str, path: str
) -> None:
    # Pytest matches where a file is on its machine, so a file at the repository's
    # root is still in a directory.
    a_test = True

    Scenario() \
        .given(
            naming := SuiteNaming((pattern,))
        ) \
        .when(
            lambda: naming.is_a_test_file(path)
        ) \
        .then(
            the_answer_was(a_test)
        )


@pytest.mark.unit
def test_a_pattern_that_asks_for_a_directory_of_one_letter_finds_no_other() -> None:
    # The directory a repository is checked out into has a name nobody here knows, so
    # one that says how long it is is not answered by it: every file would be a test,
    # and no patch would be sent back for want of one.
    not_a_test = False

    Scenario() \
        .given(
            naming := SuiteNaming(("?/*.py",))
        ) \
        .when(
            lambda: naming.is_a_test_file("src/io_shop/spend_summary.py")
        ) \
        .then(
            the_answer_was(not_a_test)
        )


@pytest.mark.unit
def test_a_new_test_is_named_by_the_first_of_the_patterns() -> None:
    the_first = "check_*.py"

    Scenario() \
        .given(
            naming := SuiteNaming((the_first, "*_check.py"))
        ) \
        .when(
            lambda: naming.a_new_test_is_named
        ) \
        .then(
            the_answer_was(the_first)
        )


@pytest.mark.unit
def test_a_naming_that_holds_no_pattern_is_refused() -> None:
    # Nothing would ever be a test, so every fix to code would be sent back for
    # want of one until its budget ran out.
    Scenario() \
        .when(
            attempting(lambda: SuiteNaming(()))
        ) \
        .then(
            an_error_was_raised(ValueError)
        )


@pytest.mark.unit
@pytest.mark.parametrize("matches_nothing", [
    "",
    "  ",
    "/checks/*.py",
    "checks/",
    "checks//*.py",
    "./checks/*.py",
    "../checks/*.py",
    " check_*.py",
    "check_*.py ",
    "checks\\*.py"
], ids=["empty", "blank", "from-the-root", "a-directory-alone", "a-part-left-empty",
        "from-here", "from-above", "a-space-before", "a-space-after", "a-backslash"])
def test_a_pattern_no_file_could_match_is_refused(matches_nothing: str) -> None:
    # Beside one that does match, because that is where it would go unseen: the
    # suite would be known by the other alone.
    Scenario() \
        .when(
            attempting(lambda: SuiteNaming(("check_*.py", matches_nothing)))
        ) \
        .then(
            an_error_was_raised(ValueError)
        )
