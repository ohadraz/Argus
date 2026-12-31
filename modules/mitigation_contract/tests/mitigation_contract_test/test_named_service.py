"""The key every stored row, saved walk and call between two processes knows a service by.

A field's name is Argus's own to choose, and the key is not: a row written before the
field was called what it is still has to be read, and an older release has to read what
this one writes. So each kind that names a service is asked both, on its own and where
it stands inside something else - its union, a plan, an answer - since a value is
seldom written alone.

The key is spelled out here rather than imported: a case that took it from the code
would agree with any change to it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final

import pytest
from argus_testkit import Assertion, Scenario, all_of
from mitigation_contract import (
    AcceleratorPinUndo,
    Action,
    AutoscalerUndo,
    DeploymentRef,
    DeploymentRollbackUndo,
    Made,
    NotMade,
    OnAService,
    OnAServicesCard,
    PinAutoscaler,
    PinToAccelerator,
    Planned,
    ReplicaUndo,
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
)
from pydantic import BaseModel, TypeAdapter
from pydantic_core import to_jsonable_python

THE_KEY: Final = "application"
ITS_NAME: Final = "service"

SOME_SERVICE = "kuki-service"
SOME_CARD = "Tesla-T4"
SOME_DEPLOYMENT = DeploymentRef(id="7", revision="kuki-revision")
SOME_OTHER_DEPLOYMENT = DeploymentRef(id="6", revision="buki-revision")
DONT_CARE_MOMENT = datetime(2026, 9, 20, 12, 15, tzinfo=UTC)

EVERY_RECORD: Final = [
    pytest.param(DeploymentRollbackUndo(service=SOME_SERVICE, was_on=SOME_DEPLOYMENT,
                                        rolled_back_to=SOME_OTHER_DEPLOYMENT,
                                        was_reconciling_itself=True,
                                        deployed_as=None), id="rollback-undo"),
    pytest.param(ReplicaUndo(service=SOME_SERVICE, was_replicas=3, replicas_asked_for=6,
                             was_reconciling_itself=True,
                             deployed_as=None), id="replica-undo"),
    pytest.param(AutoscalerUndo(service=SOME_SERVICE, was_min_replicas=1,
                                min_replicas_asked_for=4, was_reconciling_itself=True,
                                deployed_as=None),
                 id="autoscaler-undo"),
    pytest.param(AcceleratorPinUndo(service=SOME_SERVICE, was_pinned_to=None,
                                    pinned_to=SOME_CARD, was_reconciling_itself=True,
                                    deployed_as=None),
                 id="card-undo")
]
EVERY_ACTION: Final = [
    pytest.param(RollBackDeployment(service=SOME_SERVICE), id="rollback"),
    pytest.param(ScaleOut(service=SOME_SERVICE), id="scale-out"),
    pytest.param(PinAutoscaler(service=SOME_SERVICE), id="autoscaler-pin"),
    pytest.param(PinToAccelerator(service=SOME_SERVICE, accelerator=SOME_CARD), id="card-pin")
]
EVERY_VALUE_ASKED_WITH: Final = [
    pytest.param(OnAService(service=SOME_SERVICE), id="on-a-service"),
    pytest.param(OnAServicesCard(service=SOME_SERVICE, accelerator=SOME_CARD), id="on-its-card")
]

# Every way one is written down: by itself, as text, as plain values, and as an answer's
# or a row's encoder writes what it holds.
EVERY_WAY_TO_WRITE_ONE: Final = [
    pytest.param(lambda value: value.model_dump(), id="as-values"),
    pytest.param(lambda value: value.model_dump(mode="json"), id="as-json-values"),
    pytest.param(lambda value: TypeAdapter(Any).validate_json(value.model_dump_json()),
                 id="as-text"),
    pytest.param(to_jsonable_python, id="by-an-encoder"),
    pytest.param(lambda value: value.model_copy().model_dump(), id="copied")
]

type _Written = Mapping[str, Any]


@pytest.mark.unit
@pytest.mark.parametrize("written", EVERY_WAY_TO_WRITE_ONE)
@pytest.mark.parametrize("value", [*EVERY_RECORD, *EVERY_ACTION, *EVERY_VALUE_ASKED_WITH])
def test_a_service_is_written_under_its_key_alone(
    value: BaseModel, written: Callable[[BaseModel], _Written]
) -> None:
    Scenario() \
        .given(value) \
        .when(lambda: written(value)) \
        .then(_it_is_written_under_its_key_alone())


@pytest.mark.unit
@pytest.mark.parametrize("key", [THE_KEY, ITS_NAME])
@pytest.mark.parametrize("value", [*EVERY_RECORD, *EVERY_ACTION, *EVERY_VALUE_ASKED_WITH])
def test_a_service_is_read_by_its_key_and_by_its_name(value: BaseModel, key: str) -> None:
    Scenario() \
        .given(a_row := _written_under(key, value)) \
        .when(lambda: type(value).model_validate(a_row)) \
        .then(_it_is(value))


@pytest.mark.unit
@pytest.mark.parametrize("record", EVERY_RECORD)
def test_a_record_is_written_and_read_so_inside_the_union_that_chooses_it(
    record: UndoDescriptor
) -> None:
    of_any_kind = TypeAdapter[UndoDescriptor](UndoDescriptor)

    Scenario() \
        .given(a_row := of_any_kind.dump_python(record, mode="json")) \
        .when(lambda: of_any_kind.validate_python(a_row)) \
        .then(all_of(_it_is(record), lambda _: _it_is_written_under_its_key_alone()(a_row)))


@pytest.mark.unit
@pytest.mark.parametrize("action", EVERY_ACTION)
def test_an_action_is_written_and_read_so_inside_the_union_that_chooses_it(
    action: Action
) -> None:
    of_any_kind = TypeAdapter[Action](Action)

    Scenario() \
        .given(a_row := of_any_kind.dump_python(action, mode="json")) \
        .when(lambda: of_any_kind.validate_python(a_row)) \
        .then(all_of(_it_is(action), lambda _: _it_is_written_under_its_key_alone()(a_row)))


@pytest.mark.unit
@pytest.mark.parametrize("record", EVERY_RECORD)
@pytest.mark.parametrize(("holding", "where"), [
    pytest.param(lambda record: Planned(descriptor=record, since=DONT_CARE_MOMENT),
                 "descriptor", id="plan"),
    pytest.param(lambda record: Made(descriptor=record, made_at=DONT_CARE_MOMENT),
                 "descriptor", id="found-made"),
    pytest.param(lambda record: NotMade(left_behind=record), "left_behind", id="left-behind")
])
def test_a_record_is_written_so_inside_whatever_carries_it(
    holding: Callable[[BaseModel], BaseModel], where: str, record: BaseModel
) -> None:
    Scenario() \
        .given(what_carries_it := holding(record)) \
        .when(lambda: what_carries_it.model_dump(mode="json")[where]) \
        .then(_it_is_written_under_its_key_alone())


def _written_under(key: str, value: BaseModel) -> dict[str, Any]:
    """`value` as a row holding its service under `key`."""
    row = value.model_dump(mode="json")

    return {**{field: held for field, held in row.items() if field not in (THE_KEY, ITS_NAME)},
            key: SOME_SERVICE}


def _it_is_written_under_its_key_alone() -> Assertion[_Written]:
    def assertion(written: _Written) -> bool:
        if written.get(THE_KEY) != SOME_SERVICE or ITS_NAME in written:
            raise AssertionError(f"Expected [{SOME_SERVICE}] to be written under [{THE_KEY}] "
                                 f"alone, got {dict(written)}.")

        return True

    return assertion


def _it_is(expected: BaseModel) -> Assertion[BaseModel]:
    def assertion(read: BaseModel) -> bool:
        if read != expected:
            raise AssertionError(f"Expected {expected!r} to be read, got {read!r}.")

        return True

    return assertion
