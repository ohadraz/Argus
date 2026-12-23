"""What a synopsis is read at, unless its caller says otherwise.

What is read, and what is made of it, is `component/test_gathering.py`'s - where
a case hands in a moment of its own to see that it was used. This holds the one
thing those cases cannot: that a caller who hands in nothing reads at one moment.
"""

from __future__ import annotations

import inspect

import pytest
from argus_testkit import Assertion, Scenario
from orchestrator.gathering import write_synopsis_for
from postgres import at_one_moment

# The parameter a synopsis is handed its moment by.
READING_AT = "reading_at"


@pytest.mark.unit
def test_a_synopsis_reads_at_one_moment_unless_handed_another() -> None:
    Scenario() \
        .when(
            lambda: inspect.signature(write_synopsis_for).parameters[READING_AT].default
        ) \
        .then(
            _it_is(at_one_moment)
        )


def _it_is(expected: object) -> Assertion[object]:
    def assertion(found: object) -> bool:
        if found is not expected:
            raise AssertionError(
                f"Expected a synopsis to be read at [{expected}] unless handed another, and "
                f"it is read at [{found}]."
            )

        return True

    return assertion
