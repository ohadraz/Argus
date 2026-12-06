"""How a failure is said where its type is part of the account.

A crash's own words are often no account on their own: a `KeyError` says only
the key it missed, and a bare `TimeoutError` says nothing at all. Said with its
type, each reads as what happened - and never as an empty string, or as a
sentence stopping at its own colon.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from core import said_with_its_type


@pytest.mark.unit
def test_a_failure_with_words_is_said_by_its_type_and_its_words() -> None:
    # The quotes are the key's own: a `KeyError` says its key as Python spells it.
    Scenario() \
        .when(lambda: said_with_its_type(KeyError("createdAt"))) \
        .then(the_answer_was("KeyError: 'createdAt'"))


@pytest.mark.unit
@pytest.mark.parametrize("failure", [TimeoutError(), TimeoutError("  ")],
                         ids=["no-words", "only-blanks"])
def test_a_failure_with_no_words_is_said_by_its_type_alone(failure: TimeoutError) -> None:
    Scenario() \
        .when(lambda: said_with_its_type(failure)) \
        .then(the_answer_was("TimeoutError"))
