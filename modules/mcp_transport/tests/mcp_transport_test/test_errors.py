"""What of a refusal crosses the wire: all of it, read back on the far side as the
value it was on this one."""

from __future__ import annotations

import pytest
from argus_testkit.assertions import Assertion, the_answer_was
from argus_testkit.scenario import Scenario
from mitigation_contract import (
    AcceleratorPinUndo,
    ChangeRefusal,
    DeploymentRef,
    DeploymentRollbackUndo,
    UndoDescriptor,
    a_refusal_saying_what_it_left,
    an_unreachable_platform,
)

# The platform the double's refusal names. A value the test owns rather than the
# production spelling imported, because what is asserted is that whatever the
# tier names travels intact - not that both sides agree with one constant.
PLATFORM = "some-deployment-platform"


# What the double leaves behind when it loses the platform mid-action, and the
# words it says about it. A real descriptor rather than an invented shape,
# because what is asserted is that this exact value survives the crossing - and a
# shape production never produces would prove nothing about the one it does.
WHAT_THE_TIER_SAID = "stopped answering after reconciliation was suspended"
WHAT_WAS_LEFT_BEHIND = DeploymentRollbackUndo(
    application="some-application",
    was_on=DeploymentRef(id="41", revision="0f1e2d3"),
    rolled_back_to=DeploymentRef(id="40", revision="9e8d7c6"),
    was_reconciling_itself=True
)


@pytest.mark.unit
def test_a_descriptor_recording_that_there_was_nothing_before_survives_the_crossing(
) -> None:
    # "There was no pin" is a fact a descriptor records, in a field with no
    # default. Encoded as though it were absent, the descriptor stops parsing on
    # the far side, and a suspension it records arrives as nothing left behind -
    # an application sitting un-reconciled that no withdrawal will put back.
    left_behind = AcceleratorPinUndo(
        application="some-application",
        was_pinned_to=None,
        pinned_to="some-card",
        was_reconciling_itself=True
    )

    Scenario() \
        .given(left_behind) \
        .when(lambda: _across_the_wire(
            an_unreachable_platform(PLATFORM, WHAT_THE_TIER_SAID, left_behind)
        ).left_behind) \
        .then(_it_came_back_as(left_behind))


@pytest.mark.unit
def test_a_refusal_crosses_the_wire_whole() -> None:
    # Read back on the far side as the value it was on this one: its kind, its
    # words and what it left behind - the caller acts on all three.
    refusal = a_refusal_saying_what_it_left(WHAT_THE_TIER_SAID, WHAT_WAS_LEFT_BEHIND)

    Scenario() \
        .given(refusal) \
        .when(lambda: _across_the_wire(refusal)) \
        .then(the_answer_was(refusal))


def _across_the_wire(refusal: ChangeRefusal) -> ChangeRefusal:
    """`refusal` as the far side reads it: written as JSON, as a server answers
    with it, and read back from that."""
    return ChangeRefusal.model_validate_json(refusal.model_dump_json())


def _it_came_back_as(
    expected: UndoDescriptor
) -> Assertion[UndoDescriptor | None]:
    def assertion(read_back: UndoDescriptor | None) -> bool:
        if read_back != expected:
            raise AssertionError(
                f"Expected {expected!r} to be read back as itself, and it was read "
                f"back as {read_back!r}."
            )

        return True

    return assertion
