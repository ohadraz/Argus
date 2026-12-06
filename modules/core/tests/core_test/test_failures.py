"""How a failure is said, in a way that is never empty.

Two ways, for two places a failure is caught. One caught as the answer to a
call is said in its own words, written for whoever asked - and by its type
where it has none. One where Argus's own code failed is said with its type as
well: a `KeyError` says only the key it missed. A bare `TimeoutError` says
nothing at all either way, so each says its type rather than an empty string,
or a sentence stopping at its own colon.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from core import said_in_its_words, said_with_its_type

SOME_WORDS = "the platform did not answer"
SOME_KEY = "createdAt"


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
