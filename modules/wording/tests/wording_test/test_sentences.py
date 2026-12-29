"""A saying's first letter, raised where a sentence opens and lowered where it goes on.

An action's line is said on its own in one place and after who did it in another, and
the two read as one action only where nothing but that letter differs.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from wording import as_a_sentence_goes_on, as_a_sentence_opens


@pytest.mark.unit
@pytest.mark.parametrize(("said", "opening"), [
    pytest.param("deploys were not read", "Deploys were not read", id="lowered"),
    pytest.param("Deploys were not read", "Deploys were not read", id="raised-already"),
    pytest.param("the flag Checkout-V2", "The flag Checkout-V2", id="a-name-further-in"),
    pytest.param("3 pods started", "3 pods started", id="a-number"),
    pytest.param("", "", id="nothing-said")
])
def test_a_saying_opens_a_sentence_with_its_first_letter_raised(said: str, opening: str) -> None:
    Scenario() \
        .when(
            lambda: as_a_sentence_opens(said)
        ) \
        .then(
            the_answer_was(opening)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("said", "going_on"), [
    pytest.param("Reverted the flag", "reverted the flag", id="raised"),
    pytest.param("reverted the flag", "reverted the flag", id="lowered-already"),
    pytest.param("Reverted Checkout-V2", "reverted Checkout-V2", id="a-name-further-in"),
    pytest.param("3 pods started", "3 pods started", id="a-number"),
    pytest.param("", "", id="nothing-said")
])
def test_a_saying_goes_on_in_a_sentence_with_its_first_letter_lowered(
    said: str, going_on: str
) -> None:
    Scenario() \
        .when(
            lambda: as_a_sentence_goes_on(said)
        ) \
        .then(
            the_answer_was(going_on)
        )
