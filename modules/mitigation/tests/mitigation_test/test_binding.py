"""Binding the agent's capabilities to the tier they are performed over.

Two properties, and neither is visible from inside the thing bound.

**Whole.** A collaborator is bound with `functools.partial`, and a partial that
leaves a required keyword unsupplied is a well-typed object that raises
`TypeError` the first time it is called. For an undo that is on a path nobody
runs by accident - a refuted mitigation, a withdrawn incident - so it is asked
here by inspection rather than by hoping a suite reaches it.

**The right tools.** An undo is bound over the write tier - the read tier's class
has none of these methods, so binding it there is a type error - and each kind's
way back asks the tool for that kind, which no type says.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from unittest.mock import Mock, create_autospec

import pytest
from argus_testkit import Assertion, Scenario
from mcp_transport import McpClient
from mitigation import an_undo_over
from mitigation_contract import AcceleratorPinUndo, DeploymentRef, DeploymentRollbackUndo, FlagUndo
from write_mcp_client import WriteTier

from mitigation_test.framework.builders import receipts_nobody_reads

RESTORE_CONFIGURATION_TOOL = "restore_deployment"
RESTORE_ACCELERATOR_PIN_TOOL = "restore_accelerator_pin"
PLAN_FLAG_TOOL = "plan_flag"
OTHERS_CHANGED_FLAG_TOOL = "was_flag_changed_by_others_since"

SOME_APPLICATION = "io-shop"

A_FLAG_TO_PUT_BACK = FlagUndo(
    flag="monthly-spend-feature",
    was_enabled=True,
    environment="production",
    written_at=datetime(2026, 9, 6, 17, 38, tzinfo=UTC)
)

A_ROLLBACK_TO_PUT_BACK = DeploymentRollbackUndo(
    application=SOME_APPLICATION,
    was_on=DeploymentRef(id="2", revision="0d8e826225f0de73958a8a8dd3d867b2ae249e72"),
    rolled_back_to=DeploymentRef(id="1", revision="544cef36a8eaf45c5b030c3d5c21473d8176cef3"),
    was_reconciling_itself=True
)

A_PIN_TO_A_CARD_TO_PUT_BACK = AcceleratorPinUndo(
    application=SOME_APPLICATION,
    was_pinned_to=None,
    pinned_to="Tesla-V100-SXM2-16GB",
    was_reconciling_itself=True
)

# What either caller passes when it puts a change back: the record of the change
# and the receipts of its incident, and nothing else. Which changes to undo, in
# what order, and where the answers are written down belong to whoever holds the
# records - so anything still required beyond this is a collaborator the binding
# was never given.
WHAT_AN_UNDO_IS_GIVEN = frozenset({"undo_descriptor", "replay"})


@pytest.mark.unit
def test_an_undo_needs_nothing_but_the_change_it_is_putting_back() -> None:
    # The failure this exists for is quiet in every way that matters. A new kind
    # of action arrives, the agent grows a collaborator for putting it back, and
    # the binding is not given one. Every gate stays green - a partial missing a
    # required keyword is well-typed until it is called - and the walk dies at
    # the moment it tries to undo something, which is the moment production is
    # already changed.
    Scenario() \
        .given(dont_care_session := _a_session_that_answers_nothing()) \
        .when(lambda: an_undo_over(WriteTier(dont_care_session))) \
        .then(_it_still_requires_only(WHAT_AN_UNDO_IS_GIVEN))


@pytest.mark.unit
def test_an_undo_puts_a_rolled_back_deployment_back_over_the_write_tier() -> None:
    # Bound once, here, because it is wanted in two places: the walk binds it so
    # a refuted mitigation can put itself back, and the worker binds it so a
    # withdrawn incident can. Two copies of one binding is how the second came to
    # be missing a collaborator the first had.
    #
    # The tier split is enforced by absence: no read server has this tool at all
    # (spec §12.1, §13), and the read tier's class has no method for it.
    Scenario() \
        .given(
            write := _a_session_that_answers_nothing()
        ) \
        .when(
            _asking(write, lambda tier: an_undo_over(tier)(
                A_ROLLBACK_TO_PUT_BACK, replay=receipts_nobody_reads()
            ))
        ) \
        .then(
            _the_write_tier_was_asked_for(RESTORE_CONFIGURATION_TOOL)
        )


@pytest.mark.unit
def test_an_undo_puts_a_pin_to_a_card_back_over_the_write_tier() -> None:
    # The seventh kind's way back, bound in the one place both callers share. A
    # binding without it raises the first time a refuted pin or a withdrawn
    # incident asks for one - with production's pods held to a card.
    Scenario() \
        .given(
            write := _a_session_that_answers_nothing()
        ) \
        .when(
            _asking(write, lambda tier: an_undo_over(tier)(
                A_PIN_TO_A_CARD_TO_PUT_BACK, replay=receipts_nobody_reads()
            ))
        ) \
        .then(
            _the_write_tier_was_asked_for(RESTORE_ACCELERATOR_PIN_TOOL)
        )


@pytest.mark.unit
def test_an_undo_asks_the_write_tier_whether_anybody_else_changed_a_flag() -> None:
    # Asked before a flag is put back, and asked of the tier holding the
    # provider's history - the read tier has no such tool. After its plan is
    # read, so that a change made while it was being read is one the question
    # sees. The tier answering that nobody can say is what keeps this case to
    # those two: the flag is then left as it is, and nothing is written.
    Scenario() \
        .given(
            write := _a_session_answering(None)
        ) \
        .when(
            _asking(write, lambda tier: an_undo_over(tier)(
                A_FLAG_TO_PUT_BACK, replay=receipts_nobody_reads()
            ))
        ) \
        .then(
            _the_write_tier_was_asked_for(PLAN_FLAG_TOOL, OTHERS_CHANGED_FLAG_TOOL)
        )


def _a_session_answering(answer: object) -> Mock:
    """A session that records the question and gives every call this answer."""
    client: Mock = create_autospec(McpClient, instance=True)
    client.call.return_value = answer

    return client


def _a_session_that_answers_nothing() -> Mock:
    """A session that records the question and answers with a mock.

    Specced against `McpClient`, the session a `WriteTier` is asked over, so
    which tool an undo asks is read off the one call the tier made.
    """
    client: Mock = create_autospec(McpClient, instance=True)

    return client


def _asking(write: Mock, ask: Callable[[WriteTier], object]) -> Callable[[], list[str]]:
    """Runs one binding over the write tier `write` is the session of, and
    reports which tools that session was asked for."""
    def step() -> list[str]:
        ask(WriteTier(write))

        return [asked.args[0] for asked in write.call.call_args_list]

    return step


def _the_write_tier_was_asked_for(*tools: str) -> Assertion[list[str]]:
    def assertion(asked: list[str]) -> bool:
        if asked != list(tools):
            raise AssertionError(
                f"Expected the write tier to be asked for {list(tools)}, "
                f"got {asked}."
            )

        return True

    return assertion


def _it_still_requires_only(
    supplied: frozenset[str]
) -> Assertion[Callable[..., Any]]:
    """Every parameter the binding has left, against what its callers pass.

    `inspect.signature` resolves a partial's bound keywords into defaults, so
    what comes back is exactly what a caller would still have to supply - which
    is the question being asked, and one no type checker answers.
    """
    def assertion(undo: Callable[..., Any]) -> bool:
        required = {
            name for name, parameter in inspect.signature(undo).parameters.items()
            if parameter.default is inspect.Parameter.empty
            and parameter.kind not in (
                inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD
            )
        }
        unbound = required - supplied

        if unbound:
            raise AssertionError(
                f"The binding left {sorted(unbound)} unsupplied, so putting a "
                f"change back raises TypeError the first time anybody tries - "
                f"and every gate passes until they do."
            )

        return True

    return assertion
