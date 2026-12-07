"""The lines a dry run of a cell wrapped its text into.

The PDF library types a dry run's answer as one union whatever it was asked
for, and only its word says the lines come back as lines. Anything else is
said by name rather than asserted, since an `assert` is gone under
`python -O` and a tuple counted as lines measures a height wrong, silently.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, an_error_was_raised, attempting
from postmortem_rendering.wrapping import NotWrappedLines, the_lines_wrapped

SOME_LINES = ["some line", "some other line"]
# What the library answers a dry run asked whether the text breaks the page.
A_PAGE_BREAK_ANSWER = True
# What it answers beside that flag when also asked the wrapped text's height.
SOME_HEIGHT = 12.5


@pytest.mark.unit
def test_the_lines_a_dry_run_answered_with_are_handed_back_as_they_came() -> None:
    Scenario() \
        .given(
            an_answer := list(SOME_LINES)
        ) \
        .when(
            lambda: the_lines_wrapped(an_answer)
        ) \
        .then(
            _the_lines_are(SOME_LINES)
        )


@pytest.mark.unit
@pytest.mark.parametrize("answer", [A_PAGE_BREAK_ANSWER, (A_PAGE_BREAK_ANSWER, SOME_HEIGHT),
                                    [A_PAGE_BREAK_ANSWER]],
                         ids=["a-flag", "a-tuple", "a-list-holding-a-flag"])
def test_a_dry_run_answering_with_anything_but_lines_is_said_by_name(answer: object) -> None:
    Scenario() \
        .when(
            attempting(lambda: the_lines_wrapped(answer))
        ) \
        .then(
            an_error_was_raised(NotWrappedLines)
        )


def _the_lines_are(expected: list[str]) -> Assertion[list[str]]:
    def assertion(lines: list[str]) -> bool:
        if lines != expected:
            raise AssertionError(f"Expected the lines {expected}, got {lines}.")

        return True

    return assertion
