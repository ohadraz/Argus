"""One field of a vendor's answer, read as the text its vendor documents.

Read where it stands rather than through a model, so what refuses it is this: a
field that is missing or holds anything but text, a null among them. A null
turned into text is the word `None`, which names a channel or a commit as well
as any other word does. And a refusal names the field alone, since what an
answer held may be what no log should.
"""

from __future__ import annotations

from typing import Any

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from core import text_under

SOME_FIELD = "channel"
SOME_TEXT = "C-some-channel"


@pytest.mark.unit
@pytest.mark.parametrize("held", [SOME_TEXT, ""], ids=["text", "empty-text"])
def test_a_field_that_holds_text_is_read_as_it_stands(held: str) -> None:
    Scenario() \
        .given(an_answer := {SOME_FIELD: held}) \
        .when(lambda: text_under(an_answer, SOME_FIELD)) \
        .then(the_answer_was(held))


@pytest.mark.unit
@pytest.mark.parametrize("held", [None, 7, True, [SOME_TEXT], {"id": SOME_TEXT}],
                         ids=["null", "a-number", "a-boolean", "a-list", "an-object"])
def test_a_field_that_holds_anything_but_text_is_refused_by_its_name_alone(held: object) -> None:
    Scenario() \
        .given(an_answer := {SOME_FIELD: held}) \
        .when(attempting(lambda: text_under(an_answer, SOME_FIELD))) \
        .then(all_of(
            an_error_was_raised(TypeError),
            the_error_mentioned(f"[{SOME_FIELD}] is {type(held).__name__}, not text"),
            _it_left_out(SOME_TEXT)
        ))


@pytest.mark.unit
def test_a_field_that_is_missing_is_refused_by_its_name() -> None:
    an_answer: dict[str, Any] = {}

    Scenario() \
        .given(an_answer) \
        .when(attempting(lambda: text_under(an_answer, SOME_FIELD))) \
        .then(all_of(
            an_error_was_raised(KeyError),
            the_error_mentioned(SOME_FIELD)
        ))


def _it_left_out(held: str) -> Assertion[BaseException | None]:
    def assertion(error: BaseException | None) -> bool:
        if held in str(error):
            raise AssertionError(
                f"Expected the refusal to leave out what was held, [{held}], got [{error}]."
            )

        return True

    return assertion
