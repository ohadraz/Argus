"""Whether anybody still wants an incident worked on, for a loop nobody can
stop."""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario
from core.still_wanted import wanted_throughout


@pytest.mark.unit
def test_a_loop_nobody_stops_is_wanted_throughout() -> None:
    # The default every loop starts with, so a caller that has no way of
    # stopping one - a script, the eval, a test about something else - gets a
    # loop that runs to its own bounds, as it did before anything could ask.
    Scenario() \
        .when(
            lambda: wanted_throughout()
        ) \
        .then(
            _it_answered_wanted()
        )


def _it_answered_wanted() -> Assertion[bool]:
    def assertion(wanted: object) -> bool:
        if wanted is not True:
            raise AssertionError(
                f"Expected a loop nobody stops to be wanted, got [{wanted!r}]."
            )

        return True

    return assertion
