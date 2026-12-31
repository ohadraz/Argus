"""The table of the kinds of change that leave something to put back.

Every name, mark and argument here is written out and none is read off the
table: two processes say them, so a row that crossed two of them would be wrong
in both alike, and agree with itself.

Each case runs over every kind of action that leaves something to put back, read
off the kinds and not off the table. A kind with nothing written for it here
fails by name, so a further one is written here before its row is believed.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Final, get_args

import pytest
from argus_testkit import Assertion, Scenario, all_of, an_error_was_raised, attempting
from core.stored import NOT_RECORDED
from mitigation_contract import (
    FLAG_CHANGES,
    PIN_AUTOSCALER,
    PIN_TO_ACCELERATOR,
    REVERT_FEATURE_FLAG,
    ROLL_BACK_DEPLOYMENT,
    SCALE_OUT,
    THE_CHANGE_KINDS,
    AcceleratorPinRestored,
    AcceleratorPinUndo,
    ActionType,
    AutoscalerUndo,
    AutoscalingRestored,
    CapacityRestored,
    ChangeKind,
    ChangeTool,
    DeploymentRef,
    DeploymentRestored,
    DeploymentRollbackUndo,
    FlagUndo,
    Leaves,
    OnAFlag,
    OnAService,
    OnAServicesCard,
    Planned,
    PlatformChangeKind,
    ReadTool,
    ReplicaUndo,
    UndoDescriptor,
    the_kind,
    the_tools_of,
)
from mitigation_contract.changes import refuse_a_table_that_differs
from pydantic import BaseModel

SOME_OTHER_SERVICE = "io-shop"
SOME_ACCELERATOR = "Tesla-V100-SXM2-16GB"
SOME_FLAG = "kuki-flag"
SOME_SERVICE = "kuki-service"
SOME_MOMENT = datetime(2026, 3, 4, 5, 6, tzinfo=UTC)

EVERY_KIND_LEAVING_SOMETHING: Final[list[ActionType]] = [
    kind for kind in get_args(ActionType.__value__)
    if the_kind(kind).leaves is Leaves.SOMETHING_TO_PUT_BACK
]


@dataclass(frozen=True, kw_only=True)
class _Written:
    """What one kind's row has to say, by the names the write tier's tools have.

    `tools` is by the question each answers. `beside_the_plan` is what the write
    is asked with besides the plan itself, for the change `undo` puts back.
    """

    asked: BaseModel
    asked_with: dict[str, object]
    undo: UndoDescriptor
    beside_the_plan: dict[str, object]
    answer: type[BaseModel] | None
    tools: dict[str, ReadTool | ChangeTool]


WRITTEN_HERE: Final[Mapping[str, _Written]] = {
    REVERT_FEATURE_FLAG: _Written(
        asked=OnAFlag(flag=SOME_FLAG, service=SOME_SERVICE, enabled=False),
        asked_with={"flag": SOME_FLAG, "service": SOME_SERVICE, "enabled": False},
        undo=FlagUndo(flag=SOME_FLAG, service=SOME_SERVICE, was_enabled=True),
        beside_the_plan={"enabled": False},
        answer=None,
        tools={
            "plan": ReadTool("plan_flag"),
            "make": ChangeTool(name="set_feature_flag", marked=False),
            "was_made": ReadTool("whether_flag_was_made"),
            "still_argus_s": ReadTool("flag_still_argus_s")
        }
    ),
    ROLL_BACK_DEPLOYMENT: _Written(
        asked=OnAService(service=SOME_OTHER_SERVICE),
        asked_with={"application": SOME_OTHER_SERVICE},
        undo=DeploymentRollbackUndo(
            service=SOME_OTHER_SERVICE,
            was_on=DeploymentRef(id="7", revision="kuki-revision"),
            was_reconciling_itself=True,
            rolled_back_to=DeploymentRef(id="6", revision="buki-revision"),
            deployed_as=None
        ),
        beside_the_plan={},
        answer=DeploymentRestored,
        tools={
            "plan": ReadTool("plan_rollback"),
            "make": ChangeTool(name="roll_back_deployment", marked=True),
            "was_made": ReadTool("whether_rollback_was_made"),
            "still_argus_s": ReadTool("rollback_still_argus_s"),
            "put_back": ChangeTool(name="restore_deployment", marked=True)
        }
    ),
    SCALE_OUT: _Written(
        asked=OnAService(service=SOME_OTHER_SERVICE),
        asked_with={"application": SOME_OTHER_SERVICE},
        undo=ReplicaUndo(
            service=SOME_OTHER_SERVICE, was_replicas=2, was_reconciling_itself=True,
            deployed_as=None,
            replicas_asked_for=NOT_RECORDED
        ),
        beside_the_plan={},
        answer=CapacityRestored,
        tools={
            "plan": ReadTool("plan_scale_out"),
            "make": ChangeTool(name="scale_out", marked=True),
            "was_made": ReadTool("whether_scale_out_was_made"),
            "still_argus_s": ReadTool("scale_out_still_argus_s"),
            "put_back": ChangeTool(name="restore_replica_count", marked=True)
        }
    ),
    PIN_AUTOSCALER: _Written(
        asked=OnAService(service=SOME_OTHER_SERVICE),
        asked_with={"application": SOME_OTHER_SERVICE},
        undo=AutoscalerUndo(
            service=SOME_OTHER_SERVICE,
            was_min_replicas=1,
            min_replicas_asked_for=4,
            was_reconciling_itself=True,
            deployed_as=None
        ),
        beside_the_plan={},
        answer=AutoscalingRestored,
        tools={
            "plan": ReadTool("plan_autoscaler_pin"),
            "make": ChangeTool(name="pin_autoscaler", marked=True),
            "was_made": ReadTool("whether_autoscaler_pin_was_made"),
            "still_argus_s": ReadTool("autoscaler_pin_still_argus_s"),
            "put_back": ChangeTool(name="restore_autoscaler_floor", marked=True)
        }
    ),
    PIN_TO_ACCELERATOR: _Written(
        asked=OnAServicesCard(
            service=SOME_OTHER_SERVICE, accelerator=SOME_ACCELERATOR
        ),
        asked_with={"application": SOME_OTHER_SERVICE, "accelerator": SOME_ACCELERATOR},
        undo=AcceleratorPinUndo(
            service=SOME_OTHER_SERVICE,
            was_pinned_to=None,
            pinned_to=SOME_ACCELERATOR,
            was_reconciling_itself=True,
            deployed_as=None
        ),
        beside_the_plan={},
        answer=AcceleratorPinRestored,
        tools={
            "plan": ReadTool("plan_accelerator_pin"),
            "make": ChangeTool(name="pin_to_accelerator", marked=True),
            "was_made": ReadTool("whether_accelerator_pin_was_made"),
            "still_argus_s": ReadTool("accelerator_pin_still_argus_s"),
            "put_back": ChangeTool(name="restore_accelerator_pin", marked=True)
        }
    )
}


@pytest.mark.unit
@pytest.mark.parametrize("kind", EVERY_KIND_LEAVING_SOMETHING)
def test_each_question_about_a_kind_is_asked_through_its_own_tool(kind: ActionType) -> None:
    # A name crossed with another kind's plans one change and makes another. A
    # write put down as a read is one no fence holds, and a mark dropped is a
    # change nobody can afterwards tell from a person's.
    Scenario() \
        .given(written := _written_for(kind)) \
        .when(lambda: _the_row_of(kind)) \
        .then(_its_questions_are_asked_through(written.tools))


@pytest.mark.unit
@pytest.mark.parametrize("kind", EVERY_KIND_LEAVING_SOMETHING)
def test_each_kind_has_its_own_request_record_and_answer(kind: ActionType) -> None:
    # Two rows with each other's record name every record between them, so the
    # table alone cannot see it. A put-back would then be handed the wrong one.
    Scenario() \
        .given(written := _written_for(kind)) \
        .when(lambda: _the_row_of(kind)) \
        .then(all_of(
            _it_is_asked_for_with_a(type(written.asked)),
            _it_records_a(type(written.undo)),
            _its_put_back_answers_with(written.answer)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("kind", EVERY_KIND_LEAVING_SOMETHING)
def test_every_tool_of_a_kind_is_told_with_it(kind: ActionType) -> None:
    Scenario() \
        .given(a_row := _the_row_of(kind)) \
        .when(lambda: the_tools_of(a_row)) \
        .then(_the_tools_are(list(_written_for(kind).tools.values())))


@pytest.mark.unit
@pytest.mark.parametrize("kind", EVERY_KIND_LEAVING_SOMETHING)
def test_a_plan_is_asked_for_by_the_tools_own_argument_names(kind: ActionType) -> None:
    Scenario() \
        .given(a_row := _the_row_of(kind), written := _written_for(kind)) \
        .when(lambda: a_row.to_plan(written.asked)) \
        .then(_the_tool_is_asked_with(written.asked_with))


@pytest.mark.unit
@pytest.mark.parametrize("kind", EVERY_KIND_LEAVING_SOMETHING)
def test_a_write_is_handed_its_plan_whole(kind: ActionType) -> None:
    # Whole, with the moment it was read: the write compares the estate with it,
    # and what it is not handed it cannot compare.
    Scenario() \
        .given(
            a_row := _the_row_of(kind),
            written := _written_for(kind),
            a_plan := Planned(descriptor=written.undo, since=SOME_MOMENT)
        ) \
        .when(lambda: a_row.to_make(a_plan)) \
        .then(_the_tool_is_asked_with({"planned": a_plan, **written.beside_the_plan}))


@pytest.mark.unit
@pytest.mark.parametrize("was_enabled", [True, False], ids=["was-on", "was-off"])
def test_a_flag_is_set_to_the_reverse_of_what_its_plan_found(*, was_enabled: bool) -> None:
    Scenario() \
        .given(
            a_plan := Planned(
                descriptor=FlagUndo(flag=SOME_FLAG, was_enabled=was_enabled),
                since=SOME_MOMENT
            )
        ) \
        .when(lambda: FLAG_CHANGES.to_make(a_plan)) \
        .then(_the_tool_is_asked_with({"planned": a_plan, "enabled": not was_enabled}))


@pytest.mark.unit
@pytest.mark.parametrize("kind", EVERY_KIND_LEAVING_SOMETHING)
def test_a_table_leaving_a_kind_out_is_refused_by_the_kinds_name(kind: ActionType) -> None:
    # The kind would otherwise be found to have no tool as an incident acts.
    Scenario() \
        .given(
            a_table_without_it := [row for row in THE_CHANGE_KINDS
                                   if row.action is not the_kind(kind)]
        ) \
        .when(attempting(lambda: refuse_a_table_that_differs(a_table_without_it))) \
        .then(all_of(
            an_error_was_raised(TypeError),
            _the_refusal_names(the_kind(kind).__name__)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("kind", EVERY_KIND_LEAVING_SOMETHING)
def test_a_table_with_two_rows_for_a_kind_is_refused_by_the_kinds_name(kind: ActionType) -> None:
    Scenario() \
        .given(a_table_with_it_twice := [*THE_CHANGE_KINDS, _the_row_of(kind)]) \
        .when(attempting(lambda: refuse_a_table_that_differs(a_table_with_it_twice))) \
        .then(all_of(
            an_error_was_raised(TypeError),
            _the_refusal_names(the_kind(kind).__name__)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("kind", EVERY_KIND_LEAVING_SOMETHING)
def test_a_table_with_no_row_for_a_record_is_refused_by_the_records_name(
    kind: ActionType
) -> None:
    # A record with no row is a stored change nothing would know how to put back.
    Scenario() \
        .given(
            a_table_without_its_record := _the_table_with(
                replace(_the_row_of(kind), record=_the_row_beside(kind).record)
            )
        ) \
        .when(attempting(lambda: refuse_a_table_that_differs(a_table_without_its_record))) \
        .then(all_of(
            an_error_was_raised(TypeError),
            _the_refusal_names(type(_written_for(kind).undo).__name__)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("kind", EVERY_KIND_LEAVING_SOMETHING)
def test_a_table_naming_another_kinds_tool_is_refused_by_the_tools_name(kind: ActionType) -> None:
    Scenario() \
        .given(
            another_kinds := _the_row_beside(kind).was_made,
            a_table_naming_it_twice := _the_table_with(
                replace(_the_row_of(kind), was_made=another_kinds)
            )
        ) \
        .when(attempting(lambda: refuse_a_table_that_differs(a_table_naming_it_twice))) \
        .then(all_of(
            an_error_was_raised(TypeError),
            _the_refusal_names(another_kinds.name)
        ))


def _written_for(kind: ActionType) -> _Written:
    if kind not in WRITTEN_HERE:
        raise AssertionError(
            f"Expected what the row of [{kind}] has to say to be written in this file, "
            f"and it has only {sorted(WRITTEN_HERE)}."
        )

    return WRITTEN_HERE[kind]


def _the_row_of(kind: ActionType) -> ChangeKind[Any, Any]:
    rows = [row for row in THE_CHANGE_KINDS if row.action is the_kind(kind)]

    if len(rows) != 1:
        raise AssertionError(f"Expected one row for [{kind}], got [{len(rows)}].")

    return rows[0]


def _the_row_beside(kind: ActionType) -> ChangeKind[Any, Any]:
    """Another kind's row: the next in the table, the first after the last."""
    at = THE_CHANGE_KINDS.index(_the_row_of(kind))

    return THE_CHANGE_KINDS[(at + 1) % len(THE_CHANGE_KINDS)]


def _the_table_with(changed: ChangeKind[Any, Any]) -> list[ChangeKind[Any, Any]]:
    """The table with `changed` standing where its kind's own row was."""
    return [changed if row.action is changed.action else row for row in THE_CHANGE_KINDS]


def _its_questions_are_asked_through(
    expected: dict[str, ReadTool | ChangeTool]
) -> Assertion[ChangeKind[Any, Any]]:
    """Each question's tool, its name and its sort. A tool the row gained and
    nobody wrote here is as much a difference as one it lost."""
    def assertion(row: ChangeKind[Any, Any]) -> bool:
        asked_through = {question: tool for question, tool in vars(row).items()
                         if isinstance(tool, ReadTool | ChangeTool)}
        wrong = [
            f"[{question}] to be asked through [{expected.get(question)}], "
            f"got [{asked_through.get(question)}]"
            for question in sorted({*expected, *asked_through})
            if expected.get(question) != asked_through.get(question)
        ]

        if wrong:
            raise AssertionError(f"Expected {'; '.join(wrong)}.")

        return True

    return assertion


def _it_is_asked_for_with_a(expected: type[BaseModel]) -> Assertion[ChangeKind[Any, Any]]:
    def assertion(row: ChangeKind[Any, Any]) -> bool:
        if row.asked is not expected:
            raise AssertionError(
                f"Expected the kind to be asked for with [{expected.__name__}], "
                f"got [{row.asked.__name__}]."
            )

        return True

    return assertion


def _it_records_a(expected: type[BaseModel]) -> Assertion[ChangeKind[Any, Any]]:
    def assertion(row: ChangeKind[Any, Any]) -> bool:
        if row.record is not expected:
            raise AssertionError(
                f"Expected the kind to record [{expected.__name__}], "
                f"got [{row.record.__name__}]."
            )

        return True

    return assertion


def _its_put_back_answers_with(
    expected: type[BaseModel] | None
) -> Assertion[ChangeKind[Any, Any]]:
    """`None` for a kind no one tool puts back, whose row holds no answer."""
    def assertion(row: ChangeKind[Any, Any]) -> bool:
        answer = row.answer if isinstance(row, PlatformChangeKind) else None

        if answer is not expected:
            raise AssertionError(
                f"Expected the kind's put-back to answer with [{expected}], got [{answer}]."
            )

        return True

    return assertion


def _the_tools_are(
    expected: list[ReadTool | ChangeTool]
) -> Assertion[list[ReadTool | ChangeTool]]:
    """In any order: nobody asks a kind's tools for one."""
    def assertion(tools: list[ReadTool | ChangeTool]) -> bool:
        if sorted(tools, key=repr) != sorted(expected, key=repr):
            raise AssertionError(f"Expected the kind's tools to be {expected}, got {tools}.")

        return True

    return assertion


def _the_tool_is_asked_with(expected: dict[str, object]) -> Assertion[dict[str, object]]:
    def assertion(arguments: dict[str, object]) -> bool:
        if arguments != expected:
            raise AssertionError(
                f"Expected the tool to be asked with {expected}, got {arguments}."
            )

        return True

    return assertion


def _the_refusal_names(name: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if name not in str(error):
            raise AssertionError(f"Expected the refusal to name [{name}], got [{error}].")

        return True

    return assertion
