"""How long a process waits for the write tier's answer, as it is configured.

The wait is bounded, and the bound is asked from both sides: a wait of nothing is
refused, and the shortest wait above it is kept as it was given. Read from what a case
hands over alone, never from the environment the suite runs in or a developer's `.env`,
either of which could hold a value for the field.
"""

from __future__ import annotations

import math
from datetime import timedelta

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from mitigation_contract import A_CHANGE_TAKES_AT_MOST
from pydantic import ValidationError
from write_mcp_client import WriteMcpWait

# The wait's bound as it is declared, mirrored rather than read off the field: where the
# line is drawn is the claim.
THE_WAIT_FLOOR = 0.0  # write_mcp_answered_within_seconds: gt
THE_WAIT = "write_mcp_answered_within_seconds"


@pytest.mark.unit
def test_a_client_waits_for_the_write_tier_longer_than_a_change_may_take() -> None:
    # Given up on sooner, a restart that is still being made is handed to a person as
    # one whose answer was lost.
    Scenario() \
        .when(lambda: as_handed(WriteMcpWait)().write_mcp_answered_within_seconds) \
        .then(_it_is_longer_than(A_CHANGE_TAKES_AT_MOST))


@pytest.mark.unit
def test_a_wait_of_nothing_for_the_write_tier_s_answer_is_refused() -> None:
    # A caller that waits no time for an answer takes every call to be lost the moment it
    # is sent.
    Scenario() \
        .given(THE_WAIT_FLOOR) \
        .when(attempting(
            lambda: as_handed(WriteMcpWait).model_validate({THE_WAIT: THE_WAIT_FLOOR})
        )) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(THE_WAIT)
        ))


@pytest.mark.unit
def test_the_shortest_wait_for_the_write_tier_s_answer_is_kept() -> None:
    # The boundary the refusal above is drawn at, from the side a deployment may choose:
    # the nearest value above it.
    Scenario() \
        .given(at_its_edge := math.nextafter(THE_WAIT_FLOOR, math.inf)) \
        .when(lambda: as_handed(WriteMcpWait).model_validate(
            {THE_WAIT: at_its_edge}).write_mcp_answered_within_seconds) \
        .then(the_answer_was(at_its_edge))


def _it_is_longer_than(a_change: timedelta) -> Assertion[float]:
    def assertion(waits_seconds: float) -> bool:
        if waits_seconds <= a_change.total_seconds():
            raise AssertionError(
                f"Expected a client to wait longer than the [{a_change.total_seconds()}] "
                f"seconds a change may take, and it waits [{waits_seconds}]."
            )

        return True

    return assertion
