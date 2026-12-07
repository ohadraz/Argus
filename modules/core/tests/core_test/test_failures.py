"""How a failure is said, in a way that is never empty.

Two ways, for two places a failure is caught. One caught as the answer to a
call is said in its own words, written for whoever asked - and by its type
where it has none. One where Argus's own code failed is said with its type as
well: a `KeyError` says only the key it missed. A bare `TimeoutError` says
nothing at all either way, so each says its type rather than an empty string,
or a sentence stopping at its own colon.

A third, for a vendor's answer read in a shape and found out of it: where it
was out of shape, by the answer's own names, and nothing of the reading's own
words - which name its models, and move between its releases.
"""

from __future__ import annotations

from typing import Any, Final

import pytest
from argus_testkit import Scenario, the_answer_was
from core import said_in_its_words, said_with_its_type, where_out_of_shape
from pydantic import BaseModel, Field, ValidationError

SOME_WORDS = "the platform did not answer"
SOME_KEY = "createdAt"

# An answer's own names for its fields, each spelled unlike the field that
# reads it, so a place named by the reading's spelling is told apart.
# `Final`, because pydantic's mypy plugin reads an alias only as a literal.
A_TOP_FIELD: Final = "folderUID"
A_LIST_FIELD: Final = "data"
A_NESTED_FIELD: Final = "from"
SOME_WHOLE = "incident"


class _AStep(BaseModel):
    from_: int = Field(alias=A_NESTED_FIELD)


class _AnAnswer(BaseModel):
    folder_uid: str = Field(alias=A_TOP_FIELD)
    steps: list[_AStep] = Field(alias=A_LIST_FIELD)


def _a_failure_reading(answer: object) -> ValidationError:
    """What reading `answer` as `_AnAnswer` raised."""
    try:
        _AnAnswer.model_validate(answer)
    except ValidationError as error:
        return error

    raise AssertionError(f"Expected {answer!r} to be out of shape, and it was read.")


@pytest.mark.unit
def test_a_failure_with_words_is_said_in_its_words_alone() -> None:
    Scenario() \
        .when(lambda: said_in_its_words(ConnectionError(SOME_WORDS))) \
        .then(the_answer_was(SOME_WORDS))


@pytest.mark.unit
@pytest.mark.parametrize("failure", [TimeoutError(), TimeoutError("  ")],
                         ids=["no-words", "only-blanks"])
def test_a_failure_with_no_words_is_said_in_its_words_by_its_type(
        failure: TimeoutError) -> None:
    Scenario() \
        .when(lambda: said_in_its_words(failure)) \
        .then(the_answer_was(TimeoutError.__name__))


@pytest.mark.unit
def test_a_failure_with_words_is_said_by_its_type_and_its_words() -> None:
    # `!r` because a `KeyError` says its key as Python spells it, quotes and all.
    Scenario() \
        .when(lambda: said_with_its_type(KeyError(SOME_KEY))) \
        .then(the_answer_was(f"{KeyError.__name__}: {SOME_KEY!r}"))


@pytest.mark.unit
@pytest.mark.parametrize("failure", [TimeoutError(), TimeoutError("  ")],
                         ids=["no-words", "only-blanks"])
def test_a_failure_with_no_words_is_said_by_its_type_alone(failure: TimeoutError) -> None:
    Scenario() \
        .when(lambda: said_with_its_type(failure)) \
        .then(the_answer_was(TimeoutError.__name__))


@pytest.mark.unit
def test_each_place_out_of_shape_is_named_by_the_answers_own_path() -> None:
    # The top field left out, and the second of two steps out of shape: the
    # first is read, so it is no place.
    dont_care_seconds = 600
    some_time_that_is_no_number = "soon"
    some_step_in_shape = {A_NESTED_FIELD: dont_care_seconds}
    some_step_out_of_shape = {A_NESTED_FIELD: some_time_that_is_no_number}
    some_steps: list[dict[str, Any]] = [some_step_in_shape, some_step_out_of_shape]
    the_step_out_of_shape = some_steps.index(some_step_out_of_shape)

    Scenario() \
        .given(a_failure := _a_failure_reading({A_LIST_FIELD: some_steps})) \
        .when(lambda: where_out_of_shape(a_failure, SOME_WHOLE)) \
        .then(the_answer_was(
            f"{A_TOP_FIELD}, {A_LIST_FIELD}.{the_step_out_of_shape}.{A_NESTED_FIELD}"))


@pytest.mark.unit
def test_an_answer_out_of_shape_as_a_whole_is_named_by_what_it_is() -> None:
    some_answer_that_is_no_object = [A_TOP_FIELD]

    Scenario() \
        .given(a_failure := _a_failure_reading(some_answer_that_is_no_object)) \
        .when(lambda: where_out_of_shape(a_failure, SOME_WHOLE)) \
        .then(the_answer_was(f"the {SOME_WHOLE} itself"))


@pytest.mark.unit
def test_a_place_out_of_shape_twice_is_named_once() -> None:
    # Any error type pydantic knows that takes no context, and any input.
    dont_care_error_type = "missing"
    dont_care_input: dict[str, Any] = {}

    Scenario() \
        .given(a_failure := ValidationError.from_exception_data(_AnAnswer.__name__, [
            {"type": dont_care_error_type, "loc": (A_TOP_FIELD,), "input": dont_care_input},
            {"type": dont_care_error_type, "loc": (A_TOP_FIELD,), "input": dont_care_input}
        ])) \
        .when(lambda: where_out_of_shape(a_failure, SOME_WHOLE)) \
        .then(the_answer_was(A_TOP_FIELD))
