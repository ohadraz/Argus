"""The record of one change, in the shape that puts it back (spec §7.3, §13).

What the write tier returns and what an undo reads back, hours later and two
processes away. Everything here is load-bearing far from where it was written:
the flag and the state say what to restore, and `written_at` is the moment the
provider's own record gets asked about - a restore that cannot date Argus's
write cannot tell a human's deliberate change from its own.

Read out of raw JSON by hand, a descriptor missing one of those surfaces as a
`KeyError` inside the undo, at the one moment nothing can be done about it. It
crosses an MCP boundary and a JSONB column on the way, so the shape holds only
if something checks it.

`kind` is what says which sort of change this is, and it is on the wire because
a descriptor is read back by a process that holds nothing but the JSON. It is
spelled out here rather than imported from the model: this file is what pins the
wire shape, and a test that took the tag from the code it checks would agree
with any change to it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Final

import pytest
from argus_testkit import Assertion, Scenario, all_of, an_error_was_raised, attempting
from core import to_iso
from core.stored import NOT_RECORDED, NotRecorded
from mitigation_contract import (
    AcceleratorPinUndo,
    AutoscalerUndo,
    DeploymentRef,
    DeploymentRollbackUndo,
    FlagUndo,
    PlatformUndo,
    ReplicaUndo,
    UndoDescriptor,
    parse_undo_descriptor,
    said_of_its_sync,
    whose_sync_is_stopped_for,
)
from pydantic import ValidationError

SOME_FLAG = "monthly-spend-feature"
DONT_CARE_FLAG = "dont-care-flag"
SOME_SERVICE = "monthly-spend"
A_FLAG_CHANGE = "feature-flag"
A_CONFIG_ROLLBACK = "deployment-revision"
SOME_OTHER_SERVICE = "io-shop"
SOME_ENVIRONMENT = "production"
A_RESIZE = "replica-count"
A_PIN_TO_A_CARD = "accelerator-pin"
SOME_CARD = "Tesla-V100-SXM2-16GB"
THE_MOMENT_ARGUS_WROTE = datetime(2026, 9, 20, 12, 15, tzinfo=UTC)
# The count the deployment was running before Argus made it larger.
THE_COUNT_IT_WAS_RUNNING = 3
THE_REVISION_IT_WAS_ON = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"
# How the platform names the deployment it was on: opaque, and a string, because
# only some platforms number their deployments.
THE_DEPLOYMENT_IT_WAS_ON = "2"
# The deployment a rollback returned to, and the count a scale-out asked for -
# what a withdrawal compares the platform with to find out whether the change is
# still Argus's. The deployment is the one the plan chose and the write is
# addressed to.
THE_REVISION_IT_ROLLED_BACK_TO = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
THE_DEPLOYMENT_IT_ROLLED_BACK_TO = "1"
THE_COUNT_IT_ASKED_FOR = THE_COUNT_IT_WAS_RUNNING * 2
# A field nobody recorded, as a row brought up to date holds it.
SAID_NOT_RECORDED: Final = {"not_recorded": True}


@pytest.mark.unit
def test_a_descriptor_says_which_flag_to_restore_and_to_what() -> None:
    Scenario() \
        .given(
            a_write := _the_wire_shape_of_a_write(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: parse_undo_descriptor(a_write)
        ) \
        .then(all_of(
            _it_restores(SOME_FLAG, to_state=True),
            _it_dates_the_write_to(THE_MOMENT_ARGUS_WROTE)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("written", "whose"), [
    pytest.param(lambda: _the_wire_shape_of_a_write(DONT_CARE_FLAG, was_enabled=True),
                 SOME_SERVICE, id="its-service-recorded"),
    # One stored before it was. Unreadable, a change Argus made is one nobody puts back.
    pytest.param(lambda: _without("service", _the_wire_shape_of_a_write(DONT_CARE_FLAG,
                                                                        was_enabled=True)),
                 None, id="from-before-it-was")
])
def test_a_flag_s_descriptor_says_whose_the_flag_is_where_that_was_recorded(
    written: Callable[[], dict[str, Any]], whose: str | None
) -> None:
    Scenario() \
        .given(
            a_write := written()
        ) \
        .when(
            lambda: parse_undo_descriptor(a_write)
        ) \
        .then(
            _it_is_a_flag_of(whose)
        )


@pytest.mark.unit
def test_a_descriptor_stored_with_the_tool_that_made_it_still_reads() -> None:
    # A row written before the tool name came off the record carries it still.
    # Which tool puts a kind back is the write tier's client's to know, and a
    # key nothing reads must not make the row unreadable to the undo it is for.
    dont_care_tool = "set_feature_flag"
    a_write_naming_its_tool = {
        **_the_wire_shape_of_a_write(SOME_FLAG, was_enabled=True),
        "tool": dont_care_tool
    }

    Scenario() \
        .given(
            a_write_naming_its_tool
        ) \
        .when(
            lambda: parse_undo_descriptor(a_write_naming_its_tool)
        ) \
        .then(
            _it_restores(SOME_FLAG, to_state=True)
        )


@pytest.mark.unit
def test_a_descriptor_that_does_not_say_which_flag_is_rejected() -> None:
    # Rejected where it is built, not where it is used. The undo is the last
    # thing an incident does, and a descriptor that cannot name its flag turns
    # the tidying-up into the failure.
    a_write_naming_no_flag = {
        "kind": A_FLAG_CHANGE,
        "environment": SOME_ENVIRONMENT,
        "was_enabled": True,
        "written_at": to_iso(THE_MOMENT_ARGUS_WROTE)
    }

    Scenario() \
        .given(
            a_write_naming_no_flag
        ) \
        .when(
            attempting(lambda: parse_undo_descriptor(a_write_naming_no_flag))
        ) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            _it_complains_about("flag")
        ))


@pytest.mark.unit
def test_a_descriptor_that_does_not_say_which_state_to_restore_is_rejected() -> None:
    # There is no safe default here. Guessing "off" would clear a flag that was
    # on before Argus touched it, which is a change nobody asked for wearing the
    # word "restore".
    a_write_naming_no_state = {
        "kind": A_FLAG_CHANGE,
        "flag": SOME_FLAG,
        "environment": SOME_ENVIRONMENT,
        "written_at": to_iso(THE_MOMENT_ARGUS_WROTE)
    }

    Scenario() \
        .given(
            a_write_naming_no_state
        ) \
        .when(
            attempting(lambda: parse_undo_descriptor(a_write_naming_no_state))
        ) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            _it_complains_about("was_enabled")
        ))


@pytest.mark.unit
def test_a_descriptor_that_says_nothing_about_its_kind_is_rejected() -> None:
    # The union decides which sort of change a stored descriptor describes, and
    # it decides by the tag. An untagged one is refused rather than assumed to
    # be the only kind there is today: the assumption would be right exactly
    # until it was not, and it would be wrong inside an undo.
    a_change_that_says_nothing_about_its_kind = {
        "flag": SOME_FLAG,
        "was_enabled": True
    }

    Scenario() \
        .given(
            a_change_that_says_nothing_about_its_kind
        ) \
        .when(
            attempting(
                lambda: parse_undo_descriptor(a_change_that_says_nothing_about_its_kind)
            )
        ) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            _it_complains_about("kind")
        ))


@pytest.mark.unit
def test_a_descriptor_that_does_not_say_when_argus_wrote_is_still_a_descriptor() -> None:
    # Two real cases, and neither is malformed: an action chosen but not yet
    # taken has nothing to date, and the provider sometimes returns no time for
    # a write it accepted. The undo has an answer for both - it says the state
    # could not be established - and it can only give it if the record admits
    # the moment is missing rather than refusing to exist.
    a_change_nobody_dated = {
        "kind": A_FLAG_CHANGE,
        "flag": SOME_FLAG,
        "was_enabled": True
    }

    Scenario() \
        .given(
            a_change_nobody_dated
        ) \
        .when(
            lambda: parse_undo_descriptor(a_change_nobody_dated)
        ) \
        .then(all_of(
            _it_restores(SOME_FLAG, to_state=True),
            _it_dates_the_write_to(None)
        ))


@pytest.mark.unit
def test_a_descriptor_goes_back_to_the_wire_as_it_came_off_it() -> None:
    # It is stored as JSON and read back by a later process, so the shape it
    # serializes to is the shape it has to accept. A moment that came in as the
    # provider spelled it and went out spelled differently would be compared
    # against the provider's own timestamps and quietly lose the comparison.
    a_write = _the_wire_shape_of_a_write(SOME_FLAG, was_enabled=False)

    Scenario() \
        .given(
            a_write
        ) \
        .when(
            lambda: parse_undo_descriptor(a_write).model_dump(mode="json")
        ) \
        .then(
            _it_is_the_wire_shape(a_write)
        )


@pytest.mark.unit
def test_a_rollback_descriptor_records_both_things_it_changed() -> None:
    # The difference between this descriptor and the flag's. Rolling a
    # deployment back means suspending the platform's own reconciliation
    # first - it refuses otherwise - so the action changed two things, and an
    # undo restoring only the revision would leave the deployment silently
    # receiving nothing anybody ships to it.
    Scenario() \
        .given(
            a_rollback := _the_wire_shape_of_a_rollback(was_reconciling_itself=True)
        ) \
        .when(
            lambda: parse_undo_descriptor(a_rollback)
        ) \
        .then(all_of(
            _it_returns_to(DeploymentRef(id=THE_DEPLOYMENT_IT_WAS_ON,
                                         revision=THE_REVISION_IT_WAS_ON)),
            _it_restores_reconciliation_to(reconciling=True)
        ))


@pytest.mark.unit
def test_a_rollback_descriptor_records_the_deployment_it_rolls_back_to() -> None:
    # Chosen when the rollback is planned and never again. The write is handed
    # the plan and returns to the deployment the claim recorded - worked out
    # afresh from a history that has moved since, it would return somewhere the
    # claim never said - and a withdrawal asks the platform whether the newest
    # deployment is still Argus's return to it.
    Scenario() \
        .given(
            a_rollback := _the_wire_shape_of_a_rollback(was_reconciling_itself=True)
        ) \
        .when(
            lambda: parse_undo_descriptor(a_rollback)
        ) \
        .then(
            _it_rolled_back_to(DeploymentRef(id=THE_DEPLOYMENT_IT_ROLLED_BACK_TO,
                                             revision=THE_REVISION_IT_ROLLED_BACK_TO))
        )


@pytest.mark.unit
@pytest.mark.parametrize("deployment", ["was_on", "rolled_back_to"])
def test_a_rollback_descriptor_that_does_not_say_which_deployment_is_rejected(
    deployment: str
) -> None:
    # No default for either. Without the one it was on there is nothing to put
    # back; without the one it went to, a withdrawal cannot ask whether the
    # change is still Argus's, and read as a guess would put back a deployment
    # somebody has since made their own.
    incomplete = _the_wire_shape_of_a_rollback(was_reconciling_itself=True)
    del incomplete[deployment]

    Scenario() \
        .given(
            incomplete
        ) \
        .when(
            attempting(lambda: parse_undo_descriptor(incomplete))
        ) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            _it_complains_about(deployment)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("half", ["id", "revision"])
def test_a_deployment_named_by_only_half_of_its_reference_is_rejected(half: str) -> None:
    # Both, because they answer different questions: the platform's name is what
    # a rollback is addressed to, and the commit is what a person reading the
    # record can look up. A revision alone does not name a deployment, and a name
    # alone is a number nobody can read once the history has moved on.
    incomplete = _the_wire_shape_of_a_rollback(was_reconciling_itself=True)
    del incomplete["rolled_back_to"][half]

    Scenario() \
        .given(
            incomplete
        ) \
        .when(
            attempting(lambda: parse_undo_descriptor(incomplete))
        ) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            _it_complains_about(f"rolled_back_to.{half}")
        ))


@pytest.mark.unit
def test_a_rollback_descriptor_keeps_reconciliation_off_where_it_was_found_off() -> None:
    # An application somebody had already stopped reconciling must be left
    # stopped. Restoring it to "on" because that is the usual arrangement
    # would be Argus turning on a thing it did not turn off.
    Scenario() \
        .given(
            a_rollback := _the_wire_shape_of_a_rollback(was_reconciling_itself=False)
        ) \
        .when(
            lambda: parse_undo_descriptor(a_rollback)
        ) \
        .then(
            _it_restores_reconciliation_to(reconciling=False)
        )


@pytest.mark.unit
def test_a_rollback_descriptor_that_does_not_say_what_reconciliation_was_is_rejected() -> None:
    # No default, for the reason `was_enabled` has none: both states are
    # equally real, and a guess would be recorded as a restore.
    incomplete = _the_wire_shape_of_a_rollback(was_reconciling_itself=True)
    del incomplete["was_reconciling_itself"]

    Scenario() \
        .given(
            incomplete
        ) \
        .when(
            attempting(lambda: parse_undo_descriptor(incomplete))
        ) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            _it_complains_about("was_reconciling_itself")
        ))


@pytest.mark.unit
def test_the_kind_is_what_chooses_between_the_two_sorts_of_change() -> None:
    # The tag decides which member a stored object is. A reader that picked a
    # member for itself would be right today and silently wrong the first time
    # a third kind is stored.
    Scenario() \
        .given(
            a_rollback := _the_wire_shape_of_a_rollback(was_reconciling_itself=True)
        ) \
        .when(
            lambda: parse_undo_descriptor(a_rollback)
        ) \
        .then(
            _it_is_a(DeploymentRollbackUndo)
        )


@pytest.mark.unit
def test_a_rollback_descriptor_goes_back_to_the_wire_as_it_came_off_it() -> None:
    a_rollback = _the_wire_shape_of_a_rollback(was_reconciling_itself=True)

    Scenario() \
        .given(
            a_rollback
        ) \
        .when(
            lambda: parse_undo_descriptor(a_rollback).model_dump(mode="json")
        ) \
        .then(
            _it_is_the_wire_shape(a_rollback)
        )


@pytest.mark.unit
def test_a_scale_out_descriptor_records_both_things_it_changed() -> None:
    # The rollback's shape, for the same reason: a platform that reconciles the
    # application itself puts the replica count back at its next sync, so the
    # action changed two things and an undo restoring only the count would leave
    # the deployment silently receiving nothing anybody ships to it.
    Scenario() \
        .given(
            a_scale_out := _the_wire_shape_of_a_scale_out(was_reconciling_itself=True)
        ) \
        .when(
            lambda: parse_undo_descriptor(a_scale_out)
        ) \
        .then(all_of(
            _it_restores_the_count(THE_COUNT_IT_WAS_RUNNING),
            _it_restores_reconciliation_to(reconciling=True)
        ))


@pytest.mark.unit
def test_a_scale_out_descriptor_records_the_count_it_asked_for() -> None:
    # What a withdrawal compares the live count with: still this, and the
    # scale-out is still Argus's to put back.
    Scenario() \
        .given(
            a_scale_out := _the_wire_shape_of_a_scale_out(was_reconciling_itself=True)
        ) \
        .when(
            lambda: parse_undo_descriptor(a_scale_out)
        ) \
        .then(
            _it_asked_for_a_count_of(THE_COUNT_IT_ASKED_FOR)
        )


@pytest.mark.unit
def test_a_scale_out_whose_count_asked_for_nobody_recorded_is_still_a_descriptor() -> None:
    # A row written before the descriptor carried the count, brought up to date: it says so.
    from_before = {**_the_wire_shape_of_a_scale_out(was_reconciling_itself=True),
                   "replicas_asked_for": SAID_NOT_RECORDED}

    Scenario() \
        .given(
            from_before
        ) \
        .when(
            lambda: parse_undo_descriptor(from_before)
        ) \
        .then(
            _it_asked_for_a_count_of(NOT_RECORDED)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("a_change", "field"), [
    pytest.param(lambda: _the_wire_shape_of_a_rollback(was_reconciling_itself=True),
                 "deployed_as", id="rollback"),
    pytest.param(lambda: _the_wire_shape_of_a_scale_out(was_reconciling_itself=True),
                 "deployed_as", id="scale-out"),
    pytest.param(lambda: _the_wire_shape_of_a_scale_out(was_reconciling_itself=True),
                 "replicas_asked_for", id="scale-out-count"),
    pytest.param(lambda: _the_wire_shape_of_an_accelerator_pin(was_pinned_to=None),
                 "deployed_as", id="card-pin")
])
def test_a_change_that_leaves_out_what_an_older_one_lacks_is_rejected(
    a_change: Callable[[], dict[str, Any]], field: str
) -> None:
    # No default: read as empty, it would say that there was none, of a record that says
    # nothing of it. One from before the field is told so before it is read.
    Scenario() \
        .given(
            incomplete := _without(field, a_change())
        ) \
        .when(
            attempting(lambda: parse_undo_descriptor(incomplete))
        ) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            _it_complains_about(field)
        ))


@pytest.mark.unit
def test_a_scale_out_descriptor_keeps_reconciliation_off_where_it_was_found_off() -> None:
    Scenario() \
        .given(
            a_scale_out := _the_wire_shape_of_a_scale_out(was_reconciling_itself=False)
        ) \
        .when(
            lambda: parse_undo_descriptor(a_scale_out)
        ) \
        .then(
            _it_restores_reconciliation_to(reconciling=False)
        )


@pytest.mark.unit
def test_a_scale_out_descriptor_that_does_not_say_the_count_is_rejected() -> None:
    # No default, for the reason the reconciliation setting has none: a count guessed here
    # would be recorded as the size the deployment had, and a withdrawal would
    # leave the shop at a size nobody chose.
    incomplete = _the_wire_shape_of_a_scale_out(was_reconciling_itself=True)
    del incomplete["was_replicas"]

    Scenario() \
        .given(
            incomplete
        ) \
        .when(
            attempting(lambda: parse_undo_descriptor(incomplete))
        ) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            _it_complains_about("was_replicas")
        ))


@pytest.mark.unit
def test_the_kind_chooses_a_resize_from_among_the_three() -> None:
    Scenario() \
        .given(
            a_scale_out := _the_wire_shape_of_a_scale_out(was_reconciling_itself=True)
        ) \
        .when(
            lambda: parse_undo_descriptor(a_scale_out)
        ) \
        .then(
            _it_is_a(ReplicaUndo)
        )


@pytest.mark.unit
def test_a_scale_out_descriptor_goes_back_to_the_wire_as_it_came_off_it() -> None:
    a_scale_out = _the_wire_shape_of_a_scale_out(was_reconciling_itself=True)

    Scenario() \
        .given(
            a_scale_out
        ) \
        .when(
            lambda: parse_undo_descriptor(a_scale_out).model_dump(mode="json")
        ) \
        .then(
            _it_is_the_wire_shape(a_scale_out)
        )


@pytest.mark.unit
def test_an_accelerator_pin_descriptor_records_the_selector_it_replaced() -> None:
    Scenario() \
        .given(
            a_pin := _the_wire_shape_of_an_accelerator_pin(was_pinned_to=None)
        ) \
        .when(
            lambda: parse_undo_descriptor(a_pin)
        ) \
        .then(all_of(
            _it_is_a(AcceleratorPinUndo),
            _it_puts_the_selector_back_to(None),
            _it_restores_reconciliation_to(reconciling=True)
        ))


@pytest.mark.unit
def test_an_accelerator_pin_descriptor_that_does_not_say_what_was_there_is_rejected() -> None:
    # "There was no selector" and "nobody wrote down what there was" are different
    # facts, and an undo that took the second for the first would strip a pin
    # somebody else had set.
    incomplete = _the_wire_shape_of_an_accelerator_pin(was_pinned_to=None)
    del incomplete["was_pinned_to"]

    Scenario() \
        .given(
            incomplete
        ) \
        .when(
            attempting(lambda: parse_undo_descriptor(incomplete))
        ) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            _it_complains_about("was_pinned_to")
        ))


@pytest.mark.unit
def test_an_accelerator_pin_descriptor_goes_back_to_the_wire_as_it_came_off_it() -> None:
    a_pin = _the_wire_shape_of_an_accelerator_pin(was_pinned_to="NVIDIA-A100-SXM4-40GB")

    Scenario() \
        .given(
            a_pin
        ) \
        .when(
            lambda: parse_undo_descriptor(a_pin).model_dump(mode="json")
        ) \
        .then(
            _it_is_the_wire_shape(a_pin)
        )


# What the platform calls a service it does not have under the service's own name.
THE_PLATFORM_S_NAME_FOR_IT: Final = "prod-some-application"
SYNCING_ITSELF: Final = True

# Every change to the deployment platform, Argus having found it syncing itself
# or not.
EVERY_CHANGE_TO_THE_PLATFORM = [
    pytest.param(lambda syncing: DeploymentRollbackUndo(
        service=SOME_OTHER_SERVICE,
        was_on=DeploymentRef(id=THE_DEPLOYMENT_IT_WAS_ON, revision=THE_REVISION_IT_WAS_ON),
        rolled_back_to=DeploymentRef(id=THE_DEPLOYMENT_IT_ROLLED_BACK_TO,
                                     revision=THE_REVISION_IT_ROLLED_BACK_TO),
        was_reconciling_itself=syncing,
        deployed_as=None
    ), id="rollback"),
    pytest.param(lambda syncing: ReplicaUndo(
        service=SOME_OTHER_SERVICE, was_replicas=THE_COUNT_IT_WAS_RUNNING,
        was_reconciling_itself=syncing,
        deployed_as=None,
        replicas_asked_for=NOT_RECORDED
    ), id="scale-out"),
    pytest.param(lambda syncing: AutoscalerUndo(
        service=SOME_OTHER_SERVICE, was_min_replicas=THE_COUNT_IT_WAS_RUNNING,
        min_replicas_asked_for=THE_COUNT_IT_WAS_RUNNING + 1, was_reconciling_itself=syncing,
        deployed_as=None
    ), id="autoscaler-pin"),
    pytest.param(lambda syncing: AcceleratorPinUndo(
        service=SOME_OTHER_SERVICE, was_pinned_to=None, pinned_to=SOME_CARD,
        was_reconciling_itself=syncing,
        deployed_as=None
    ), id="card-pin")
]


@pytest.mark.unit
@pytest.mark.parametrize("a_change", EVERY_CHANGE_TO_THE_PLATFORM)
@pytest.mark.parametrize(("syncing", "whose"), [
    pytest.param(True, SOME_OTHER_SERVICE, id="syncing-itself"),
    # Somebody else stopped it, before Argus came.
    pytest.param(False, None, id="stopped-already")
])
def test_a_change_to_a_deployment_stops_the_sync_of_one_that_was_syncing_itself(
    a_change: Callable[[bool], UndoDescriptor], whose: str | None, *, syncing: bool
) -> None:
    Scenario() \
        .given(
            the_change := a_change(syncing)
        ) \
        .when(
            lambda: whose_sync_is_stopped_for(the_change)
        ) \
        .then(
            _the_sync_stopped_is(whose)
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_change", EVERY_CHANGE_TO_THE_PLATFORM)
def test_the_sync_stopped_is_the_one_the_platform_has_under_another_name(
    a_change: Callable[[bool], PlatformUndo]
) -> None:
    # Whoever turns it back on looks for it on the platform, which has nothing under the
    # service's own name.
    Scenario() \
        .given(
            the_change := a_change(SYNCING_ITSELF).model_copy(
                update={"deployed_as": THE_PLATFORM_S_NAME_FOR_IT}
            )
        ) \
        .when(
            lambda: whose_sync_is_stopped_for(the_change)
        ) \
        .then(
            _the_sync_stopped_is(THE_PLATFORM_S_NAME_FOR_IT)
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_change", EVERY_CHANGE_TO_THE_PLATFORM)
def test_the_sync_stopped_is_the_service_s_own_where_nobody_recorded_the_platform_s_name(
    a_change: Callable[[bool], PlatformUndo]
) -> None:
    Scenario() \
        .given(
            the_change := a_change(SYNCING_ITSELF).model_copy(update={"deployed_as": NOT_RECORDED})
        ) \
        .when(
            lambda: whose_sync_is_stopped_for(the_change)
        ) \
        .then(
            _the_sync_stopped_is(SOME_OTHER_SERVICE)
        )


@pytest.mark.unit
@pytest.mark.parametrize("no_deployment_changed", [
    pytest.param(FlagUndo(flag=SOME_FLAG, was_enabled=True), id="flag"),
    pytest.param(None, id="nothing-to-put-back")
])
def test_a_change_to_no_deployment_stops_no_sync(
    no_deployment_changed: UndoDescriptor | None
) -> None:
    Scenario() \
        .when(
            lambda: whose_sync_is_stopped_for(no_deployment_changed)
        ) \
        .then(
            _the_sync_stopped_is(None)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("change", "of_its_sync"), [
    pytest.param(ReplicaUndo(service=SOME_OTHER_SERVICE, was_replicas=THE_COUNT_IT_WAS_RUNNING,
                             was_reconciling_itself=True,
                             deployed_as=None,
                             replicas_asked_for=NOT_RECORDED),
                 ", and its automated sync may still be suspended", id="syncing-itself"),
    pytest.param(ReplicaUndo(service=SOME_OTHER_SERVICE, deployed_as=THE_PLATFORM_S_NAME_FOR_IT,
                             was_replicas=THE_COUNT_IT_WAS_RUNNING, was_reconciling_itself=True,
                             replicas_asked_for=NOT_RECORDED),
                 f", and its automated sync (of [{THE_PLATFORM_S_NAME_FOR_IT}], as the platform "
                 f"calls it) may still be suspended", id="syncing-under-another-name"),
    # Declared under the service's own name: one name, and nothing to add.
    pytest.param(ReplicaUndo(service=SOME_OTHER_SERVICE, deployed_as=SOME_OTHER_SERVICE,
                             was_replicas=THE_COUNT_IT_WAS_RUNNING, was_reconciling_itself=True,
                             replicas_asked_for=NOT_RECORDED),
                 ", and its automated sync may still be suspended", id="one-name-said-twice"),
    # Somebody else stopped it, before Argus came.
    pytest.param(ReplicaUndo(service=SOME_OTHER_SERVICE, was_replicas=THE_COUNT_IT_WAS_RUNNING,
                             was_reconciling_itself=False,
                             deployed_as=None,
                             replicas_asked_for=NOT_RECORDED), "", id="stopped-already"),
    pytest.param(FlagUndo(flag=SOME_FLAG, was_enabled=True), "", id="flag"),
    pytest.param(None, "", id="nothing-to-put-back")
])
def test_a_change_that_stopped_a_sync_is_said_with_it_and_any_other_without(
    change: UndoDescriptor | None, of_its_sync: str
) -> None:
    Scenario() \
        .when(
            lambda: said_of_its_sync(change)
        ) \
        .then(
            _it_reads(of_its_sync)
        )


def _it_reads(expected: str) -> Assertion[str]:
    def assertion(said: str) -> bool:
        if said != expected:
            raise AssertionError(f"Expected the words to be [{expected}], got [{said}].")

        return True

    return assertion


def _the_sync_stopped_is(expected: str | None) -> Assertion[str | None]:
    def assertion(whose: str | None) -> bool:
        if whose != expected:
            raise AssertionError(
                f"Expected the change to stop the sync of [{expected}], got [{whose}]."
            )

        return True

    return assertion


def _the_wire_shape_of_an_accelerator_pin(was_pinned_to: str | None) -> dict[str, Any]:
    """One pin to a card as the write tier reports it, before anything has read
    it."""
    return {
        "kind": A_PIN_TO_A_CARD,
        "application": SOME_OTHER_SERVICE,
        "deployed_as": None,
        "was_pinned_to": was_pinned_to,
        "pinned_to": SOME_CARD,
        "was_reconciling_itself": True,
        "written_at": to_iso(THE_MOMENT_ARGUS_WROTE)
    }


def _it_puts_the_selector_back_to(card: str | None) -> Assertion[UndoDescriptor]:
    def assertion(descriptor: UndoDescriptor) -> bool:
        if not isinstance(descriptor, AcceleratorPinUndo):
            raise AssertionError(
                f"Expected a descriptor putting a pin back, got a [{descriptor.kind}] "
                f"one."
            )

        if descriptor.was_pinned_to != card:
            raise AssertionError(
                f"Expected the selector to be put back to [{card}], got "
                f"[{descriptor.was_pinned_to}]."
            )

        return True

    return assertion


def _the_wire_shape_of_a_rollback(*, was_reconciling_itself: bool) -> dict[str, Any]:
    """One rollback as the write tier reports it, before anything has read it."""
    return {
        "kind": A_CONFIG_ROLLBACK,
        "application": SOME_OTHER_SERVICE,
        "deployed_as": None,
        "was_on": {"id": THE_DEPLOYMENT_IT_WAS_ON, "revision": THE_REVISION_IT_WAS_ON},
        "rolled_back_to": {"id": THE_DEPLOYMENT_IT_ROLLED_BACK_TO,
                           "revision": THE_REVISION_IT_ROLLED_BACK_TO},
        "was_reconciling_itself": was_reconciling_itself,
        "written_at": to_iso(THE_MOMENT_ARGUS_WROTE)
    }


def _the_wire_shape_of_a_scale_out(*, was_reconciling_itself: bool) -> dict[str, Any]:
    """One scale-out as the write tier reports it, before anything has read it."""
    return {
        "kind": A_RESIZE,
        "application": SOME_OTHER_SERVICE,
        "deployed_as": None,
        "was_replicas": THE_COUNT_IT_WAS_RUNNING,
        "replicas_asked_for": THE_COUNT_IT_ASKED_FOR,
        "was_reconciling_itself": was_reconciling_itself,
        "written_at": to_iso(THE_MOMENT_ARGUS_WROTE)
    }


def _the_wire_shape_of_a_write(flag: str, *, was_enabled: bool) -> dict[str, Any]:
    """One write as the write tier reports it, before anything has read it."""
    return {
        "kind": A_FLAG_CHANGE,
        "flag": flag,
        "service": SOME_SERVICE,
        "environment": SOME_ENVIRONMENT,
        "was_enabled": was_enabled,
        "written_at": to_iso(THE_MOMENT_ARGUS_WROTE)
    }


def _it_restores(flag: str, *, to_state: bool) -> Assertion[UndoDescriptor]:
    def assertion(descriptor: UndoDescriptor) -> bool:
        if not isinstance(descriptor, FlagUndo):
            raise AssertionError(
                f"Expected a descriptor restoring a flag, got a [{descriptor.kind}] "
                f"one."
            )

        if (descriptor.flag, descriptor.was_enabled) != (flag, to_state):
            raise AssertionError(
                f"Expected a descriptor restoring [{flag}] to [{to_state}], got "
                f"[{descriptor.flag}] to [{descriptor.was_enabled}]."
            )

        return True

    return assertion


def _without(field: str, shape: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in shape.items() if name != field}


def _it_is_a_flag_of(service: str | None) -> Assertion[UndoDescriptor]:
    def assertion(descriptor: UndoDescriptor) -> bool:
        if not isinstance(descriptor, FlagUndo) or descriptor.service != service:
            raise AssertionError(
                f"Expected a descriptor restoring a flag of [{service}], got [{descriptor!r}]."
            )

        return True

    return assertion


def _it_dates_the_write_to(moment: datetime | None) -> Assertion[UndoDescriptor]:
    def assertion(descriptor: UndoDescriptor) -> bool:
        if descriptor.written_at != moment:
            raise AssertionError(
                f"Expected the write to be dated [{moment}], and it was dated "
                f"[{descriptor.written_at}]."
            )

        return True

    return assertion


def _it_is_the_wire_shape(expected: dict[str, Any]) -> Assertion[dict[str, Any]]:
    def assertion(serialized: dict[str, Any]) -> bool:
        if serialized != expected:
            raise AssertionError(
                f"Expected the descriptor to serialize back to {expected}, got "
                f"{serialized}"
            )

        return True

    return assertion


def _it_complains_about(field: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if field not in str(error):
            raise AssertionError(
                f"Expected the rejection to name [{field}], and it said: {error}."
            )

        return True

    return assertion


def _it_returns_to(deployment: DeploymentRef) -> Assertion[UndoDescriptor]:
    def assertion(descriptor: UndoDescriptor) -> bool:
        if not isinstance(descriptor, DeploymentRollbackUndo):
            raise AssertionError(
                f"Expected a descriptor returning a deployment, got a "
                f"[{descriptor.kind}] one."
            )

        if descriptor.was_on != deployment:
            raise AssertionError(
                f"Expected a descriptor returning to [{deployment}], got "
                f"[{descriptor.was_on}]."
            )

        return True

    return assertion


def _it_restores_reconciliation_to(*, reconciling: bool) -> Assertion[UndoDescriptor]:
    """Whichever kind of change suspended the platform's own reconciliation.

    Two of the three do - a rollback and a resize both change live state a
    reconciling platform would put straight back - so the claim is about the field
    rather than about either class. A flag has no such half, which is what the
    refusal below says.
    """
    def assertion(descriptor: UndoDescriptor) -> bool:
        if isinstance(descriptor, FlagUndo):
            raise AssertionError(
                f"Expected a descriptor that suspended the platform's own "
                f"reconciliation, got a [{descriptor.kind}] one, which has no "
                f"reconciliation to put back."
            )

        if descriptor.was_reconciling_itself != reconciling:
            raise AssertionError(
                f"Expected the deployment's reconciliation to be restored to "
                f"[{reconciling}], and it was [{descriptor.was_reconciling_itself}]."
            )

        return True

    return assertion


def _it_is_a(kind: type) -> Assertion[UndoDescriptor]:
    def assertion(descriptor: UndoDescriptor) -> bool:
        if not isinstance(descriptor, kind):
            raise AssertionError(
                f"Expected the tag to select a {kind.__name__}, and it selected "
                f"a {type(descriptor).__name__}."
            )

        return True

    return assertion


def _it_restores_the_count(replicas: int) -> Assertion[UndoDescriptor]:
    def assertion(descriptor: UndoDescriptor) -> bool:
        if not isinstance(descriptor, ReplicaUndo):
            raise AssertionError(
                f"Expected a descriptor that puts a replica count back, got "
                f"[{type(descriptor).__name__}]."
            )

        if descriptor.was_replicas != replicas:
            raise AssertionError(
                f"Expected the count restored to [{replicas}], and the "
                f"descriptor says [{descriptor.was_replicas}]."
            )

        return True

    return assertion


def _it_rolled_back_to(deployment: DeploymentRef) -> Assertion[UndoDescriptor]:
    def assertion(descriptor: UndoDescriptor) -> bool:
        if not isinstance(descriptor, DeploymentRollbackUndo):
            raise AssertionError(
                f"Expected a descriptor returning a deployment, got a "
                f"[{descriptor.kind}] one."
            )

        if descriptor.rolled_back_to != deployment:
            raise AssertionError(
                f"Expected the rollback recorded as going to [{deployment}], got "
                f"[{descriptor.rolled_back_to}]."
            )

        return True

    return assertion


def _it_asked_for_a_count_of(replicas: int | NotRecorded) -> Assertion[UndoDescriptor]:
    def assertion(descriptor: UndoDescriptor) -> bool:
        if not isinstance(descriptor, ReplicaUndo):
            raise AssertionError(
                f"Expected a descriptor that puts a replica count back, got "
                f"[{type(descriptor).__name__}]."
            )

        if descriptor.replicas_asked_for != replicas:
            raise AssertionError(
                f"Expected the count asked for recorded as [{replicas}], and the "
                f"descriptor says [{descriptor.replicas_asked_for}]."
            )

        return True

    return assertion
