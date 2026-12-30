"""Assertions about a `Hypothesis`, shared by every tier that produces one.

These live here rather than in `argus_testkit` because they know Argus's
domain. The testkit is deliberately generic - `all_of`, `eventually`,
`an_error_was_raised` would read the same in any project - and giving it an
import of `core` would make the test machinery depend on the thing under
test.
"""

from __future__ import annotations

from argus_testkit.assertions import Assertion
from investigation_contract import FailureMode, Hypothesis


def the_cause_was_identified_as(expected_cause: FailureMode) -> Assertion[Hypothesis]:
    def assertion(hypothesis: Hypothesis) -> bool:
        actual_cause = hypothesis.failure_mode

        if actual_cause != expected_cause:
            raise AssertionError(
                f"Expected cause [{expected_cause}], got [{actual_cause}]. "
                f"Model said: {hypothesis.summary}"
            )

        return True

    return assertion


def some_confidence_was_given() -> Assertion[Hypothesis]:
    def assertion(hypothesis: Hypothesis) -> bool:
        if hypothesis.confidence is None:
            raise AssertionError("Expected some confidence, got [None].")

        return True

    return assertion
