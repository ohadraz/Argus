"""What the write tier's refusals are to the transport that carries them.

Which kind speaks for what decides whether a change is asked for again and whether a walk
stops, so it is written out here for every kind and never read off the code under test.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

import pytest
from argus_testkit.assertions import Assertion, all_of, the_answer_was
from argus_testkit.scenario import Scenario
from mcp_transport import ArgumentUndeclared, CallRefused, RefusedFor
from mitigation_contract import (
    ChangeRefusal,
    ChangeRefusalKind,
    ChangeRefused,
    DeploymentRef,
    DeploymentRollbackUndo,
    a_change_made_since,
    a_lost_run,
    a_refusal_saying_what_it_left,
    an_exhausted_action,
    an_unreachable_platform,
    with_what_it_left,
)
from write_mcp_server.refusal_on_the_wire import refusal_on_the_wire

SOME_WORDS = "the platform said no"
SOME_SUSPENSION = DeploymentRollbackUndo(
    service="some-application",
    was_on=DeploymentRef(id="41", revision="0f1e2d3"),
    rolled_back_to=DeploymentRef(id="40", revision="9e8d7c6"),
    was_reconciling_itself=True,
    deployed_as=None
)

# One refusal of each kind, saying everything its kind can.
A_REFUSAL_OF: Final[Mapping[ChangeRefusalKind, ChangeRefusal]] = {
    refusal.kind: refusal for refusal in (
        a_lost_run(SOME_WORDS),
        an_exhausted_action(SOME_WORDS),
        an_unreachable_platform("some-deployment-platform", SOME_WORDS, SOME_SUSPENSION),
        a_change_made_since(SOME_WORDS, SOME_SUSPENSION, performed=True),
        a_refusal_saying_what_it_left(SOME_WORDS, SOME_SUSPENSION),
        with_what_it_left(SOME_WORDS, SOME_SUSPENSION)
    )
}

# A lost run is lost over every session and at every asking. A change somebody made since
# was read after whatever an earlier asking did, so it answers for that asking too. Every
# other refusal says only what the asking it answered came to.
WHAT_EACH_SPEAKS_FOR: Final[Mapping[ChangeRefusalKind, RefusedFor]] = {
    ChangeRefusalKind.RUN_LOST: RefusedFor.THE_RUN,
    ChangeRefusalKind.CHANGED_SINCE: RefusedFor.THE_ESTATE,
    ChangeRefusalKind.EXHAUSTED: RefusedFor.THAT_CALL,
    ChangeRefusalKind.PLATFORM_UNREACHABLE: RefusedFor.THAT_CALL,
    ChangeRefusalKind.LEFT_BEHIND_KNOWN: RefusedFor.THAT_CALL,
    ChangeRefusalKind.UNACCOUNTED: RefusedFor.THAT_CALL
}


@pytest.mark.unit
@pytest.mark.parametrize("kind", ChangeRefusalKind, ids=str)
def test_a_refused_change_is_carried_whole_and_says_what_it_speaks_for(
    kind: ChangeRefusalKind
) -> None:
    refusal = A_REFUSAL_OF[kind]

    Scenario() \
        .when(lambda: refusal_on_the_wire(ChangeRefused(refusal))) \
        .then(all_of(
            _it_says(refusal.words),
            _it_speaks_for(WHAT_EACH_SPEAKS_FOR[kind]),
            _it_carries(refusal)
        ))


@pytest.mark.unit
def test_an_argument_the_tool_does_not_have_is_a_refusal_that_left_nothing() -> None:
    # Refused before the tool was asked. One that carried nothing would be written up as
    # nobody knowing whether anything was changed.
    Scenario() \
        .when(lambda: refusal_on_the_wire(ArgumentUndeclared(SOME_WORDS))) \
        .then(all_of(
            _it_says(SOME_WORDS),
            _it_speaks_for(RefusedFor.THAT_CALL),
            _it_carries(a_refusal_saying_what_it_left(SOME_WORDS, left_behind=None))
        ))


@pytest.mark.unit
def test_a_failure_nobody_refused_with_is_no_refusal() -> None:
    Scenario() \
        .when(lambda: refusal_on_the_wire(RuntimeError(SOME_WORDS))) \
        .then(the_answer_was(None))


def _it_says(words: str) -> Assertion[CallRefused | None]:
    def assertion(refused: CallRefused | None) -> bool:
        if refused is None or str(refused) != words:
            raise AssertionError(f"Expected a refusal saying [{words}], got {refused!r}.")

        return True

    return assertion


def _it_speaks_for(expected: RefusedFor) -> Assertion[CallRefused | None]:
    def assertion(refused: CallRefused | None) -> bool:
        if refused is None or refused.speaks_for is not expected:
            raise AssertionError(
                f"Expected a refusal speaking for [{expected}], got {refused!r} speaking for "
                f"[{refused.speaks_for if refused is not None else None}]."
            )

        return True

    return assertion


def _it_carries(expected: ChangeRefusal) -> Assertion[CallRefused | None]:
    """The refusal carried, read back as the client on the far side reads it."""
    def assertion(refused: CallRefused | None) -> bool:
        carried = refused.carried if refused is not None else None

        if carried is None or ChangeRefusal.model_validate(carried) != expected:
            raise AssertionError(f"Expected {expected!r} carried, got {carried!r}.")

        return True

    return assertion
