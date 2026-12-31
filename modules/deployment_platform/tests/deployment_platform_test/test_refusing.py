"""What a refused change through the platform says about the estate it leaves.

One rule for every action through the deployment platform, and it is where
knowledge stops: at a change request that went out and got no answer saying it
was not applied. Before any change is asked for, the estate is known as it was
found, whatever the platform said. At a change the platform answered it did not
handle, what is left is what the earlier calls answered for, and that is known to
be all of it. At one whose answer was lost, the earlier calls' changes are still
carried, and nothing is said to be all of it - and it is not refused as an
unreachable platform, which narrows the walk onto an estate that may have moved.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, all_of
from deployment_platform import (
    DeploymentPlatformError,
    DeploymentPlatformRefused,
    DeploymentPlatformUnavailable,
    a_platform_refusal,
)
from mitigation_contract import ChangeRefusal, DeploymentRef, DeploymentRollbackUndo

from deployment_platform_test.framework.refusals import (
    it_is_refused_as_unreachable,
    it_left_behind,
    what_it_left_is_known,
)

SOME_REFUSAL = "[io-shop] could not be rolled back to history entry [1]"

A_SUSPENSION = DeploymentRollbackUndo(
    service="io-shop",
    was_on=DeploymentRef(id="2", revision="0d8e826225f0de73958a8a8dd3d867b2ae249e72"),
    rolled_back_to=DeploymentRef(id="1", revision="544cef36a8eaf45c5b030c3d5c21473d8176cef3"),
    was_reconciling_itself=True,
    deployed_as=None
)


@pytest.mark.unit
@pytest.mark.parametrize(
    "error",
    [
        DeploymentPlatformUnavailable("timed out", known_not_applied=False),
        DeploymentPlatformUnavailable("connection refused", known_not_applied=True)
    ],
    ids=["timed out", "refused the connection"]
)
def test_a_platform_gone_before_any_change_was_asked_for_is_unreachable_and_left_nothing(
    error: DeploymentPlatformError
) -> None:
    # Nothing has been asked to change, so however the read failed, nothing did.
    Scenario() \
        .when(lambda: a_platform_refusal(SOME_REFUSAL, error, asked_to_change=False,
                                         left_behind=None)) \
        .then(all_of(
            it_is_refused_as_unreachable(expected=True),
            what_it_left_is_known(expected=True),
            it_left_behind(None)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(
    "error",
    [
        DeploymentPlatformRefused("400", known_not_applied=True),
        DeploymentPlatformRefused("does not say what was asked", known_not_applied=False)
    ],
    ids=["rejected", "unreadable"]
)
def test_a_platform_that_said_no_before_any_change_was_asked_for_left_nothing(
    error: DeploymentPlatformError
) -> None:
    # "Could not read [io-shop]" is no reason to write up nobody knowing
    # whether anything was changed: nothing had been asked to change.
    Scenario() \
        .when(lambda: a_platform_refusal(SOME_REFUSAL, error, asked_to_change=False,
                                         left_behind=None)) \
        .then(all_of(
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=True),
            it_left_behind(None)
        ))


@pytest.mark.unit
def test_a_platform_gone_at_a_change_it_did_not_handle_is_unreachable_with_what_it_left() -> None:
    # A 503 at the action's own write, after the suspension landed: every
    # action through the platform is unavailable, and the suspension is the
    # whole of what this one left.
    error = DeploymentPlatformUnavailable("503", known_not_applied=True)

    Scenario() \
        .when(lambda: a_platform_refusal(SOME_REFUSAL, error, asked_to_change=True,
                                         left_behind=A_SUSPENSION)) \
        .then(all_of(
            it_is_refused_as_unreachable(expected=True),
            what_it_left_is_known(expected=True),
            it_left_behind(A_SUSPENSION)
        ))


@pytest.mark.unit
def test_a_change_the_platform_rejected_says_it_left_only_what_came_before() -> None:
    # A rollback refused with a 4xx after the sync was suspended has left the
    # application un-reconciled, and the refusal is the only record of it - so
    # it carries the suspension, and nothing else is left to account for.
    error = DeploymentPlatformRefused("400", known_not_applied=True)

    Scenario() \
        .when(lambda: a_platform_refusal(SOME_REFUSAL, error, asked_to_change=True,
                                         left_behind=A_SUSPENSION)) \
        .then(all_of(
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=True),
            it_left_behind(A_SUSPENSION)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(
    "error",
    [
        DeploymentPlatformUnavailable("timed out", known_not_applied=False),
        DeploymentPlatformUnavailable("500", known_not_applied=False)
    ],
    ids=["timed out", "faulted"]
)
def test_a_change_whose_answer_was_lost_is_not_unreachable_and_carries_what_came_before(
    error: DeploymentPlatformError
) -> None:
    # The rollback may be landing this second. Refused as unreachable, the walk
    # would narrow onto another action and judge it against a service that may
    # be recovering from this one; said known, the record would say nothing
    # changed beyond the suspension.
    Scenario() \
        .when(lambda: a_platform_refusal(SOME_REFUSAL, error, asked_to_change=True,
                                         left_behind=A_SUSPENSION)) \
        .then(all_of(
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=False),
            it_left_behind(A_SUSPENSION)
        ))


@pytest.mark.unit
def test_a_first_change_whose_answer_was_lost_carries_nothing_and_is_not_known() -> None:
    # Nothing came before it to carry, and nothing about it can be said.
    error = DeploymentPlatformUnavailable("timed out", known_not_applied=False)

    Scenario() \
        .when(lambda: a_platform_refusal(SOME_REFUSAL, error, asked_to_change=True,
                                         left_behind=None)) \
        .then(all_of(
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=False),
            it_left_behind(None)
        ))


@pytest.mark.unit
def test_a_refusal_is_said_in_its_own_words() -> None:
    error = DeploymentPlatformRefused("400", known_not_applied=True)

    Scenario() \
        .when(lambda: a_platform_refusal(SOME_REFUSAL, error, asked_to_change=True,
                                         left_behind=A_SUSPENSION)) \
        .then(_it_says(SOME_REFUSAL))


def _it_says(expected: str) -> Assertion[ChangeRefusal]:
    def assertion(refusal: ChangeRefusal) -> bool:
        if expected not in refusal.words:
            raise AssertionError(
                f"Expected the refusal to say [{expected}], and it said [{refusal.words}]."
            )

        return True

    return assertion
