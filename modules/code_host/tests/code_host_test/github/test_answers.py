"""How GitHub's answers are read, and how its failure to give one is said.

GitHub failing, or the way to it, is said in the words it came with. An answer
that cannot be read is found out by Python or by a model, and neither's own words
say what happened: the type stands beside them, or the place in the answer does.
"""

from __future__ import annotations

from typing import Any, Final

import httpx2
import pytest
from argus_testkit.assertions import (
    all_of,
    an_error_was_raised,
    the_answer_was,
    the_error_mentioned,
)
from argus_testkit.scenario import Scenario, attempting
from code_host import RepositoryUnreadable
from code_host.github.answers import GitHubsShape, text_in, what_went_wrong
from pydantic import Field, ValidationError

from code_host_test.framework.assertions import the_logged_chain_left_out

SOME_WORDS = "no route to host"
SOME_PATH = "src/io_shop/spend_summary.py"

# `Final`, because pydantic's mypy plugin reads an alias only as a literal.
A_FIELD: Final = "sha"


class _AnAnswer(GitHubsShape):
    some_id: str = Field(alias=A_FIELD)


def _a_refusal_of(answer: object) -> ValidationError:
    """What reading `answer` as `_AnAnswer` raised."""
    try:
        _AnAnswer.model_validate(answer)
    except ValidationError as error:
        return error

    raise AssertionError(f"Expected {answer!r} to be out of shape, and it was read.")


@pytest.mark.unit
@pytest.mark.parametrize("a_failure", [
    httpx2.ConnectError(SOME_WORDS), httpx2.InvalidURL(SOME_WORDS),
    RepositoryUnreadable(SOME_WORDS)
], ids=["out-of-reach", "no-url", "a-reader-s-own"])
def test_a_failure_with_words_of_its_own_is_said_in_them(a_failure: Exception) -> None:
    Scenario() \
        .when(lambda: what_went_wrong(a_failure)) \
        .then(the_answer_was(SOME_WORDS))


@pytest.mark.unit
def test_a_failure_with_no_words_is_said_by_its_type() -> None:
    Scenario() \
        .when(lambda: what_went_wrong(httpx2.ReadTimeout(""))) \
        .then(the_answer_was(httpx2.ReadTimeout.__name__))


@pytest.mark.unit
@pytest.mark.parametrize(("a_failure", "said"), [
    (KeyError("tree"), "KeyError: 'tree'"),
    (TypeError(SOME_WORDS), f"TypeError: {SOME_WORDS}"),
    (ValueError(SOME_WORDS), f"ValueError: {SOME_WORDS}")
], ids=["a-field-missing", "a-value-of-another-kind", "no-json"])
def test_an_answer_that_could_not_be_read_is_said_with_the_type_of_what_failed(
        a_failure: Exception, said: str) -> None:
    Scenario() \
        .when(lambda: what_went_wrong(a_failure)) \
        .then(the_answer_was(said))


@pytest.mark.unit
@pytest.mark.parametrize(("answer", "place"), [
    ({A_FIELD: None}, A_FIELD), ({}, A_FIELD), ([], "the answer itself")
], ids=["null", "missing", "a-list"])
def test_an_answer_out_of_its_documented_shape_is_said_by_where(answer: object,
                                                                place: str) -> None:
    Scenario() \
        .given(a_refusal := _a_refusal_of(answer)) \
        .when(lambda: what_went_wrong(a_refusal)) \
        .then(the_answer_was(f"GitHub's answer is not in the shape it documents at {place}"))


@pytest.mark.unit
def test_an_answer_out_of_shape_is_logged_without_what_it_held() -> None:
    # A failure is logged with everything that caused it, the model's refusal
    # among it - and that quotes what it was handed unless it is told not to.
    Scenario() \
        .when(lambda: _a_refusal_of({A_FIELD: [SOME_PATH]})) \
        .then(the_logged_chain_left_out(SOME_PATH))


@pytest.mark.unit
def test_the_text_an_entry_holds_is_read_as_it_stands() -> None:
    Scenario() \
        .when(lambda: text_in({"path": SOME_PATH}, "path")) \
        .then(the_answer_was(SOME_PATH))


@pytest.mark.unit
@pytest.mark.parametrize("an_entry", [
    {"path": None}, {}, {"path": 7}, {"path": [SOME_PATH]}, None, "some-entry"
], ids=["null", "missing", "a-number", "a-list", "no-entry", "an-entry-that-is-text"])
def test_an_entry_with_no_text_where_there_is_always_some_is_refused(an_entry: Any) -> None:
    Scenario() \
        .when(attempting(lambda: text_in(an_entry, "path"))) \
        .then(all_of(
            an_error_was_raised(RepositoryUnreadable),
            the_error_mentioned("GitHub's answer has no text for [path]"),
            the_logged_chain_left_out(SOME_PATH)
        ))
