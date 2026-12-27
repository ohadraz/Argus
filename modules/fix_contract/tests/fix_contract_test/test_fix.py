"""What a search of the source answers, held to always answering something."""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, all_of, an_error_was_raised, attempting, the_error_mentioned
from fix_contract import SourceSearched


@pytest.mark.unit
def test_an_answer_of_nothing_to_search_that_does_not_say_why_is_refused() -> None:
    # Whoever asked would be handed nothing at all, which a model reads as a tool
    # that failed and asks again.
    Scenario() \
        .when(attempting(lambda: SourceSearched(found=None))) \
        .then(all_of(an_error_was_raised(ValueError),
                     the_error_mentioned("nothing to search says why")))
