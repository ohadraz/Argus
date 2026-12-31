"""The steps a stored refusal is brought up through, wherever one is stored.

Each marks a reason a refusal came to be able to give, or lost, so that the reader of
the release before waits instead of failing. None of them changes the row.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario
from core.stored import Stored, Upcaster
from mitigation_contract import (
    from_before_a_blamed_deploy_was_compared,
    from_before_a_ceiling_refused,
    from_before_a_change_of_who_gets_a_flag_refused,
    from_before_a_newer_deploy_refused,
    with_no_action_tried_too_often,
    with_no_flag_changed_only_since,
    with_no_metrics_unread,
    with_no_record_unread,
    with_no_service_back_first,
)


@pytest.mark.unit
@pytest.mark.parametrize("step", [
    with_no_record_unread,
    with_no_metrics_unread,
    with_no_flag_changed_only_since,
    with_no_service_back_first,
    from_before_a_newer_deploy_refused,
    with_no_action_tried_too_often,
    from_before_a_blamed_deploy_was_compared,
    from_before_a_ceiling_refused,
    from_before_a_change_of_who_gets_a_flag_refused
], ids=["a-record", "the-metrics", "a-flag-changed-since", "the-service-back", "a-newer-deploy",
        "tried-too-often", "a-blamed-deploy", "a-ceiling", "who-gets-a-flag"])
def test_a_refusal_stored_before_a_reason_was_one_is_passed_on_as_it_stands(
        step: Upcaster) -> None:
    some_refusal: Stored = {"refusal": "not-a-generic-mitigation"}

    Scenario() \
        .given(some_refusal) \
        .when(lambda: step(some_refusal)) \
        .then(_it_is_the_very(some_refusal))


def _it_is_the_very(stored: Stored) -> Assertion[Stored]:
    def assertion(stepped: Stored) -> bool:
        if stepped is not stored:
            raise AssertionError(f"Expected the row itself, {stored!r}, got {stepped!r}.")

        return True

    return assertion
