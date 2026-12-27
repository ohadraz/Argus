"""What a channel answered one of the model's calls with, before the dispatcher
settles it.

Only what several channels' suites hold alike: that the answer went to the model
as evidence, what it says, and that a channel with no window records no reading.
"""

from __future__ import annotations

from argus_testkit import Assertion
from investigation_agent.tools.results import Served


def it_was_served() -> Assertion[Served]:
    def assertion(answer: Served) -> bool:
        if answer.result.failed:
            raise AssertionError(
                f"Expected the call to be served as evidence, and it came back "
                f"marked failed: {answer.result.content}"
            )

        return True

    return assertion


def the_answer_mentions(expected: str) -> Assertion[Served]:
    def assertion(answer: Served) -> bool:
        if expected not in answer.result.content:
            raise AssertionError(
                f"Expected the answer to mention [{expected}], and what the "
                f"model is shown is: {answer.result.content}"
            )

        return True

    return assertion


def nothing_was_recorded_as_read() -> Assertion[Served]:
    def assertion(answer: Served) -> bool:
        if answer.reading is not None:
            raise AssertionError(
                f"Expected no reading for a channel with no window, and one was "
                f"recorded: {answer.reading}."
            )

        return True

    return assertion
