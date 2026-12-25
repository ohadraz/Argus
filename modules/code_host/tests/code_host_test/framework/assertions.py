"""Assertions the suites of the code host share."""

from __future__ import annotations

import traceback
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


def the_logged_chain_left_out(held: str) -> Assertion[Exception | None]:
    """Asserts that the failure, logged with everything that caused it, says
    nothing of `held`: what an answer held is not for a log."""
    def assertion(error: Exception | None) -> bool:
        logged = "".join(traceback.format_exception(error)) if error is not None else ""

        if held in logged:
            raise AssertionError(f"Expected the logged failure to leave out [{held}], got {logged}")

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
