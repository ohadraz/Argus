"""A receipt for every call the Mitigator makes through its two ports
(spec §4 principle 6).

Each call of the ports, once receipted under an incident, leaves one row for
each answer it returns: under the write tier's name for the call, its
arguments by the names the tier asks them by, and its answer as it came back,
all as JSON. What `core.replay.receipted` does around one call is its own
suite's; what is asserted here is the filing - that every call is filed under
the tool it is, with the names it is asked by. That none is missing is the type
checker's to hold: a call the port has and its receipted twin does not is a type
error. That none is merely handed on is this suite's, so every call of each port
is asked here.

Every tool and argument is written out here and none is read off the kinds'
table, nor from the module under test: the receipt, the client and the server
read the same row, so a name crossed there would be wrong in all three alike.
The kinds themselves are the table's, so a further one fails by name until its
tools are written here.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, get_protocol_members
from unittest.mock import MagicMock, call

import pytest
from argus_testkit import Assertion, Kept, Scenario, all_of, the_answer_was
from core.replay import CallType, Replay, ReplayEntry
from mitigation.receipting import receipted_putting_back, receipted_writes
from mitigation.tools import PerformingWrites, PuttingBack
from mitigation_contract import (
    THE_CHANGE_KINDS,
    AcceleratorPinUndo,
    ActionKind,
    AutoscalerUndo,
    ChangeKind,
    DeploymentRef,
    DeploymentRollbackUndo,
    FlagUndo,
    OnAFlag,
    OnAnApplication,
    OnAnApplicationsCard,
    PinAutoscaler,
    PinToAccelerator,
    PlatformChangeKind,
    ReplicaUndo,
    RevertFeatureFlag,
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
)
from pydantic import BaseModel

from mitigation_test.framework.builders import (
    DONT_CARE_FLAG,
    DONT_CARE_INCIDENT_ID,
    a_call_answering,
    a_plan_of,
    the_way_back,
    the_writes,
)

DONT_CARE_SERVICE = "kuki-service"
DONT_CARE_CARD = "nvidia-a100"
DONT_CARE_KEY = "spend-summary:account-17"
DONT_CARE_MOMENT = datetime(2026, 11, 29, 9, 41, tzinfo=UTC)
# The moment above as JSON writes a moment in UTC.
DONT_CARE_MOMENT_AS_JSON = "2026-11-29T09:41:00Z"
# What every call answers, in a case about where its receipt is filed rather
# than about what it found.
SOME_ANSWER = "what the tier answered"


@dataclass(frozen=True, kw_only=True)
class _Written:
    """What one kind's receipts are to say.

    `tools` is by the question each answers, which is the port's name for the
    call that asks it. `asked_with` is `asked` by the names the plan's tool has
    for it, and `beside_the_plan` what the write is asked with besides the plan
    itself, for the change `undo` puts back.
    """

    asked: BaseModel
    asked_with: dict[str, object]
    undo: UndoDescriptor
    beside_the_plan: dict[str, object]
    tools: dict[str, str]


WRITTEN_HERE: Final[Mapping[type[ActionKind], _Written]] = {
    RevertFeatureFlag: _Written(
        asked=OnAFlag(flag=DONT_CARE_FLAG, enabled=True),
        asked_with={"flag": DONT_CARE_FLAG, "enabled": True},
        undo=FlagUndo(flag=DONT_CARE_FLAG, was_enabled=False),
        beside_the_plan={"enabled": True},
        tools={
            "plan": "plan_flag",
            "make": "set_feature_flag",
            "was_made": "whether_flag_was_made"
        }
    ),
    RollBackDeployment: _Written(
        asked=OnAnApplication(application=DONT_CARE_SERVICE),
        asked_with={"application": DONT_CARE_SERVICE},
        undo=DeploymentRollbackUndo(
            application=DONT_CARE_SERVICE,
            was_on=DeploymentRef(id="7", revision="kuki-revision"),
            was_reconciling_itself=True,
            rolled_back_to=DeploymentRef(id="6", revision="buki-revision")
        ),
        beside_the_plan={},
        tools={
            "plan": "plan_rollback",
            "make": "roll_back_deployment",
            "was_made": "whether_rollback_was_made",
            "still_argus_s": "rollback_still_argus_s",
            "put_back": "restore_deployment"
        }
    ),
    ScaleOut: _Written(
        asked=OnAnApplication(application=DONT_CARE_SERVICE),
        asked_with={"application": DONT_CARE_SERVICE},
        undo=ReplicaUndo(
            application=DONT_CARE_SERVICE, was_replicas=2, was_reconciling_itself=True
        ),
        beside_the_plan={},
        tools={
            "plan": "plan_scale_out",
            "make": "scale_out",
            "was_made": "whether_scale_out_was_made",
            "still_argus_s": "scale_out_still_argus_s",
            "put_back": "restore_replica_count"
        }
    ),
    PinAutoscaler: _Written(
        asked=OnAnApplication(application=DONT_CARE_SERVICE),
        asked_with={"application": DONT_CARE_SERVICE},
        undo=AutoscalerUndo(
            application=DONT_CARE_SERVICE,
            was_min_replicas=1,
            min_replicas_asked_for=4,
            was_reconciling_itself=True
        ),
        beside_the_plan={},
        tools={
            "plan": "plan_autoscaler_pin",
            "make": "pin_autoscaler",
            "was_made": "whether_autoscaler_pin_was_made",
            "still_argus_s": "autoscaler_pin_still_argus_s",
            "put_back": "restore_autoscaler_floor"
        }
    ),
    PinToAccelerator: _Written(
        asked=OnAnApplicationsCard(application=DONT_CARE_SERVICE, accelerator=DONT_CARE_CARD),
        asked_with={"application": DONT_CARE_SERVICE, "accelerator": DONT_CARE_CARD},
        undo=AcceleratorPinUndo(
            application=DONT_CARE_SERVICE,
            was_pinned_to=None,
            pinned_to=DONT_CARE_CARD,
            was_reconciling_itself=True
        ),
        beside_the_plan={},
        tools={
            "plan": "plan_accelerator_pin",
            "make": "pin_to_accelerator",
            "was_made": "whether_accelerator_pin_was_made",
            "still_argus_s": "accelerator_pin_still_argus_s",
            "put_back": "restore_accelerator_pin"
        }
    )
}

# The kinds the deployment platform changes, which two of the questions are asked
# of alone: a flag is asked after with its plan beside its record, and is put
# back by a change of its own.
THE_PLATFORM_S_KINDS = [row for row in THE_CHANGE_KINDS if isinstance(row, PlatformChangeKind)]


def _asked_of(questions: list[str], kinds: list[ChangeKind[Any, Any]]) -> list[Any]:
    """A case for each of `questions` over each of `kinds`."""
    return [pytest.param(its, question, id=f"{question}-{its.action.__name__}")
            for question in questions for its in kinds]


EVERY_QUESTION_OF_A_WRITE = [
    *_asked_of(["plan", "make", "was_made"], list(THE_CHANGE_KINDS)),
    *_asked_of(["still_argus_s"], list(THE_PLATFORM_S_KINDS))
]

EVERY_QUESTION_OF_A_PUT_BACK = [
    *_asked_of(["plan", "make"], list(THE_CHANGE_KINDS)),
    *_asked_of(["put_back"], list(THE_PLATFORM_S_KINDS))
]

A_FLAG_PUT_ON = FlagUndo(flag=DONT_CARE_FLAG, was_enabled=False)
A_PLAN_OF_IT = a_plan_of(A_FLAG_PUT_ON)

# Each call that is asked with no kind's row: how it is asked, and the tool and
# arguments its receipt is filed under.
EVERY_WRITE_OF_NO_ROW = [
    ("restart_service",
     lambda asked: asked.restart_service(DONT_CARE_SERVICE),
     "restart_service",
     {"service": DONT_CARE_SERVICE}),
    ("discard_cache_entries",
     lambda asked: asked.discard_cache_entries([DONT_CARE_KEY]),
     "discard_cache_entries",
     {"keys": [DONT_CARE_KEY]}),
    ("flag_still_argus_s",
     lambda asked: asked.flag_still_argus_s(A_PLAN_OF_IT, A_FLAG_PUT_ON),
     "flag_still_argus_s",
     {"planned": A_PLAN_OF_IT.model_dump(mode="json"),
      "descriptor": A_FLAG_PUT_ON.model_dump(mode="json")})
]

EVERY_PUT_BACK_OF_NO_ROW = [
    ("was_flag_changed_by_others_since",
     lambda asked: asked.was_flag_changed_by_others_since(DONT_CARE_FLAG, DONT_CARE_MOMENT),
     "was_flag_changed_by_others_since",
     {"flag": DONT_CARE_FLAG, "since": DONT_CARE_MOMENT_AS_JSON})
]


def _the_calls_of(of_a_kind: list[Any], of_no_row: list[Any]) -> frozenset[str]:
    """The port's calls the cases of these two lists ask, by its own names for them."""
    return frozenset([*(case.values[1] for case in of_a_kind), *(row[0] for row in of_no_row)])


@pytest.mark.unit
@pytest.mark.parametrize(("its", "question"), EVERY_QUESTION_OF_A_WRITE)
def test_each_write_of_a_kind_is_filed_under_the_name_of_that_kind_s_tool(
        its: ChangeKind[Any, Any], question: str) -> None:
    receipts: Kept[ReplayEntry] = Kept()
    written = _written_for(its)
    asked_of_the_tier = a_call_answering(its, SOME_ANSWER)

    Scenario() \
        .given(
            receipted := receipted_writes(the_writes(**{question: asked_of_the_tier}),
                                          Replay(DONT_CARE_INCIDENT_ID, receipts.take))
        ) \
        .when(
            lambda: getattr(receipted, question)(its, _handed(written, question))
        ) \
        .then(
            all_of(
                the_answer_was(SOME_ANSWER),
                _the_tier_was_asked_once(asked_of_the_tier, its, _handed(written, question)),
                _one_receipt(receipts, tool=written.tools[question],
                             arguments=_its_arguments(written, question))
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("its", "question"), EVERY_QUESTION_OF_A_PUT_BACK)
def test_each_put_back_of_a_kind_is_filed_under_the_name_of_that_kind_s_tool(
        its: ChangeKind[Any, Any], question: str) -> None:
    receipts: Kept[ReplayEntry] = Kept()
    written = _written_for(its)
    asked_of_the_tier = a_call_answering(its, SOME_ANSWER)

    Scenario() \
        .given(
            receipted := receipted_putting_back(the_way_back(**{question: asked_of_the_tier}),
                                                Replay(DONT_CARE_INCIDENT_ID, receipts.take))
        ) \
        .when(
            lambda: getattr(receipted, question)(its, _handed(written, question))
        ) \
        .then(
            all_of(
                the_answer_was(SOME_ANSWER),
                _the_tier_was_asked_once(asked_of_the_tier, its, _handed(written, question)),
                _one_receipt(receipts, tool=written.tools[question],
                             arguments=_its_arguments(written, question))
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("member", "asked_with", "tool", "arguments"), EVERY_WRITE_OF_NO_ROW,
                         ids=[row[0] for row in EVERY_WRITE_OF_NO_ROW])
def test_each_write_of_no_kind_s_row_is_filed_under_the_tier_s_name_for_it(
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
@pytest.mark.parametrize(("member", "asked_with", "tool", "arguments"),
                         EVERY_PUT_BACK_OF_NO_ROW,
                         ids=[row[0] for row in EVERY_PUT_BACK_OF_NO_ROW])
def test_each_put_back_of_no_kind_s_row_is_filed_under_the_tier_s_name_for_it(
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
@pytest.mark.parametrize(
    ("port", "asked_here"),
    [
        pytest.param(PerformingWrites,
                     _the_calls_of(EVERY_QUESTION_OF_A_WRITE, EVERY_WRITE_OF_NO_ROW),
                     id="performing-a-change"),
        pytest.param(PuttingBack,
                     _the_calls_of(EVERY_QUESTION_OF_A_PUT_BACK, EVERY_PUT_BACK_OF_NO_ROW),
                     id="putting-one-back")
    ]
)
def test_every_call_of_a_port_is_asked_for_its_receipt_here(
        port: type[Any], asked_here: frozenset[str]) -> None:
    # mypy holds that the receipted class has every call of its port, and not that
    # the call keeps a receipt: one merely handed on is of the right type and
    # leaves nothing. Only a case that asks it sees that, so a call the port gains
    # fails here until one does.
    Scenario() \
        .given(
            port
        ) \
        .when(
            lambda: get_protocol_members(port)
        ) \
        .then(
            _they_are_the_calls_asked(asked_here)
        )


def _written_for(its: ChangeKind[Any, Any]) -> _Written:
    """What is written here for the kind of `its`, or a failure naming it: its
    receipts are believed only once the names they are to be filed under are."""
    if its.action not in WRITTEN_HERE:
        raise AssertionError(
            f"Expected the names [{its.action.__name__}] is receipted under to be written "
            f"here, and none are."
        )

    return WRITTEN_HERE[its.action]


def _handed(written: _Written, question: str) -> object:
    """What `question` is asked with beside the row: what is asked for, the plan
    of it, or the record of it made."""
    match question:
        case "plan":
            return written.asked
        case "make" | "was_made":
            return a_plan_of(written.undo)
        case _:
            return written.undo


def _its_arguments(written: _Written, question: str) -> dict[str, object]:
    """What the receipt of `question` is to hold, by the names its tool has: a
    plan or a record whole, as the JSON it is and not as itself."""
    match question:
        case "plan":
            return written.asked_with
        case "make":
            return {"planned": a_plan_of(written.undo).model_dump(mode="json"),
                    **written.beside_the_plan}
        case "was_made":
            return {"planned": a_plan_of(written.undo).model_dump(mode="json")}
        case _:
            return {"descriptor": written.undo.model_dump(mode="json")}


def _answering(answer: object) -> Any:
    """A member answering `answer`, whatever it is asked."""
    def member(*dont_care_arguments: object, **dont_care_keywords: object) -> object:
        return answer

    return member


def _they_are_the_calls_asked(asked_here: frozenset[str]) -> Assertion[frozenset[str]]:
    """That the port's calls are the ones this suite asks: none unasked, and none
    asked that it no longer has."""
    def assertion(calls: frozenset[str]) -> bool:
        if calls != asked_here:
            raise AssertionError(
                f"Expected every call of the port asked for its receipt here, and it has "
                f"{sorted(calls - asked_here)} that no case asks, where the cases ask "
                f"{sorted(asked_here - calls)} that it has not."
            )

        return True

    return assertion


def _the_tier_was_asked_once(asked_of_the_tier: MagicMock, its: ChangeKind[Any, Any],
                             handed: object) -> Assertion[object]:
    """That the call reached the tier, once, with the row and what was handed over
    beside it: a receipt of a call never made would read as one that was."""
    def assertion(_: object) -> bool:
        if asked_of_the_tier.call_args_list != [call(its, handed)]:
            raise AssertionError(
                f"Expected the tier asked once through the row of [{its.make.name}] with "
                f"[{handed}], got {asked_of_the_tier.call_args_list}."
            )

        return True

    return assertion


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
