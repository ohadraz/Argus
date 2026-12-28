"""Several names in one sentence, joined as a person joins them.

The page, the briefs, the pull request and an answer in the thread each name
several things at once - files, minutes, figures, signals. Joined in one place,
a list reads the same wherever it is said.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from argus_testkit import Scenario, the_answer_was
from narration import said_as_a_list


@pytest.mark.unit
@pytest.mark.parametrize(("names", "said"), [
    pytest.param(["a"], "a", id="one-is-said-alone"),
    pytest.param(["a", "b"], "a and b", id="two-take-no-comma"),
    pytest.param(["a", "b", "c"], "a, b and c", id="three-take-none-before-the-last"),
    pytest.param(("a", "b", "c", "d"), "a, b, c and d", id="four")
])
def test_names_are_said_as_a_sentence_lists_them(names: Sequence[str], said: str) -> None:
    Scenario() \
        .when(
            lambda: said_as_a_list(names)
        ) \
        .then(
            the_answer_was(said)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("names", "said"), [
    pytest.param(["a"], "a", id="one-is-said-alone"),
    pytest.param(["a", "b"], "a or b", id="two"),
    pytest.param(["a", "b", "c"], "a, b or c", id="three")
])
def test_names_any_one_of_which_will_do_are_joined_by_or(names: list[str], said: str) -> None:
    Scenario() \
        .when(
            lambda: said_as_a_list(names, joined_by="or")
        ) \
        .then(
            the_answer_was(said)
        )


@pytest.mark.unit
def test_a_name_with_a_comma_of_its_own_is_said_as_it_is() -> None:
    # A measure or a quoted line can hold one. It is a name all the same, and
    # nothing here rewrites what it was handed.
    some_names = ["its rule waiting 1m, unread", "its evaluation"]

    Scenario() \
        .when(
            lambda: said_as_a_list(some_names)
        ) \
        .then(
            the_answer_was("its rule waiting 1m, unread and its evaluation")
        )
