"""A receipt for every call the Mitigator makes through its two bundles
(spec §4 principle 6).

Each member of the bundles, once receipted under an incident, leaves one row for
each answer it returns: under the write tier's name for the call, its
arguments by the names the tier asks them by, and its answer as it came back,
all as JSON. What `core.replay.receipted` does around one call is its own
suite's; what is asserted here is the table - that every member is filed under
the call it is, with the names it is asked by, and none is left out.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from argus_testkit import Assertion, Kept, Scenario, all_of, the_answer_was
from core.replay import CallType, Replay, ReplayEntry
from mitigation.receipting import (
    ACCELERATOR_ARGUMENT,
    ACCELERATOR_PIN_STILL_ARGUS_S_TOOL,
    APPLICATION_ARGUMENT,
    AUTOSCALER_PIN_STILL_ARGUS_S_TOOL,
    DESCRIPTOR_ARGUMENT,
    DISCARD_CACHE_ENTRIES_TOOL,
    ENABLED_ARGUMENT,
    FLAG_ARGUMENT,
    FLAG_CHANGED_BY_OTHERS_TOOL,
    FLAG_STILL_ARGUS_S_TOOL,
    KEYS_ARGUMENT,
    PIN_AUTOSCALER_TOOL,
    PIN_TO_ACCELERATOR_TOOL,
    PLAN_ACCELERATOR_PIN_TOOL,
    PLAN_AUTOSCALER_PIN_TOOL,
    PLAN_FLAG_TOOL,
    PLAN_ROLLBACK_TOOL,
    PLAN_SCALE_OUT_TOOL,
    PLANNED_ARGUMENT,
    RESTART_SERVICE_TOOL,
    RESTORE_ACCELERATOR_PIN_TOOL,
    RESTORE_AUTOSCALER_FLOOR_TOOL,
    RESTORE_DEPLOYMENT_TOOL,
    RESTORE_REPLICA_COUNT_TOOL,
    ROLL_BACK_DEPLOYMENT_TOOL,
    ROLLBACK_STILL_ARGUS_S_TOOL,
    SCALE_OUT_STILL_ARGUS_S_TOOL,
    SCALE_OUT_TOOL,
    SERVICE_ARGUMENT,
    SET_FEATURE_FLAG_TOOL,
    SINCE_ARGUMENT,
    WHETHER_ACCELERATOR_PIN_WAS_MADE_TOOL,
    WHETHER_AUTOSCALER_PIN_WAS_MADE_TOOL,
    WHETHER_FLAG_WAS_MADE_TOOL,
    WHETHER_ROLLBACK_WAS_MADE_TOOL,
    WHETHER_SCALE_OUT_WAS_MADE_TOOL,
    receipted_putting_back,
    receipted_writes,
)
from mitigation_contract import ReplicaUndo

from mitigation_test.framework.builders import (
    DONT_CARE_FLAG,
    DONT_CARE_INCIDENT_ID,
    a_plan_of,
    receipts_nobody_reads,
    the_way_back,
    the_writes,
)

DONT_CARE_SERVICE = "kuki-service"
DONT_CARE_CARD = "nvidia-a100"
DONT_CARE_KEY = "spend-summary:account-17"
DONT_CARE_MOMENT = datetime(2026, 11, 29, 9, 41, tzinfo=UTC)
# The moment above as JSON writes a moment in UTC.
DONT_CARE_MOMENT_AS_JSON = "2026-11-29T09:41:00Z"
# What every member answers, in a case about where its receipt is filed rather
# than about what it found.
SOME_ANSWER = "what the tier answered"

# Something a member is handed that is a model - a plan, a way back - so the
# receipt is seen to hold its JSON rather than itself.
DONT_CARE_DESCRIPTOR = ReplicaUndo(application=DONT_CARE_SERVICE, was_replicas=2,
                                   was_reconciling_itself=True)
DONT_CARE_PLAN = a_plan_of(DONT_CARE_DESCRIPTOR)
A_PLAN_AS_JSON = DONT_CARE_PLAN.model_dump(mode="json")
A_DESCRIPTOR_AS_JSON = DONT_CARE_DESCRIPTOR.model_dump(mode="json")

# Each member of the writes that perform a mitigation: how it is asked,
# and the call and arguments its receipt is filed under.
EVERY_WRITE = [
    ("set_state",
     lambda asked: asked.set_state(DONT_CARE_PLAN, enabled=True),
     SET_FEATURE_FLAG_TOOL,
     {PLANNED_ARGUMENT: A_PLAN_AS_JSON, ENABLED_ARGUMENT: True}),
    ("restart",
     lambda asked: asked.restart(DONT_CARE_SERVICE),
     RESTART_SERVICE_TOOL,
     {SERVICE_ARGUMENT: DONT_CARE_SERVICE}),
    ("roll_back",
     lambda asked: asked.roll_back(DONT_CARE_PLAN),
     ROLL_BACK_DEPLOYMENT_TOOL,
     {PLANNED_ARGUMENT: A_PLAN_AS_JSON}),
    ("scale_out",
     lambda asked: asked.scale_out(DONT_CARE_PLAN),
     SCALE_OUT_TOOL, {PLANNED_ARGUMENT: A_PLAN_AS_JSON}),
    ("pin",
     lambda asked: asked.pin(DONT_CARE_PLAN),
     PIN_AUTOSCALER_TOOL, {PLANNED_ARGUMENT: A_PLAN_AS_JSON}),
    ("discard",
     lambda asked: asked.discard([DONT_CARE_KEY]),
     DISCARD_CACHE_ENTRIES_TOOL,
     {KEYS_ARGUMENT: [DONT_CARE_KEY]}),
    ("pin_to_accelerator",
     lambda asked: asked.pin_to_accelerator(DONT_CARE_PLAN),
     PIN_TO_ACCELERATOR_TOOL,
     {PLANNED_ARGUMENT: A_PLAN_AS_JSON}),
    ("plan_flag",
     lambda asked: asked.plan_flag(DONT_CARE_FLAG, enabled=False),
     PLAN_FLAG_TOOL,
     {FLAG_ARGUMENT: DONT_CARE_FLAG, ENABLED_ARGUMENT: False}),
    ("plan_rollback",
     lambda asked: asked.plan_rollback(DONT_CARE_SERVICE),
     PLAN_ROLLBACK_TOOL,
     {APPLICATION_ARGUMENT: DONT_CARE_SERVICE}),
    ("plan_scale_out",
     lambda asked: asked.plan_scale_out(DONT_CARE_SERVICE),
     PLAN_SCALE_OUT_TOOL,
     {APPLICATION_ARGUMENT: DONT_CARE_SERVICE}),
    ("plan_autoscaler_pin",
     lambda asked: asked.plan_autoscaler_pin(DONT_CARE_SERVICE),
     PLAN_AUTOSCALER_PIN_TOOL,
     {APPLICATION_ARGUMENT: DONT_CARE_SERVICE}),
    ("plan_accelerator_pin",
     lambda asked: asked.plan_accelerator_pin(DONT_CARE_SERVICE, DONT_CARE_CARD),
     PLAN_ACCELERATOR_PIN_TOOL,
     {APPLICATION_ARGUMENT: DONT_CARE_SERVICE, ACCELERATOR_ARGUMENT: DONT_CARE_CARD}),
    ("flag_still_argus_s",
     lambda asked: asked.flag_still_argus_s(DONT_CARE_PLAN, DONT_CARE_DESCRIPTOR),
     FLAG_STILL_ARGUS_S_TOOL,
     {PLANNED_ARGUMENT: A_PLAN_AS_JSON, DESCRIPTOR_ARGUMENT: A_DESCRIPTOR_AS_JSON}),
    ("rollback_still_argus_s",
     lambda asked: asked.rollback_still_argus_s(DONT_CARE_DESCRIPTOR),
     ROLLBACK_STILL_ARGUS_S_TOOL,
     {DESCRIPTOR_ARGUMENT: A_DESCRIPTOR_AS_JSON}),
    ("scale_out_still_argus_s",
     lambda asked: asked.scale_out_still_argus_s(DONT_CARE_DESCRIPTOR),
     SCALE_OUT_STILL_ARGUS_S_TOOL,
     {DESCRIPTOR_ARGUMENT: A_DESCRIPTOR_AS_JSON}),
    ("autoscaler_pin_still_argus_s",
     lambda asked: asked.autoscaler_pin_still_argus_s(DONT_CARE_DESCRIPTOR),
     AUTOSCALER_PIN_STILL_ARGUS_S_TOOL, {DESCRIPTOR_ARGUMENT: A_DESCRIPTOR_AS_JSON}),
    ("accelerator_pin_still_argus_s",
     lambda asked: asked.accelerator_pin_still_argus_s(DONT_CARE_DESCRIPTOR),
     ACCELERATOR_PIN_STILL_ARGUS_S_TOOL, {DESCRIPTOR_ARGUMENT: A_DESCRIPTOR_AS_JSON}),
    ("whether_flag_was_made",
     lambda asked: asked.whether_flag_was_made(DONT_CARE_PLAN),
     WHETHER_FLAG_WAS_MADE_TOOL,
     {PLANNED_ARGUMENT: A_PLAN_AS_JSON}),
    ("whether_rollback_was_made",
     lambda asked: asked.whether_rollback_was_made(DONT_CARE_PLAN),
     WHETHER_ROLLBACK_WAS_MADE_TOOL,
     {PLANNED_ARGUMENT: A_PLAN_AS_JSON}),
    ("whether_scale_out_was_made",
     lambda asked: asked.whether_scale_out_was_made(DONT_CARE_PLAN),
     WHETHER_SCALE_OUT_WAS_MADE_TOOL,
     {PLANNED_ARGUMENT: A_PLAN_AS_JSON}),
    ("whether_autoscaler_pin_was_made",
     lambda asked: asked.whether_autoscaler_pin_was_made(DONT_CARE_PLAN),
     WHETHER_AUTOSCALER_PIN_WAS_MADE_TOOL, {PLANNED_ARGUMENT: A_PLAN_AS_JSON}),
    ("whether_accelerator_pin_was_made",
     lambda asked: asked.whether_accelerator_pin_was_made(DONT_CARE_PLAN),
     WHETHER_ACCELERATOR_PIN_WAS_MADE_TOOL, {PLANNED_ARGUMENT: A_PLAN_AS_JSON})
]

# And each member of what puts a change back.
EVERY_PUT_BACK = [
    ("plan_flag",
     lambda asked: asked.plan_flag(DONT_CARE_FLAG, enabled=True),
     PLAN_FLAG_TOOL,
     {FLAG_ARGUMENT: DONT_CARE_FLAG, ENABLED_ARGUMENT: True}),
    ("set_state",
     lambda asked: asked.set_state(DONT_CARE_PLAN, enabled=True),
     SET_FEATURE_FLAG_TOOL,
     {PLANNED_ARGUMENT: A_PLAN_AS_JSON, ENABLED_ARGUMENT: True}),
    ("restore_deployment",
     lambda asked: asked.restore_deployment(DONT_CARE_DESCRIPTOR),
     RESTORE_DEPLOYMENT_TOOL,
     {DESCRIPTOR_ARGUMENT: A_DESCRIPTOR_AS_JSON}),
    ("restore_capacity",
     lambda asked: asked.restore_capacity(DONT_CARE_DESCRIPTOR),
     RESTORE_REPLICA_COUNT_TOOL,
     {DESCRIPTOR_ARGUMENT: A_DESCRIPTOR_AS_JSON}),
    ("restore_autoscaling",
     lambda asked: asked.restore_autoscaling(DONT_CARE_DESCRIPTOR),
     RESTORE_AUTOSCALER_FLOOR_TOOL,
     {DESCRIPTOR_ARGUMENT: A_DESCRIPTOR_AS_JSON}),
    ("restore_accelerator_pin",
     lambda asked: asked.restore_accelerator_pin(DONT_CARE_DESCRIPTOR),
     RESTORE_ACCELERATOR_PIN_TOOL,
     {DESCRIPTOR_ARGUMENT: A_DESCRIPTOR_AS_JSON}),
    ("changed_from_outside",
     lambda asked: asked.changed_from_outside(DONT_CARE_FLAG, DONT_CARE_MOMENT),
     FLAG_CHANGED_BY_OTHERS_TOOL,
     {FLAG_ARGUMENT: DONT_CARE_FLAG, SINCE_ARGUMENT: DONT_CARE_MOMENT_AS_JSON})
]


@pytest.mark.unit
@pytest.mark.parametrize(("member", "asked_with", "tool", "arguments"), EVERY_WRITE,
                         ids=[row[0] for row in EVERY_WRITE])
def test_each_write_receipted_files_its_call_under_the_tier_s_name_for_it(
        member: str, asked_with: Callable[[Any], object], tool: str,
        arguments: dict[str, object]) -> None:
    receipts: Kept[ReplayEntry] = Kept()
    writes = the_writes()
    getattr(writes, member).return_value = SOME_ANSWER

    Scenario() \
        .given(
            receipted := receipted_writes(writes, Replay(DONT_CARE_INCIDENT_ID, receipts.take))
        ) \
        .when(
            lambda: asked_with(receipted)
        ) \
        .then(
            all_of(
                the_answer_was(SOME_ANSWER),
                _one_receipt(receipts, tool=tool, arguments=arguments)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("member", "asked_with", "tool", "arguments"), EVERY_PUT_BACK,
                         ids=[row[0] for row in EVERY_PUT_BACK])
def test_each_put_back_receipted_files_its_call_under_the_tier_s_name_for_it(
        member: str, asked_with: Callable[[Any], object], tool: str,
        arguments: dict[str, object]) -> None:
    receipts: Kept[ReplayEntry] = Kept()
    putting_back = the_way_back(**{member: _answering(SOME_ANSWER)})

    Scenario() \
        .given(
            receipted := receipted_putting_back(putting_back,
                                                Replay(DONT_CARE_INCIDENT_ID, receipts.take))
        ) \
        .when(
            lambda: asked_with(receipted)
        ) \
        .then(
            all_of(
                the_answer_was(SOME_ANSWER),
                _one_receipt(receipts, tool=tool, arguments=arguments)
            )
        )


@pytest.mark.unit
def test_every_write_is_asked_of_here() -> None:
    # The cases above are the table's only check, so a member they left out
    # would be one whose receipt nothing asserts is filed where it should be.
    Scenario() \
        .given(
            receipted := receipted_writes(the_writes(), receipts_nobody_reads())
        ) \
        .when(
            lambda: sorted(vars(receipted))
        ) \
        .then(
            the_answer_was(sorted(row[0] for row in EVERY_WRITE))
        )


@pytest.mark.unit
def test_every_put_back_is_asked_of_here() -> None:
    Scenario() \
        .given(
            receipted := receipted_putting_back(the_way_back(), receipts_nobody_reads())
        ) \
        .when(
            lambda: sorted(vars(receipted))
        ) \
        .then(
            the_answer_was(sorted(row[0] for row in EVERY_PUT_BACK))
        )


def _answering(answer: object) -> Any:
    """A member answering `answer`, whatever it is asked."""
    def member(*dont_care_arguments: object, **dont_care_keywords: object) -> object:
        return answer

    return member


def _one_receipt(receipts: Kept[ReplayEntry], *, tool: str,
                 arguments: dict[str, object]) -> Assertion[object]:
    """That exactly one receipt was kept: a tool call against this incident,
    filed under `tool` with `arguments`, carrying what the member answered."""
    def assertion(_: object) -> bool:
        kept = receipts.only()
        wanted = (DONT_CARE_INCIDENT_ID, CallType.MCP, tool, {"arguments": arguments},
                  {"answer": SOME_ANSWER})
        got = (kept.incident_id, kept.call_type, kept.target, kept.request, kept.response)

        if got != wanted:
            raise AssertionError(f"Expected the receipt {wanted}, got {got}.")

        return True

    return assertion
