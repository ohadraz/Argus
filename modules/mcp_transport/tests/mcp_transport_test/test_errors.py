"""What a refused call says of itself: its words to whoever reads it, and what it
speaks for and carries to whoever answers the call with it."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest
from argus_testkit.assertions import Assertion
from argus_testkit.scenario import Scenario
from mcp_transport import ArgumentUndeclared, CallRefused, RefusedFor

SOME_WORDS = "some-application is as it was"
WHAT_IS_CARRIED = {"some-field": "some-value"}


@pytest.mark.unit
@pytest.mark.parametrize("speaks_for", RefusedFor, ids=str)
def test_a_refusal_says_its_words_and_keeps_what_it_speaks_for_and_carries(
    speaks_for: RefusedFor
) -> None:
    # Its message is what a log line and a span say of the call.
    Scenario() \
        .when(lambda: CallRefused(SOME_WORDS, speaks_for=speaks_for,
                                  carried=WHAT_IS_CARRIED)) \
        .then(_it_is_a_refusal(SOME_WORDS, speaks_for, WHAT_IS_CARRIED))


@pytest.mark.unit
def test_an_argument_undeclared_is_a_refusal_of_that_call_carrying_nothing() -> None:
    # A tool never asked says nothing of the estate, nor of the run.
    Scenario() \
        .when(lambda: ArgumentUndeclared(SOME_WORDS)) \
        .then(_it_is_a_refusal(SOME_WORDS, RefusedFor.THAT_CALL, None))


def _it_is_a_refusal(words: str,
                     speaks_for: RefusedFor,
                     carried: Mapping[str, Any] | None) -> Assertion[CallRefused]:
    expected = (words, speaks_for, carried)

    def assertion(refusal: CallRefused) -> bool:
        said = (str(refusal), refusal.speaks_for, refusal.carried)

        if said != expected:
            raise AssertionError(f"Expected the refusal's (words, speaks_for, carried) to be "
                                 f"{expected!r}, and they were {said!r}.")

        return True

    return assertion
