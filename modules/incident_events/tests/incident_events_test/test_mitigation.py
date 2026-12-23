"""What the Mitigator's events refuse to carry.

Where an event carries a word from a vocabulary this system already names, it
carries the value rather than the spelling: a reader that has to know which of
four words means "it worked" is a reader that will one day match none of them.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, attempting
from core import new_id
from incident_events import ActionRefused, VerdictReached

from incident_events_test.framework.assertions import it_was_refused


@pytest.mark.unit
def test_a_verdict_is_one_of_the_answers_mitigation_gives() -> None:
    # The vocabulary already has a name in this codebase. Carried as the value,
    # an outcome nobody defined is refused where it is published rather than
    # reaching a page that compares spellings and quietly matches none of them.
    some_word_that_is_not_a_verdict = "probably"

    Scenario() \
        .given(some_word_that_is_not_a_verdict) \
        .when(attempting(lambda: VerdictReached.model_validate({
            "incident_id": new_id(),
            "hypothesis_id": None,
            "outcome": some_word_that_is_not_a_verdict
        }))) \
        .then(it_was_refused())


@pytest.mark.unit
def test_a_refusal_is_one_of_the_reasons_the_gate_gives() -> None:
    # Two rejections reach the same status for different reasons - nothing to
    # do at all, or something to do that could not be undone - and a reader has
    # to know which. Carried as the value, a third reason nobody defined is
    # refused here rather than reaching a page that matches no case.
    some_word_that_is_not_a_refusal = "vibes"

    Scenario() \
        .given(some_word_that_is_not_a_refusal) \
        .when(attempting(lambda: ActionRefused.model_validate({
            "incident_id": new_id(),
            "hypothesis_id": new_id(),
            "refusal": some_word_that_is_not_a_refusal
        }))) \
        .then(it_was_refused())
