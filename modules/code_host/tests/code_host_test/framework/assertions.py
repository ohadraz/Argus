"""Assertions the suites of the code host share."""

from __future__ import annotations

from typing import Any

from argus_testkit.assertions import Assertion


def github_was_asked(sent_by: Any, *, times: int) -> Assertion[Any]:
    """Asserts how many requests reached GitHub, by the double that took them."""
    def assertion(_: Any) -> bool:
        if sent_by.call_count != times:
            raise AssertionError(
                f"Expected GitHub asked [{times}] times, it was asked [{sent_by.call_count}]."
            )

        return True

    return assertion


def the_error_did_not_mention(unwanted: str) -> Assertion[Exception | None]:
    """Asserts that the error raised left `unwanted` out of its message - the
    other half of `the_error_mentioned`, for a failure whose words are part of
    what is being tested."""
    def assertion(error: Exception | None) -> bool:
        if error is not None and unwanted in str(error):
            raise AssertionError(f"Expected the error not to mention [{unwanted}], got [{error}].")

        return True

    return assertion
