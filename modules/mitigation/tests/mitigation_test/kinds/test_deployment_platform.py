"""The kinds of action on the deployment platform: the write each makes and the words for it,
what it waits for, and how the change it made is put back.

The condition a change is put back on is the write tier's to settle, where
it reads the platform inside the same held change that would write: the restore
answers either that it put the change back, or what it found instead and whether the
reconciliation Argus suspended still stands. A change left as it was found with
Argus's suspension still in place is left standing, which a person has to decide
about; one with nothing of Argus's still in place is left as found.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Final, Protocol
from unittest.mock import MagicMock, call, create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of, one_record_was_logged, the_answer_was
from core.stored import NOT_RECORDED
from evidence_contract import RolloutProgress
from mitigation import UndoAttempt, Undone
from mitigation.arriving import Arrival
from mitigation.kinds import (
    ActionKind,
    PinAutoscalerKind,
    PinToAcceleratorKind,
    RestartServiceKind,
    RollBackDeploymentKind,
    ScaleOutKind,
    UndoableKind,
)
from mitigation.tier_ports import PerformingWrites, RolloutReader
from mitigation_contract import (
    ACCELERATOR_PINS,
    AUTOSCALER_PINS,
    ROLLBACKS,
    SCALE_OUTS,
    AcceleratorPinRestored,
    Action,
    AutoscalingRestored,
    CapacityRestored,
    ChangeKind,
    DeploymentRestored,
    PinAutoscaler,
    ReplicaUndo,
    RestartedService,
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
)

from mitigation_test.framework.builders import (
    a_call_answering,
    a_call_raising,
    a_plan_of,
    an_action_restarting,
    the_way_back,
    the_writes,
)
from mitigation_test.framework.kinds import (
    HALF_THE_FLEET,
    SOME_FINDING,
    SOME_FLEET_SIZE,
    SOME_OTHER_SERVICE,
    SOME_SERVICE,
    THE_CARD_IT_WAS_HELD_TO,
    THE_CEILING_IT_WAS_HELD_AT,
    THE_COUNT_IT_WAS_RUNNING,
    THE_FLOOR_IT_WAS_HOLDING,
    THE_REVISION_IT_WAS_ON,
    a_call_not_answered,
    a_capacity_restorer_that_puts_back,
    a_card_pin_descriptor_for,
    a_deployment_left,
    a_flag_setter,
    a_pin_descriptor_for,
    a_pin_to,
    a_resize_descriptor_for,
    a_restorer_that_puts_back,
    a_rollback_descriptor_for,
    a_rollout_of,
    a_rollout_reporting,
    a_scale_out_left_behind,
    an_accelerator_pin_left,
    an_accelerator_pin_restorer_that_puts_back,
    an_autoscaling_restorer_that_puts_back,
    it_does_not_say,
    it_leaves,
    it_reports,
    it_says,
    it_says_exactly,
    its_reconciliation_was_put_back,
    nothing_was_written,
    the_arrival_is,
    the_write_was_asked,
)

# A card somebody else had held the pods to before Argus did - the case where letting
# go is putting a pin back rather than removing one.
A_CARD_SOMEBODY_ELSE_CHOSE = "Tesla-T4"

# A count of exactly one, where the noun has to agree with it.
ONE_REPLICA = 1
# The count an autoscaler had moved the deployment to between the plan and the
# write - one more than the plan read, which is all that matters about it.
THE_COUNT_THE_AUTOSCALER_MOVED_IT_TO = THE_COUNT_IT_WAS_RUNNING + 1

# Where the kinds on the deployment platform log from.
THE_DEPLOYMENT_PLATFORM = "mitigation.kinds.deployment_platform"

# Every kind that restores two things, answering that only the first went back.
EVERY_HALF_RESTORE = [
    pytest.param(RollBackDeploymentKind(), lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: a_restorer_that_puts_back(revision=True, automated_sync=False),
                 id="rollback"),
    pytest.param(ScaleOutKind(), lambda: a_resize_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: a_capacity_restorer_that_puts_back(count=True, automated_sync=False),
                 id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: a_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: an_autoscaling_restorer_that_puts_back(floor=True,
                                                                automated_sync=False),
                 id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(), lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: an_accelerator_pin_restorer_that_puts_back(pin=True,
                                                                    automated_sync=False),
                 id="card-pin")
]

# What the platform calls a service it does not have under the service's own name.
THE_PLATFORM_S_NAME_FOR_IT: Final = "prod-some-application"

# Every kind that restores two things, with a way to build its restorer from
# whether each half went back - its own change first, the sync second.
EVERY_TWO_HALVED_RESTORE = [
    pytest.param(RollBackDeploymentKind(), lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 lambda change, sync: a_restorer_that_puts_back(revision=change,
                                                                automated_sync=sync),
                 id="rollback"),
    pytest.param(ScaleOutKind(), lambda: a_resize_descriptor_for(SOME_OTHER_SERVICE),
                 lambda change, sync: a_capacity_restorer_that_puts_back(count=change,
                                                                         automated_sync=sync),
                 id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: a_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda change, sync: an_autoscaling_restorer_that_puts_back(
                     floor=change, automated_sync=sync),
                 id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(), lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda change, sync: an_accelerator_pin_restorer_that_puts_back(
                     pin=change, automated_sync=sync),
                 id="card-pin")
]


class _ADescriptorFoundSyncing(Protocol):
    """A descriptor of a change, Argus having found it syncing itself or not."""

    def __call__(self, *, syncing: bool) -> UndoDescriptor:
        ...


class _AnAnswerLeavingIt(Protocol):
    """A restore's answer that left the change as found, saying what it found
    and whether Argus's suspension still stands."""

    def __call__(self, found: str, *, suspended: bool) -> object:
        ...


# Every kind of change a write tier can find somebody else's since: the kind,
# a descriptor of it Argus found syncing itself or not, the row it is put back
# through, and that tool's answer where it left the change as found - saying what
# it found, and whether Argus's suspension still stands.
EVERY_CHANGE_SOMEBODY_COULD_MAKE_THEIR_OWN = [
    pytest.param(RollBackDeploymentKind(),
                 lambda syncing: a_rollback_descriptor_for(SOME_OTHER_SERVICE,
                                                           was_reconciling_itself=syncing),
                 ROLLBACKS,
                 lambda found, suspended: a_deployment_left(found, still_suspended=suspended),
                 id="rollback"),
    pytest.param(ScaleOutKind(),
                 lambda syncing: a_resize_descriptor_for(SOME_OTHER_SERVICE,
                                                         was_reconciling_itself=syncing),
                 SCALE_OUTS,
                 lambda found, suspended: _a_capacity_left(found, still_suspended=suspended),
                 id="scale-out"),
    pytest.param(PinAutoscalerKind(),
                 lambda syncing: a_pin_descriptor_for(SOME_OTHER_SERVICE,
                                                      was_reconciling_itself=syncing),
                 AUTOSCALER_PINS,
                 lambda found, suspended: _an_autoscaling_left(found, still_suspended=suspended),
                 id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(),
                 lambda syncing: a_card_pin_descriptor_for(SOME_OTHER_SERVICE,
                                                           was_reconciling_itself=syncing),
                 ACCELERATOR_PINS,
                 lambda found, suspended: an_accelerator_pin_left(found,
                                                                  still_suspended=suspended),
                 id="card-pin")
]

# Every put-back to the deployment platform as it is said: the kind, a descriptor of
# its change Argus found syncing itself or not, the tool's answer where it put the
# whole of it back, and what is said of the change's own half.
EVERY_PUT_BACK_IN_WORDS = [
    pytest.param(RollBackDeploymentKind(),
                 lambda syncing: a_rollback_descriptor_for(SOME_OTHER_SERVICE,
                                                           was_reconciling_itself=syncing),
                 lambda: a_restorer_that_puts_back(),
                 "was put back on revision", id="rollback"),
    pytest.param(ScaleOutKind(),
                 lambda syncing: a_resize_descriptor_for(SOME_OTHER_SERVICE,
                                                         was_reconciling_itself=syncing),
                 lambda: a_capacity_restorer_that_puts_back(),
                 "was put back to", id="scale-out"),
    pytest.param(PinAutoscalerKind(),
                 lambda syncing: a_pin_descriptor_for(SOME_OTHER_SERVICE,
                                                      was_reconciling_itself=syncing),
                 lambda: an_autoscaling_restorer_that_puts_back(),
                 "had its autoscaler floor put back to", id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(),
                 lambda syncing: a_card_pin_descriptor_for(SOME_OTHER_SERVICE,
                                                           was_reconciling_itself=syncing),
                 lambda: an_accelerator_pin_restorer_that_puts_back(),
                 "had its pods let off", id="card-pin")
]

# The four kinds with a count to wait on, each with the action that asks it.
EVERY_KIND_WITH_SOMETHING_TO_WAIT_FOR = [
    pytest.param(RollBackDeploymentKind(),
                 lambda: RollBackDeployment(service=SOME_OTHER_SERVICE), id="rollback"),
    pytest.param(RestartServiceKind(), lambda: an_action_restarting(SOME_OTHER_SERVICE),
                 id="restart"),
    pytest.param(PinToAcceleratorKind(), lambda: a_pin_to(THE_CARD_IT_WAS_HELD_TO),
                 id="card-pin"),
    pytest.param(ScaleOutKind(), lambda: ScaleOut(service=SOME_OTHER_SERVICE),
                 id="scale-out")
]


# ---- performing ----


@pytest.mark.unit
def test_a_restart_asks_for_the_service_the_action_names() -> None:
    Scenario() \
        .given(restart := _a_restarter_bringing_up(SOME_SERVICE)) \
        .when(
            lambda: RestartServiceKind().perform(
                an_action_restarting(SOME_SERVICE), None, the_writes(restart_service=restart)
            )
        ) \
        .then(all_of(
            the_write_was_asked(restart, SOME_SERVICE),
            it_says(f"restarted [{SOME_SERVICE}]")
        ))


@pytest.mark.unit
def test_a_restart_leaves_no_way_back() -> None:
    # A withdrawal hours later reads the outcome and does what it says. There
    # is no prior value a restart could name, so the field is absent rather
    # than empty - and absent is the only state that cannot be misread.
    Scenario() \
        .given(restart := _a_restarter_bringing_up(SOME_SERVICE)) \
        .when(
            lambda: RestartServiceKind().perform(
                an_action_restarting(SOME_SERVICE), None, the_writes(restart_service=restart)
            )
        ) \
        .then(it_leaves(None))


@pytest.mark.unit
def test_a_rollback_is_written_from_the_plan_it_was_handed() -> None:
    # Not the application, and not a commit. Which entry to return to was
    # settled when the rollback was planned and recorded on the claim, and a
    # write handed anything less would work it out again from a history that
    # may have moved since.
    Scenario() \
        .given(
            the_plan := a_plan_of(a_rollback_descriptor_for(SOME_OTHER_SERVICE)),
            roll_back := a_call_answering(ROLLBACKS, the_plan.descriptor)
        ) \
        .when(
            lambda: RollBackDeploymentKind().perform(
                RollBackDeployment(service=SOME_OTHER_SERVICE), the_plan,
                the_writes(make=roll_back)
            )
        ) \
        .then(the_write_was_asked(roll_back, ROLLBACKS, the_plan))


@pytest.mark.unit
def test_a_rollback_names_the_revision_it_rolled_off_rather_than_the_platform_s_entry() -> None:
    # The entry is the platform's address for a revision, and means nothing to
    # a reader once the history has moved on; the commit is what they look up.
    Scenario() \
        .given(
            the_plan := a_plan_of(a_rollback_descriptor_for(SOME_OTHER_SERVICE)),
            roll_back := a_call_answering(ROLLBACKS, the_plan.descriptor)
        ) \
        .when(
            lambda: RollBackDeploymentKind().perform(
                RollBackDeployment(service=SOME_OTHER_SERVICE), the_plan,
                the_writes(make=roll_back)
            )
        ) \
        .then(all_of(
            it_says(f"[{THE_REVISION_IT_WAS_ON}]"),
            it_does_not_say("history entry")
        ))


@pytest.mark.unit
def test_a_rollback_leaves_the_way_back_the_write_answered_with() -> None:
    # The difference the record has to keep. A restart leaves nothing behind
    # and says so by carrying no descriptor; a rollback changed two things,
    # and a withdrawal hours later has to be able to put both of them back.
    #
    # What the write answered, which is the plan as it was handed over -
    # undated, since nothing yet says when a deployment's write landed.
    Scenario() \
        .given(
            the_plan := a_plan_of(a_rollback_descriptor_for(SOME_OTHER_SERVICE)),
            roll_back := a_call_answering(
                ROLLBACKS, what_it_left := the_plan.descriptor
            )
        ) \
        .when(
            lambda: RollBackDeploymentKind().perform(
                RollBackDeployment(service=SOME_OTHER_SERVICE), the_plan,
                the_writes(make=roll_back)
            )
        ) \
        .then(it_leaves(what_it_left))


@pytest.mark.unit
def test_a_scale_out_is_written_from_the_plan_it_was_handed() -> None:
    # No count of this layer's goes with it. What to scale to was the tier's to
    # resolve from what was running when it planned, and a figure named here
    # would be this layer asserting a fact about live state it has no way to
    # read.
    Scenario() \
        .given(
            the_plan := a_plan_of(a_resize_descriptor_for(SOME_OTHER_SERVICE)),
            scale_out := a_call_answering(SCALE_OUTS, the_plan.descriptor)
        ) \
        .when(
            lambda: ScaleOutKind().perform(
                ScaleOut(service=SOME_OTHER_SERVICE), the_plan,
                the_writes(make=scale_out)
            )
        ) \
        .then(the_write_was_asked(scale_out, SCALE_OUTS, the_plan))


@pytest.mark.unit
def test_a_scale_out_says_the_count_it_scaled_from_and_leaves_it_to_put_back() -> None:
    # The count it came *from*, which is what the descriptor records and what a
    # reader needs to know was undone. Where it went is the tier's to have
    # decided, and the tier reports that figure nowhere a sentence can quote it.
    Scenario() \
        .given(
            the_plan := a_plan_of(a_resize_descriptor_for(SOME_OTHER_SERVICE)),
            scale_out := a_call_answering(
                SCALE_OUTS, what_it_left := the_plan.descriptor
            )
        ) \
        .when(
            lambda: ScaleOutKind().perform(
                ScaleOut(service=SOME_OTHER_SERVICE), the_plan,
                the_writes(make=scale_out)
            )
        ) \
        .then(all_of(
            it_says(f"from [{THE_COUNT_IT_WAS_RUNNING}] replicas"),
            it_leaves(what_it_left)
        ))


@pytest.mark.unit
def test_a_scale_out_says_the_count_the_write_found_rather_than_the_one_planned() -> None:
    # An autoscaler moves a count between the plan and the write as a matter of
    # course, and the write scales out from the count it finds and records that
    # one. The sentence and the way back are the write's: the plan's count is
    # a figure the deployment was no longer running when Argus changed it, and
    # a withdrawal putting it back would be putting back a number nobody left.
    Scenario() \
        .given(
            the_plan := a_plan_of(a_resize_descriptor_for(SOME_OTHER_SERVICE)),
            scale_out := a_call_answering(
                SCALE_OUTS, what_it_left := a_resize_descriptor_for(
                    SOME_OTHER_SERVICE, was_replicas=THE_COUNT_THE_AUTOSCALER_MOVED_IT_TO
                )
            )
        ) \
        .when(
            lambda: ScaleOutKind().perform(
                ScaleOut(service=SOME_OTHER_SERVICE), the_plan,
                the_writes(make=scale_out)
            )
        ) \
        .then(all_of(
            it_says(f"from [{THE_COUNT_THE_AUTOSCALER_MOVED_IT_TO}] replicas"),
            it_does_not_say(f"[{THE_COUNT_IT_WAS_RUNNING}]"),
            it_leaves(what_it_left)
        ))


@pytest.mark.unit
def test_a_scale_out_from_one_replica_says_one_replica() -> None:
    # The count agrees with its noun: "[1] replicas" is the line a reader stops at.
    Scenario() \
        .given(
            the_plan := a_plan_of(
                a_resize_descriptor_for(SOME_OTHER_SERVICE, was_replicas=ONE_REPLICA)
            ),
            scale_out := a_call_answering(SCALE_OUTS, the_plan.descriptor)
        ) \
        .when(
            lambda: ScaleOutKind().perform(
                ScaleOut(service=SOME_OTHER_SERVICE), the_plan,
                the_writes(make=scale_out)
            )
        ) \
        .then(all_of(
            it_says(f"from [{ONE_REPLICA}] replica"),
            it_does_not_say(f"[{ONE_REPLICA}] replicas")
        ))


@pytest.mark.unit
def test_an_autoscaler_pin_says_which_floor_it_raised_and_to_what() -> None:
    # Both numbers, because an account of a pin is a transition and one of them is
    # half of it. The floor it came from is what a withdrawal puts back. The floor
    # it went to is the one a reader cannot reconstruct: the tier asks for whichever
    # is smaller of the declared ceiling and Argus's own cap, so a line naming the
    # destination as "its ceiling" is false in exactly the case nobody checks - and
    # names a number that belongs to somebody else's declaration rather than to
    # anything Argus wrote.
    Scenario() \
        .given(
            the_plan := a_plan_of(a_pin_descriptor_for(SOME_OTHER_SERVICE)),
            pin := a_call_answering(AUTOSCALER_PINS, the_plan.descriptor)
        ) \
        .when(
            lambda: PinAutoscalerKind().perform(
                PinAutoscaler(service=SOME_OTHER_SERVICE), the_plan, the_writes(make=pin)
            )
        ) \
        .then(all_of(
            it_says(f"from [{THE_FLOOR_IT_WAS_HOLDING}] replicas"),
            it_says(f"to [{THE_CEILING_IT_WAS_HELD_AT}]"),
            it_does_not_say("its ceiling")
        ))


@pytest.mark.unit
def test_an_autoscaler_pin_from_a_floor_of_one_replica_says_one_replica() -> None:
    Scenario() \
        .given(
            the_plan := a_plan_of(
                a_pin_descriptor_for(SOME_OTHER_SERVICE, was_min_replicas=ONE_REPLICA)
            ),
            pin := a_call_answering(AUTOSCALER_PINS, the_plan.descriptor)
        ) \
        .when(
            lambda: PinAutoscalerKind().perform(
                PinAutoscaler(service=SOME_OTHER_SERVICE), the_plan, the_writes(make=pin)
            )
        ) \
        .then(all_of(
            it_says(f"from [{ONE_REPLICA}] replica to"),
            it_does_not_say(f"[{ONE_REPLICA}] replicas")
        ))


@pytest.mark.unit
def test_an_autoscaler_pin_is_written_from_the_plan_it_was_handed() -> None:
    # The floor to raise it to was the tier's to resolve from the autoscaler's
    # own ceiling when it planned, and the write compares the autoscaler with
    # the plan before it touches it.
    Scenario() \
        .given(
            the_plan := a_plan_of(a_pin_descriptor_for(SOME_OTHER_SERVICE)),
            pin := a_call_answering(AUTOSCALER_PINS, the_plan.descriptor)
        ) \
        .when(
            lambda: PinAutoscalerKind().perform(
                PinAutoscaler(service=SOME_OTHER_SERVICE), the_plan, the_writes(make=pin)
            )
        ) \
        .then(the_write_was_asked(pin, AUTOSCALER_PINS, the_plan))


@pytest.mark.unit
def test_an_autoscaler_pin_leaves_the_way_back_the_write_answered_with() -> None:
    # Both floors and the suspended sync, which is what a withdrawal hours later
    # has to put back - and the write's answer, the plan as it was handed over
    # and undated, is the record of them the row keeps.
    Scenario() \
        .given(
            the_plan := a_plan_of(a_pin_descriptor_for(SOME_OTHER_SERVICE)),
            pin := a_call_answering(
                AUTOSCALER_PINS, what_it_left := the_plan.descriptor
            )
        ) \
        .when(
            lambda: PinAutoscalerKind().perform(
                PinAutoscaler(service=SOME_OTHER_SERVICE), the_plan, the_writes(make=pin)
            )
        ) \
        .then(it_leaves(what_it_left))


@pytest.mark.unit
def test_a_pin_to_a_card_is_written_from_the_plan_it_was_handed() -> None:
    # The card travels in the plan. Which card was worked out from where the
    # replicas started before the onset, which the tier never saw - so it was
    # named when the pin was planned, and the write holds the pods to the card
    # the claim recorded rather than to one it is told a second time.
    Scenario() \
        .given(
            the_plan := a_plan_of(a_card_pin_descriptor_for(SOME_OTHER_SERVICE)),
            pin_to_accelerator := a_call_answering(ACCELERATOR_PINS, the_plan.descriptor)
        ) \
        .when(
            lambda: PinToAcceleratorKind().perform(
                a_pin_to(THE_CARD_IT_WAS_HELD_TO), the_plan,
                the_writes(make=pin_to_accelerator)
            )
        ) \
        .then(the_write_was_asked(pin_to_accelerator, ACCELERATOR_PINS, the_plan))


@pytest.mark.unit
def test_a_pin_to_a_card_says_which_card_and_what_it_replaced() -> None:
    # Both ends, because an account of a pin is a transition. "Held to the V100"
    # alone reads as though the pods had been held to something else; what it
    # replaced is what a withdrawal puts back.
    Scenario() \
        .given(
            the_plan := a_plan_of(
                a_card_pin_descriptor_for(SOME_OTHER_SERVICE, was_pinned_to=None)
            ),
            pin_to_accelerator := a_call_answering(ACCELERATOR_PINS, the_plan.descriptor)
        ) \
        .when(
            lambda: PinToAcceleratorKind().perform(
                a_pin_to(THE_CARD_IT_WAS_HELD_TO), the_plan,
                the_writes(make=pin_to_accelerator)
            )
        ) \
        .then(all_of(
            it_says(f"[{SOME_OTHER_SERVICE}]'s pods to [{THE_CARD_IT_WAS_HELD_TO}]"),
            it_says("no card")
        ))


@pytest.mark.unit
def test_a_pin_over_another_card_names_the_card_it_replaced() -> None:
    # The other end of the transition, where somebody had already held the pods
    # to a card. Named rather than said as "a card", because that card is what a
    # withdrawal holds them to again.
    Scenario() \
        .given(
            the_plan := a_plan_of(a_card_pin_descriptor_for(
                SOME_OTHER_SERVICE, was_pinned_to=A_CARD_SOMEBODY_ELSE_CHOSE
            )),
            pin_to_accelerator := a_call_answering(ACCELERATOR_PINS, the_plan.descriptor)
        ) \
        .when(
            lambda: PinToAcceleratorKind().perform(
                a_pin_to(THE_CARD_IT_WAS_HELD_TO), the_plan,
                the_writes(make=pin_to_accelerator)
            )
        ) \
        .then(it_says(f"[{A_CARD_SOMEBODY_ELSE_CHOSE}]"))


@pytest.mark.unit
def test_a_pin_to_a_card_leaves_the_way_back_the_write_answered_with() -> None:
    # The card the pods were held to before, and the suspended sync - what a
    # withdrawal lets the pods off the card back to - as the write answered
    # them: the plan as it was handed over, undated.
    Scenario() \
        .given(
            the_plan := a_plan_of(a_card_pin_descriptor_for(
                SOME_OTHER_SERVICE, was_pinned_to=A_CARD_SOMEBODY_ELSE_CHOSE
            )),
            pin_to_accelerator := a_call_answering(
                ACCELERATOR_PINS, what_it_left := the_plan.descriptor
            )
        ) \
        .when(
            lambda: PinToAcceleratorKind().perform(
                a_pin_to(THE_CARD_IT_WAS_HELD_TO), the_plan,
                the_writes(make=pin_to_accelerator)
            )
        ) \
        .then(it_leaves(what_it_left))


# ---- how a change was put back ----


@pytest.mark.unit
def test_a_rollback_put_back_says_the_revision_it_was_put_back_to() -> None:
    Scenario() \
        .given(descriptor := a_rollback_descriptor_for(SOME_OTHER_SERVICE)) \
        .when(lambda: RollBackDeploymentKind().put_back_as(descriptor)) \
        .then(the_answer_was(f"to revision [{THE_REVISION_IT_WAS_ON}]"))


@pytest.mark.unit
def test_a_scale_out_put_back_says_which_count_it_was_put_back_to() -> None:
    # The count, not "the previous size". A reader picking the incident up has to
    # be able to tell what the deployment is running now without going to the
    # platform to ask, and the figure the tier read is the only honest one -
    # nothing else here ever knew it.
    Scenario() \
        .given(descriptor := a_resize_descriptor_for(SOME_OTHER_SERVICE)) \
        .when(lambda: ScaleOutKind().put_back_as(descriptor)) \
        .then(the_answer_was(f"to [{THE_COUNT_IT_WAS_RUNNING}] replicas"))


@pytest.mark.unit
def test_a_scale_out_put_back_to_one_replica_says_one_replica() -> None:
    Scenario() \
        .given(descriptor := a_resize_descriptor_for(SOME_OTHER_SERVICE,
                                                     was_replicas=ONE_REPLICA)) \
        .when(lambda: ScaleOutKind().put_back_as(descriptor)) \
        .then(the_answer_was(f"to [{ONE_REPLICA}] replica"))


@pytest.mark.unit
def test_an_autoscaler_pin_put_back_to_a_floor_of_one_replica_says_one_replica() -> None:
    Scenario() \
        .given(descriptor := a_pin_descriptor_for(SOME_OTHER_SERVICE,
                                                  was_min_replicas=ONE_REPLICA)) \
        .when(lambda: PinAutoscalerKind().put_back_as(descriptor)) \
        .then(the_answer_was(f"to an autoscaler floor of [{ONE_REPLICA}] replica"))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("was_pinned_to", "expected"),
    [
        (None, "to letting its pods run on any card"),
        (A_CARD_SOMEBODY_ELSE_CHOSE, f"to holding its pods to [{A_CARD_SOMEBODY_ELSE_CHOSE}]")
    ],
    ids=["held-to-no-card-before", "held-to-another-card-before"]
)
def test_a_pin_to_a_card_put_back_says_what_it_was_put_back_to(
    was_pinned_to: str | None, expected: str
) -> None:
    # Two different endings and both have to be said. A deployment held to no
    # card before is let go, and its pods may land anywhere again; one somebody
    # else had held to a card is held to that card again - which a sentence
    # saying "let go" would misreport as a pin removed.
    Scenario() \
        .given(
            descriptor := a_card_pin_descriptor_for(SOME_OTHER_SERVICE, was_pinned_to=was_pinned_to)
        ) \
        .when(lambda: PinToAcceleratorKind().put_back_as(descriptor)) \
        .then(the_answer_was(expected))


# ---- waiting for a change to arrive ----


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action"), EVERY_KIND_WITH_SOMETHING_TO_WAIT_FOR)
def test_the_rollout_asked_about_is_the_one_the_action_changed(
    kind: ActionKind[Any, Any], an_action: Callable[[], Action]
) -> None:
    # The service is the action's, and it is the kind that knows which field of
    # the action names it. A reader asked about anything else would report some
    # other deployment's rollout as this change arriving.
    Scenario() \
        .given(
            rollouts := a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE, updated=SOME_FLEET_SIZE
            )
        ) \
        .when(
            lambda: kind.arrival(an_action(), None, rollouts)()
        ) \
        .then(
            _the_rollout_was_asked_about(rollouts, SOME_OTHER_SERVICE)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action"), EVERY_KIND_WITH_SOMETHING_TO_WAIT_FOR)
def test_a_rollout_is_read_afresh_on_every_look(
    kind: ActionKind[Any, Any], an_action: Callable[[], Action]
) -> None:
    # The wait asks the same arrival again and again, and only a fresh read can
    # answer differently. An arrival that read the rollout once and kept the
    # answer would report a fleet still turning over for as long as the wait
    # lasted - and the change would be judged as one that never arrived.
    # Short of the replicas asked for, and not all of those serving on the new
    # revision - so neither count is met, and the window is still arriving for
    # every one of these kinds.
    still_turning_over = a_rollout_of(
        wanted=SOME_FLEET_SIZE, serving=HALF_THE_FLEET + 1, updated=HALF_THE_FLEET
    )
    turned_over = a_rollout_of(
        wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE, updated=SOME_FLEET_SIZE
    )

    Scenario() \
        .given(
            has_arrived := kind.arrival(
                an_action(), None, _rollouts_reading(still_turning_over, turned_over)
            )
        ) \
        .when(
            lambda: [has_arrived(), has_arrived()]
        ) \
        .then(
            _the_looks_answered([Arrival.STILL_ARRIVING, Arrival.ARRIVED])
        )


@pytest.mark.unit
def test_a_rollback_has_arrived_once_every_replica_runs_the_revision() -> None:
    # What the wait is waiting for. A rollback is accepted long before the pods
    # turn over, so the minutes in between are minutes the revision being rolled
    # back was still serving - and a verdict read off them is a verdict about the
    # wrong code.
    Scenario() \
        .given(
            every_replica_has_it := a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE,
                updated=SOME_FLEET_SIZE
            )
        ) \
        .when(
            lambda: RollBackDeploymentKind().arrival(
                RollBackDeployment(service=SOME_OTHER_SERVICE), None, every_replica_has_it
            )()
        ) \
        .then(
            the_arrival_is(Arrival.ARRIVED)
        )


@pytest.mark.unit
def test_a_rollback_is_still_arriving_while_the_fleet_is_split() -> None:
    # The ordinary condition of every deployment for a minute or two, and not a
    # fault. Nothing is judged yet and nothing is given up on.
    Scenario() \
        .given(
            half_of_them_have_it := a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE,
                updated=HALF_THE_FLEET
            )
        ) \
        .when(
            lambda: RollBackDeploymentKind().arrival(
                RollBackDeployment(service=SOME_OTHER_SERVICE), None, half_of_them_have_it
            )()
        ) \
        .then(
            the_arrival_is(Arrival.STILL_ARRIVING)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action"), EVERY_KIND_WITH_SOMETHING_TO_WAIT_FOR)
@pytest.mark.parametrize(
    ("paused", "failed", "arrival"),
    [
        (False, False, Arrival.STILL_ARRIVING),
        (True, False, Arrival.STILL_ARRIVING),
        (False, True, Arrival.WILL_NOT_ARRIVE)
    ],
    ids=["starting", "starting while paused", "past the deadline"]
)
def test_replicas_that_are_there_and_not_available_are_waited_for(
    kind: ActionKind[Any, Any],
    an_action: Callable[[], Action],
    arrival: Arrival,
    *, paused: bool,
    failed: bool
) -> None:
    # Every count is met seconds after the write, and the replicas are still
    # starting. Judged from here, a change that works is refuted and put back.
    #
    # A pause stops replicas being replaced, and every one here has been: it keeps
    # none of them from becoming available. A platform out of its own deadline
    # does say they are not coming.
    Scenario() \
        .given(
            one_still_starting := a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE, updated=SOME_FLEET_SIZE,
                unavailable=1, paused=paused, failed=failed
            )
        ) \
        .when(lambda: kind.arrival(an_action(), None, one_still_starting)()) \
        .then(the_arrival_is(arrival))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action"), EVERY_KIND_WITH_SOMETHING_TO_WAIT_FOR)
@pytest.mark.parametrize(
    ("updated", "paused", "failed"),
    [
        (SOME_FLEET_SIZE, False, False),
        (HALF_THE_FLEET, True, False),
        (HALF_THE_FLEET, False, True)
    ],
    ids=["every count met", "paused", "the rollout before it failed"]
)
def test_a_change_the_platform_has_not_looked_at_is_still_arriving(
    kind: ActionKind[Any, Any],
    an_action: Callable[[], Action],
    updated: int,
    *, paused: bool,
    failed: bool
) -> None:
    # The read right after the change is written. The counts and the failure are
    # of the rollout before it, and nothing the platform has yet to look at has
    # been stopped by a pause: an arrival here judges the change by minutes it was
    # not in force for, and giving up here wakes somebody about one on its way.
    Scenario() \
        .given(
            not_looked_at_yet := a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE, updated=updated,
                paused=paused, failed=failed, awaiting_the_platform=True
            )
        ) \
        .when(lambda: kind.arrival(an_action(), None, not_looked_at_yet)()) \
        .then(the_arrival_is(Arrival.STILL_ARRIVING))


@pytest.mark.unit
def test_a_rolling_update_the_platform_holds_will_not_arrive() -> None:
    # What ends the wait without anybody naming a length. A rolling update nobody
    # is advancing satisfies no count ever, so a check that only answered "arrived
    # or not" would have the loop poll until its lease expired and leave the
    # change applied for another worker to find.
    #
    # Paused outranks the counts, and that is the whole point of reading it: the
    # fleet below is split, so a caller without this answer would wait for a
    # convergence that is not coming.
    Scenario() \
        .given(
            the_platform_has_stopped := a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE,
                updated=HALF_THE_FLEET, paused=True
            )
        ) \
        .when(
            lambda: RollBackDeploymentKind().arrival(
                RollBackDeployment(service=SOME_OTHER_SERVICE), None, the_platform_has_stopped
            )()
        ) \
        .then(
            the_arrival_is(Arrival.WILL_NOT_ARRIVE)
        )


@pytest.mark.unit
def test_a_rolling_update_the_platform_reports_failed_will_not_arrive() -> None:
    # The other way a rollback is held, and one a pause does not cover: a
    # Deployment past the deadline it declares, or one whose pods cannot be
    # created, is not converging either - and Kubernetes does not measure the
    # deadline while paused, so a failed rollout is never also a paused one.
    Scenario() \
        .given(
            the_platform_has_given_up := a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE,
                updated=HALF_THE_FLEET, failed=True
            )
        ) \
        .when(
            lambda: RollBackDeploymentKind().arrival(
                RollBackDeployment(service=SOME_OTHER_SERVICE), None, the_platform_has_given_up
            )()
        ) \
        .then(
            the_arrival_is(Arrival.WILL_NOT_ARRIVE)
        )


@pytest.mark.unit
def test_a_change_already_in_force_when_the_update_was_paused_has_arrived() -> None:
    # The order the two questions are asked in, which shows only on a window where
    # both answers are available. A rolling update can be stopped after it has
    # finished - every replica already on the new revision, and the pause set on a
    # deployment with nothing left to converge - and that pause says nothing about
    # the change this action made, which is in force on every replica serving.
    #
    # Read pause-first, this window answers `WILL_NOT_ARRIVE`: Mitigation then
    # reports that the change never applied and wakes somebody about a mitigation
    # that applied completely. So landed is asked first, and the pause answers only
    # for a fleet that has not finished - the case above, and the only one it is
    # read for.
    Scenario() \
        .given(
            the_whole_fleet_updated_then_held := a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE,
                updated=SOME_FLEET_SIZE, paused=True
            )
        ) \
        .when(
            lambda: RollBackDeploymentKind().arrival(
                RollBackDeployment(service=SOME_OTHER_SERVICE), None,
                the_whole_fleet_updated_then_held
            )()
        ) \
        .then(
            the_arrival_is(Arrival.ARRIVED)
        )


@pytest.mark.unit
def test_added_capacity_has_not_arrived_until_the_replicas_are_running() -> None:
    # The other action with something to wait for, and the case that proves the two
    # questions are different. Every replica that exists is on the right revision,
    # so a rollback would be finished here - and the deployment is running half the
    # replicas it was told to, so the capacity this action asked for is not there.
    #
    # Judging now would measure the shortage the scale-out was meant to end and
    # refute the action for not having worked yet.
    Scenario() \
        .given(
            half_the_capacity_asked_for := a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=HALF_THE_FLEET,
                updated=HALF_THE_FLEET
            )
        ) \
        .when(
            lambda: ScaleOutKind().arrival(
                ScaleOut(service=SOME_OTHER_SERVICE), None, half_the_capacity_asked_for
            )()
        ) \
        .then(
            the_arrival_is(Arrival.STILL_ARRIVING)
        )


@pytest.mark.unit
def test_added_capacity_is_still_arriving_while_the_rollout_is_paused() -> None:
    # A pause stops a new template rolling out, and nothing else. The deployment
    # controller still scales a paused Deployment - `syncDeployment` hands it to
    # `sync`, whose first act is `scale` - so the replicas a scale-out asked for
    # are on their way whether or not the rollout is held.
    #
    # Read as a rollback reads it, this window answers `WILL_NOT_ARRIVE`, and the
    # walk escalates a scale-out the platform is in the middle of applying.
    Scenario() \
        .given(
            short_of_what_it_asked_for_and_paused := a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=HALF_THE_FLEET,
                updated=HALF_THE_FLEET, paused=True
            )
        ) \
        .when(
            lambda: ScaleOutKind().arrival(
                ScaleOut(service=SOME_OTHER_SERVICE), None,
                short_of_what_it_asked_for_and_paused
            )()
        ) \
        .then(
            the_arrival_is(Arrival.STILL_ARRIVING)
        )


@pytest.mark.unit
def test_added_capacity_the_platform_reports_it_cannot_create_will_not_arrive() -> None:
    # What does end a scale-out's wait, now that a pause does not. A namespace out
    # of quota, or a Deployment past the deadline it declares, is what Kubernetes
    # calls a failed Deployment, and the platform says so in a condition of its
    # own - a state, not a figure anybody here chose. Without it, a scale-out the
    # platform cannot satisfy polls until the lease expires.
    Scenario() \
        .given(
            the_platform_cannot_create_them := a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=HALF_THE_FLEET,
                updated=HALF_THE_FLEET, failed=True
            )
        ) \
        .when(
            lambda: ScaleOutKind().arrival(
                ScaleOut(service=SOME_OTHER_SERVICE), None, the_platform_cannot_create_them
            )()
        ) \
        .then(
            the_arrival_is(Arrival.WILL_NOT_ARRIVE)
        )


@pytest.mark.unit
def test_added_capacity_has_arrived_once_the_replicas_are_up() -> None:
    # And the same window a rollback would call unfinished: the fleet is at the
    # size it was told to be, and the replicas are not all on the newest revision.
    # One answer for both actions would be wrong for one of them.
    Scenario() \
        .given(
            the_capacity_is_there := a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE,
                updated=HALF_THE_FLEET
            )
        ) \
        .when(
            lambda: ScaleOutKind().arrival(
                ScaleOut(service=SOME_OTHER_SERVICE), None, the_capacity_is_there
            )()
        ) \
        .then(
            the_arrival_is(Arrival.ARRIVED)
        )


@pytest.mark.unit
@pytest.mark.parametrize("serving", [HALF_THE_FLEET, HALF_THE_FLEET - 1],
                         ids=["every one of them serving", "one still starting"])
def test_added_capacity_somebody_took_back_is_no_arrival(serving: int) -> None:
    # An autoscaler at its ceiling writes its own count over the one asked for, and the
    # deployment then has every replica it is asked for now. Judged from there, a change
    # that is not in place is refuted.
    Scenario() \
        .given(
            fewer_than_were_asked_for := a_rollout_reporting(
                wanted=HALF_THE_FLEET, serving=serving, updated=serving
            )
        ) \
        .when(
            lambda: ScaleOutKind().arrival(
                ScaleOut(service=SOME_OTHER_SERVICE),
                a_scale_out_left_behind(asked_for=SOME_FLEET_SIZE),
                fewer_than_were_asked_for
            )()
        ) \
        .then(the_arrival_is(Arrival.TAKEN_BACK))


@pytest.mark.unit
@pytest.mark.parametrize(("serving", "arrival"), [
    pytest.param(SOME_FLEET_SIZE, Arrival.STILL_ARRIVING, id="the ones added since to come"),
    pytest.param(SOME_FLEET_SIZE + 1, Arrival.ARRIVED, id="every one of them there")
])
def test_capacity_somebody_added_to_is_waited_for(serving: int, arrival: Arrival) -> None:
    # What was asked for is still asked for, and more: nothing was taken back.
    Scenario() \
        .given(
            more_than_were_asked_for := a_rollout_reporting(
                wanted=SOME_FLEET_SIZE + 1, serving=serving, updated=serving
            )
        ) \
        .when(
            lambda: ScaleOutKind().arrival(
                ScaleOut(service=SOME_OTHER_SERVICE),
                a_scale_out_left_behind(asked_for=SOME_FLEET_SIZE),
                more_than_were_asked_for
            )()
        ) \
        .then(the_arrival_is(arrival))


@pytest.mark.unit
def test_a_scale_out_recorded_without_its_count_arrives_by_what_is_asked_for_now() -> None:
    # A record of before the count was kept says nothing to compare with.
    Scenario() \
        .given(
            every_replica_is_there := a_rollout_reporting(
                wanted=HALF_THE_FLEET, serving=HALF_THE_FLEET, updated=HALF_THE_FLEET
            )
        ) \
        .when(
            lambda: ScaleOutKind().arrival(
                ScaleOut(service=SOME_OTHER_SERVICE),
                a_scale_out_left_behind(asked_for=NOT_RECORDED), every_replica_is_there
            )()
        ) \
        .then(the_arrival_is(Arrival.ARRIVED))


@pytest.mark.unit
def test_a_count_the_platform_has_yet_to_look_at_is_not_taken_back_yet() -> None:
    # Whether the platform has looked is asked first, here as for every kind.
    Scenario() \
        .given(
            not_looked_at_yet := a_rollout_reporting(
                wanted=HALF_THE_FLEET, serving=HALF_THE_FLEET, updated=HALF_THE_FLEET,
                awaiting_the_platform=True
            )
        ) \
        .when(
            lambda: ScaleOutKind().arrival(
                ScaleOut(service=SOME_OTHER_SERVICE),
                a_scale_out_left_behind(asked_for=SOME_FLEET_SIZE), not_looked_at_yet
            )()
        ) \
        .then(the_arrival_is(Arrival.STILL_ARRIVING))


# ---- putting a change back ----


@pytest.mark.unit
def test_a_rollback_is_put_back_by_the_restorer_rather_than_the_flag_setter() -> None:
    # Several kinds of change share the way back, and the one that is not a flag
    # must not reach the part that writes flags - which, before the descriptor
    # was a union, is exactly what would have happened.
    set_state = a_flag_setter()
    put_back = a_restorer_that_puts_back()

    Scenario() \
        .given(
            descriptor := a_rollback_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: RollBackDeploymentKind().undo(
                descriptor,
                the_way_back(make=set_state, put_back=put_back)
            )
        ) \
        .then(all_of(
            it_reports(Undone.RESTORED),
            nothing_was_written(set_state),
            _it_was_put_back_through(put_back, ROLLBACKS, descriptor),
            _it_says_what_is_still_changed(
                f"put back on revision [{descriptor.was_on.revision}], and"
            )
        ))


@pytest.mark.unit
def test_a_rollback_put_back_reports_the_application_as_its_subject() -> None:
    # An unwind holds several answers at once and has to say which is which.
    # A rollback is about an application, where a flag revert is about a flag.
    Scenario() \
        .given(
            descriptor := a_rollback_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: RollBackDeploymentKind().undo(
                descriptor, the_way_back(put_back=a_restorer_that_puts_back())
            )
        ) \
        .then(
            _it_is_about(SOME_OTHER_SERVICE)
        )


@pytest.mark.unit
def test_a_rollback_whose_reconciliation_could_not_be_restored_is_not_counted_as_undone() -> None:
    # The half that is easy to lose. The revision is back, so the deployment
    # looks right - and it is silently receiving nothing anybody ships to it,
    # because the reconciliation Argus suspended is still suspended. Reported
    # as not established, which is what escalates it to somebody.
    Scenario() \
        .given(
            descriptor := a_rollback_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: RollBackDeploymentKind().undo(
                descriptor,
                the_way_back(put_back=a_restorer_that_puts_back(
                    revision=True, automated_sync=False
                ))
            )
        ) \
        .then(all_of(
            it_reports(Undone.NOT_ESTABLISHED),
            _it_says_what_is_still_changed("automated sync")
        ))


@pytest.mark.unit
def test_a_restorer_that_raises_leaves_the_rollback_not_established() -> None:
    # Nothing raises out of an undo. An unwind runs over every change an
    # incident made, and one deployment nobody can reach must not stop the
    # others being put back.
    some_failure = "the platform refused"

    Scenario() \
        .given(
            descriptor := a_rollback_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: RollBackDeploymentKind().undo(
                descriptor,
                the_way_back(put_back=a_call_raising(
                    ROLLBACKS, RuntimeError(some_failure)
                ))
            )
        ) \
        .then(all_of(
            it_reports(Undone.NOT_ESTABLISHED),
            it_says_exactly(f"could not be put back on revision "
                            f"[{descriptor.was_on.revision}], and its automated sync may "
                            f"still be suspended: {some_failure}")
        ))


@pytest.mark.unit
def test_a_scale_out_is_put_back_by_the_capacity_restorer_and_nothing_else() -> None:
    # A resize sent to something that writes flags would be an undo writing to
    # the wrong system, and one sent through a rollback's row would put a
    # *revision* back on a deployment whose revision nobody touched.
    set_state = a_flag_setter()
    put_back = a_capacity_restorer_that_puts_back()

    Scenario() \
        .given(
            descriptor := a_resize_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: ScaleOutKind().undo(
                descriptor,
                the_way_back(make=set_state, put_back=put_back)
            )
        ) \
        .then(all_of(
            it_reports(Undone.RESTORED),
            nothing_was_written(set_state),
            _it_was_put_back_through(put_back, SCALE_OUTS, descriptor)
        ))


@pytest.mark.unit
def test_a_scale_out_put_back_reports_the_application_as_its_subject() -> None:
    Scenario() \
        .given(
            descriptor := a_resize_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: ScaleOutKind().undo(
                descriptor, the_way_back(put_back=a_capacity_restorer_that_puts_back())
            )
        ) \
        .then(
            _it_is_about(SOME_OTHER_SERVICE)
        )


@pytest.mark.unit
def test_a_scale_out_put_back_says_the_count_and_the_reconciliation_both_went() -> None:
    # Both halves in the sentence, because both were changed and a reader has
    # only this line. A withdrawal that said "the deployment was put back" would
    # leave the one silently damaging outcome unreadable: a deployment at its
    # declared size that the platform is no longer reconciling looks right from
    # every angle and receives nothing anybody ships to it.
    Scenario() \
        .given(
            descriptor := a_resize_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: ScaleOutKind().undo(
                descriptor, the_way_back(put_back=a_capacity_restorer_that_puts_back())
            )
        ) \
        .then(all_of(
            _it_says_what_is_still_changed(f"[{THE_COUNT_IT_WAS_RUNNING}] replicas"),
            _it_says_what_is_still_changed("automated sync was restored")
        ))


@pytest.mark.unit
def test_a_resize_whose_reconciliation_could_not_be_restored_is_not_counted_as_undone() -> None:
    # The quiet half. A deployment back at its declared size while the platform
    # is still not reconciling it looks right from every angle a reader has, and
    # receives nothing anybody ships to it.
    Scenario() \
        .given(
            descriptor := a_resize_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: ScaleOutKind().undo(
                descriptor,
                the_way_back(put_back=a_capacity_restorer_that_puts_back(
                    count=True, automated_sync=False
                ))
            )
        ) \
        .then(all_of(
            it_reports(Undone.NOT_ESTABLISHED),
            _it_says_what_is_still_changed("automated sync")
        ))


@pytest.mark.unit
def test_a_capacity_restorer_that_raises_leaves_the_resize_not_established() -> None:
    some_failure = "the platform would not answer"

    Scenario() \
        .given(
            descriptor := a_resize_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: ScaleOutKind().undo(
                descriptor,
                the_way_back(put_back=a_call_raising(
                    SCALE_OUTS, RuntimeError(some_failure)
                ))
            )
        ) \
        .then(all_of(
            it_reports(Undone.NOT_ESTABLISHED),
            _it_says_what_is_still_changed(some_failure)
        ))


@pytest.mark.unit
def test_a_scale_out_from_one_replica_put_back_says_one_replica() -> None:
    # The count agrees with its noun: "[1] replicas" is the line a reader
    # stops at.
    Scenario() \
        .given(descriptor := a_resize_descriptor_for(SOME_OTHER_SERVICE,
                                                     was_replicas=ONE_REPLICA)) \
        .when(
            lambda: ScaleOutKind().undo(
                descriptor, the_way_back(put_back=a_capacity_restorer_that_puts_back())
            )
        ) \
        .then(_it_says_what_is_still_changed(f"put back to [{ONE_REPLICA}] replica, and"))


@pytest.mark.unit
def test_a_scale_out_from_one_replica_that_could_not_be_put_back_says_one_replica() -> None:
    Scenario() \
        .given(descriptor := a_resize_descriptor_for(SOME_OTHER_SERVICE,
                                                     was_replicas=ONE_REPLICA)) \
        .when(
            lambda: ScaleOutKind().undo(
                descriptor,
                the_way_back(put_back=a_call_not_answered(SCALE_OUTS))
            )
        ) \
        .then(_it_says_what_is_still_changed(f"put back to [{ONE_REPLICA}] replica,"))


@pytest.mark.unit
def test_a_pin_is_put_back_by_the_autoscaling_restorer_and_nothing_else() -> None:
    # A pin sent through a scale-out's row would put a replica *count* back on a
    # deployment whose count Argus never set: the two act on the same number,
    # and only one of them wrote it.
    set_state = a_flag_setter()
    put_back = an_autoscaling_restorer_that_puts_back()

    Scenario() \
        .given(
            descriptor := a_pin_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: PinAutoscalerKind().undo(
                descriptor,
                the_way_back(make=set_state, put_back=put_back)
            )
        ) \
        .then(all_of(
            it_reports(Undone.RESTORED),
            nothing_was_written(set_state),
            _it_was_put_back_through(put_back, AUTOSCALER_PINS, descriptor)
        ))


@pytest.mark.unit
def test_a_pin_put_back_reports_the_application_as_its_subject() -> None:
    # An unwind holds several answers at once and has to say which is which. A
    # pin is about an application, as a rollback and a resize are.
    Scenario() \
        .given(
            descriptor := a_pin_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: PinAutoscalerKind().undo(
                descriptor,
                the_way_back(put_back=an_autoscaling_restorer_that_puts_back())
            )
        ) \
        .then(
            _it_is_about(SOME_OTHER_SERVICE)
        )


@pytest.mark.unit
def test_a_pin_whose_reconciliation_could_not_be_restored_is_not_counted_as_undone() -> None:
    # The half that is easy to lose, and the same half a rollback and a resize
    # can lose. The floor is back, so the controller is free to move again - and
    # the deployment is silently receiving nothing anybody ships to it, because
    # the reconciliation Argus suspended is still suspended.
    Scenario() \
        .given(
            descriptor := a_pin_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: PinAutoscalerKind().undo(
                descriptor,
                the_way_back(put_back=an_autoscaling_restorer_that_puts_back(
                    floor=True, automated_sync=False
                ))
            )
        ) \
        .then(all_of(
            it_reports(Undone.NOT_ESTABLISHED),
            _it_says_what_is_still_changed("automated sync")
        ))


@pytest.mark.unit
def test_an_autoscaling_restorer_that_raises_leaves_the_pin_not_established() -> None:
    some_failure = "the platform would not answer"

    Scenario() \
        .given(
            descriptor := a_pin_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: PinAutoscalerKind().undo(
                descriptor,
                the_way_back(put_back=a_call_raising(
                    AUTOSCALER_PINS, RuntimeError(some_failure)
                ))
            )
        ) \
        .then(all_of(
            it_reports(Undone.NOT_ESTABLISHED),
            _it_says_what_is_still_changed(some_failure)
        ))


@pytest.mark.unit
def test_a_pin_to_a_card_is_put_back_by_its_own_restorer_and_nothing_else() -> None:
    # A pin to a card sent through the autoscaler pin's row would write a floor
    # onto a deployment whose floor Argus never set: both are pins, and only one of
    # them wrote that field.
    put_back = an_accelerator_pin_restorer_that_puts_back()

    Scenario() \
        .given(
            descriptor := a_card_pin_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: PinToAcceleratorKind().undo(
                descriptor,
                the_way_back(put_back=put_back)
            )
        ) \
        .then(all_of(
            it_reports(Undone.RESTORED),
            _it_is_about(SOME_OTHER_SERVICE),
            _it_was_put_back_through(put_back, ACCELERATOR_PINS, descriptor)
        ))


@pytest.mark.unit
def test_a_pin_to_a_card_whose_reconciliation_could_not_be_restored_is_not_counted_as_undone(
) -> None:
    # The same half every action under a GitOps controller can lose. The pods
    # may land on any card again, and the deployment is silently receiving
    # nothing anybody ships to it.
    Scenario() \
        .given(
            descriptor := a_card_pin_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: PinToAcceleratorKind().undo(
                descriptor,
                the_way_back(
                    put_back=an_accelerator_pin_restorer_that_puts_back(
                        pin=True, automated_sync=False
                    )
                )
            )
        ) \
        .then(all_of(
            it_reports(Undone.NOT_ESTABLISHED),
            _it_says_what_is_still_changed("automated sync")
        ))


@pytest.mark.unit
def test_an_accelerator_pin_restorer_that_raises_leaves_the_pin_not_established() -> None:
    some_failure = "the platform would not answer"

    Scenario() \
        .given(
            descriptor := a_card_pin_descriptor_for(SOME_OTHER_SERVICE)
        ) \
        .when(
            lambda: PinToAcceleratorKind().undo(
                descriptor,
                the_way_back(put_back=a_call_raising(
                    ACCELERATOR_PINS, RuntimeError(some_failure)
                ))
            )
        ) \
        .then(all_of(
            it_reports(Undone.NOT_ESTABLISHED),
            _it_says_what_is_still_changed(some_failure)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "its", "dont_care_answer"),
                         EVERY_CHANGE_SOMEBODY_COULD_MAKE_THEIR_OWN)
@pytest.mark.parametrize("was_reconciling_itself", [True, False],
                         ids=["argus-suspended-sync", "sync-was-off-before-argus"])
def test_a_put_back_that_raised_says_the_sync_may_be_suspended_only_where_argus_had_stopped_it(
    kind: UndoableKind[Any], a_descriptor: _ADescriptorFoundSyncing,
    its: ChangeKind[Any, Any], dont_care_answer: _AnAnswerLeavingIt,
    *, was_reconciling_itself: bool
) -> None:
    # Whoever puts the change back by hand sees it fixed, and nothing shipped
    # afterwards arrives. This line is the only place they could learn why.
    Scenario() \
        .given(
            the_restore_raises := a_call_not_answered(its)
        ) \
        .when(
            lambda: kind.undo(a_descriptor(syncing=was_reconciling_itself),
                              the_way_back(put_back=the_restore_raises))
        ) \
        .then(all_of(
            it_reports(Undone.NOT_ESTABLISHED),
            _it_speaks_of_the_sync(expected=was_reconciling_itself),
            its_reconciliation_was_put_back(expected=None)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "its", "an_answer"),
                         EVERY_CHANGE_SOMEBODY_COULD_MAKE_THEIR_OWN)
def test_a_change_somebody_made_their_own_while_argus_s_suspension_stands_is_left_standing(
    kind: UndoableKind[Any], a_descriptor: _ADescriptorFoundSyncing,
    its: ChangeKind[Any, Any], an_answer: _AnAnswerLeavingIt
) -> None:
    # Neither put back nor simply left: the subject is no longer Argus's, and
    # the reconciliation Argus suspended is still suspended - resuming it would
    # have the platform re-apply git over what is there. Something of Argus's is
    # still in place, so a person has to decide it, and the sentence says why -
    # in the tier's own words for what it found, and none of Argus's for whose.
    Scenario() \
        .given(
            putting_back := the_way_back(
                put_back=a_call_answering(its, an_answer(SOME_FINDING, suspended=True))
            )
        ) \
        .when(
            lambda: kind.undo(a_descriptor(syncing=True), putting_back)
        ) \
        .then(all_of(
            it_reports(Undone.LEFT_STANDING),
            it_says_exactly(_left_standing_on(SOME_FINDING)),
            its_reconciliation_was_put_back(expected=False)
        ))


@pytest.mark.unit
def test_a_rollback_whose_sync_was_stopped_is_left_standing_and_said_to_be_nobody_s() -> None:
    # The platform stops a sync past its own time limit in the words it has for
    # one a person stopped, so the tier says it may have been either. Told in the
    # thread as somebody's change, a reader goes looking for who made it.
    the_sync_was_stopped = (f"the sync of [{SOME_OTHER_SERVICE}] that Argus's rollback asked for "
                            f"was terminated, by somebody or by the platform's own sync timeout "
                            f"where one is set")

    Scenario() \
        .given(
            putting_back := the_way_back(
                put_back=a_call_answering(
                    ROLLBACKS, a_deployment_left(the_sync_was_stopped, still_suspended=True))
            )
        ) \
        .when(
            lambda: RollBackDeploymentKind().undo(
                a_rollback_descriptor_for(SOME_OTHER_SERVICE), putting_back)
        ) \
        .then(all_of(
            it_reports(Undone.LEFT_STANDING),
            it_says_exactly(_left_standing_on(the_sync_was_stopped))
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "its", "an_answer"),
                         EVERY_CHANGE_SOMEBODY_COULD_MAKE_THEIR_OWN)
@pytest.mark.parametrize("was_reconciling_itself", [True, False],
                         ids=["argus-suspended-sync", "sync-was-off-before-argus"])
def test_a_change_somebody_made_their_own_with_nothing_of_argus_s_standing_is_left_as_found(
    kind: UndoableKind[Any], a_descriptor: _ADescriptorFoundSyncing,
    its: ChangeKind[Any, Any], an_answer: _AnAnswerLeavingIt, *, was_reconciling_itself: bool
) -> None:
    # Whatever Argus found: sync off before Argus came was never Argus's to
    # resume, and a person who reverted in git and turned sync back on has
    # ended Argus's suspension themselves. The write tier, which read the
    # platform, says which - so nothing of Argus's is left, and the change is
    # left as found, its sync as Argus found it. The tier wrote nothing and
    # answers that it put no sync back, so that answer is not what is carried.
    Scenario() \
        .given(
            putting_back := the_way_back(
                put_back=a_call_answering(its, an_answer(SOME_FINDING, suspended=False))
            )
        ) \
        .when(
            lambda: kind.undo(a_descriptor(syncing=was_reconciling_itself), putting_back)
        ) \
        .then(all_of(
            it_reports(Undone.LEFT_AS_FOUND),
            it_says_exactly(f"was left as found: {SOME_FINDING}"),
            its_reconciliation_was_put_back(expected=True)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "its", "nothing_back"), [
    pytest.param(RollBackDeploymentKind(), lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 ROLLBACKS,
                 lambda: DeploymentRestored(revision_put_back=False,
                                            reconciliation_put_back=False),
                 id="rollback"),
    pytest.param(ScaleOutKind(), lambda: a_resize_descriptor_for(SOME_OTHER_SERVICE),
                 SCALE_OUTS,
                 lambda: CapacityRestored(count_put_back=False, reconciliation_put_back=False),
                 id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: a_pin_descriptor_for(SOME_OTHER_SERVICE),
                 AUTOSCALER_PINS,
                 lambda: AutoscalingRestored(floor_put_back=False, reconciliation_put_back=False),
                 id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(), lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE),
                 ACCELERATOR_PINS,
                 lambda: AcceleratorPinRestored(pin_put_back=False, reconciliation_put_back=False),
                 id="card-pin")
])
def test_a_change_the_write_tier_could_not_read_is_not_established(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor],
    its: ChangeKind[Any, Any], nothing_back: Callable[[], object]
) -> None:
    # What a write tier answers where a read its check needed never came back:
    # nothing written, neither half back, nothing found. Not left as found -
    # nobody established that anybody changed anything - and not restored, so
    # somebody is told the change may still be out there.
    Scenario() \
        .given(
            putting_back := the_way_back(put_back=a_call_answering(its, nothing_back()))
        ) \
        .when(
            lambda: kind.undo(a_descriptor(), putting_back)
        ) \
        .then(
            it_reports(Undone.NOT_ESTABLISHED)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "a_restorer_putting_back"),
                         EVERY_TWO_HALVED_RESTORE)
@pytest.mark.parametrize(("change_put_back", "reconciliation_put_back"),
                         [(False, True), (True, False)],
                         ids=["only-the-reconciliation-came-back", "only-the-change-came-back"])
def test_a_change_only_partly_put_back_keeps_whether_its_reconciliation_came_back(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor],
    a_restorer_putting_back: Callable[[bool, bool], MagicMock],
    *, change_put_back: bool, reconciliation_put_back: bool
) -> None:
    # Either half failing is not established, and that alone cannot say which
    # half remains. A change whose own half failed while its sync was resumed
    # has no sync stopped, and an account reading only the outcome would say
    # it had.
    Scenario() \
        .given(
            putting_back := the_way_back(
                put_back=a_restorer_putting_back(change_put_back, reconciliation_put_back)
            )
        ) \
        .when(
            lambda: kind.undo(a_descriptor(), putting_back)
        ) \
        .then(all_of(
            it_reports(Undone.NOT_ESTABLISHED),
            its_reconciliation_was_put_back(expected=reconciliation_put_back)
        ))


@pytest.mark.unit
def test_a_sync_left_off_is_said_by_the_platform_s_name_where_that_is_another() -> None:
    # Whoever turns it back on looks for it on the platform, which has nothing under
    # the service's own name.
    Scenario() \
        .given(
            a_change := _called_something_else(a_resize_descriptor_for(SOME_OTHER_SERVICE)),
            putting_back := the_way_back(put_back=a_capacity_restorer_that_puts_back(
                count=True, automated_sync=False
            ))
        ) \
        .when(
            lambda: ScaleOutKind().undo(a_change, putting_back)
        ) \
        .then(
            it_says_exactly(f"was only partly put back - automated sync (of "
                            f"[{THE_PLATFORM_S_NAME_FOR_IT}], as the platform calls it) "
                            f"remains as Argus left it")
        )


@pytest.mark.unit
def test_a_suspension_left_standing_is_said_by_the_platform_s_name_where_that_is_another() -> None:
    Scenario() \
        .given(
            a_change := _called_something_else(a_resize_descriptor_for(SOME_OTHER_SERVICE)),
            putting_back := the_way_back(put_back=a_call_answering(
                SCALE_OUTS, _a_capacity_left(SOME_FINDING, still_suspended=True)
            ))
        ) \
        .when(
            lambda: ScaleOutKind().undo(a_change, putting_back)
        ) \
        .then(
            it_says_exactly(f"was left as it was found ({SOME_FINDING}) - and the reconciliation "
                            f"Argus suspended (of [{THE_PLATFORM_S_NAME_FOR_IT}], as the platform "
                            f"calls it) still stands, because resuming it would overwrite what "
                            f"was found")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "a_whole_restore", "said"),
                         EVERY_PUT_BACK_IN_WORDS)
@pytest.mark.parametrize("was_reconciling_itself", [True, False],
                         ids=["argus-suspended-sync", "sync-was-off-before-argus"])
def test_a_put_back_says_the_sync_was_restored_only_where_argus_had_stopped_it(
    kind: UndoableKind[Any], a_descriptor: _ADescriptorFoundSyncing,
    a_whole_restore: Callable[[], MagicMock], said: str, *, was_reconciling_itself: bool
) -> None:
    # Off before Argus came, the sync was stopped by somebody else and is off
    # still. Told it was restored, a reader takes the application for one its
    # platform holds to the repository, and nobody goes to look.
    Scenario() \
        .given(
            putting_back := the_way_back(put_back=a_whole_restore())
        ) \
        .when(
            lambda: kind.undo(a_descriptor(syncing=was_reconciling_itself), putting_back)
        ) \
        .then(all_of(
            it_reports(Undone.RESTORED),
            _it_says_what_is_still_changed(said),
            _it_speaks_of_the_sync(expected=was_reconciling_itself)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("was_reconciling_itself", [True, False],
                         ids=["argus-suspended-sync", "sync-was-off-before-argus"])
def test_a_count_left_to_its_autoscaler_is_put_back_and_says_so(
    *, was_reconciling_itself: bool
) -> None:
    # The count is the controller's, and was never Argus's to write back: what
    # was Argus's is the sync, and that was put back where it was suspended. So
    # the change is restored, and the sentence says the count went to the
    # autoscaler rather than naming a number nobody wrote.
    Scenario() \
        .given(
            descriptor := a_resize_descriptor_for(SOME_OTHER_SERVICE,
                                                  was_reconciling_itself=was_reconciling_itself)
        ) \
        .when(
            lambda: ScaleOutKind().undo(
                descriptor,
                the_way_back(put_back=a_call_answering(
                    SCALE_OUTS,
                    CapacityRestored(count_put_back=True, reconciliation_put_back=True,
                                     count_left_to_its_autoscaler=True)
                ))
            )
        ) \
        .then(all_of(
            it_reports(Undone.RESTORED),
            _it_says_what_is_still_changed("left to its autoscaler"),
            # And the account of the refutation says the same, rather than the
            # kind's usual ending, which names a count nobody wrote back.
            _it_is_said_as("left to its autoscaler"),
            # Both speak of the sync only where Argus had stopped it.
            _it_speaks_of_the_sync(expected=was_reconciling_itself),
            _its_own_ending_speaks_of_the_sync(expected=was_reconciling_itself)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "half_a_restore"), EVERY_HALF_RESTORE)
def test_a_change_only_partly_put_back_is_logged_as_a_warning(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor],
    half_a_restore: Callable[[], MagicMock],
    caplog: pytest.LogCaptureFixture
) -> None:
    # A deployment that looks right and receives nothing anybody ships to it,
    # which nobody looking at it would notice.
    Scenario() \
        .given(
            putting_back := the_way_back(put_back=half_a_restore())
        ) \
        .when(
            lambda: kind.undo(a_descriptor(), putting_back)
        ) \
        .then(
            one_record_was_logged(caplog, THE_DEPLOYMENT_PLATFORM, logging.WARNING,
                                  "change only partly put back",
                                  values={"subject": SOME_OTHER_SERVICE,
                                          "still_changed": "automated sync"})
        )


def _called_something_else(change: ReplicaUndo) -> ReplicaUndo:
    """`change`, to a service the platform has under `THE_PLATFORM_S_NAME_FOR_IT`."""
    return change.model_copy(update={"deployed_as": THE_PLATFORM_S_NAME_FOR_IT})


def _left_standing_on(found: str) -> str:
    """How a change left standing is said, the tier having `found` that."""
    return (f"was left as it was found ({found}) - and the reconciliation Argus suspended still "
            f"stands, because resuming it would overwrite what was found")


def _a_capacity_left(found: str, *, still_suspended: bool) -> CapacityRestored:
    """A scale-out the write tier left as somebody set it: nothing written."""
    return CapacityRestored(count_put_back=False, reconciliation_put_back=False,
                            left_because=found, reconciliation_still_suspended=still_suspended)


def _an_autoscaling_left(found: str, *, still_suspended: bool) -> AutoscalingRestored:
    """An autoscaler pin the write tier left as somebody set it: nothing written."""
    return AutoscalingRestored(floor_put_back=False, reconciliation_put_back=False,
                               left_because=found, reconciliation_still_suspended=still_suspended)


def _a_restarter_bringing_up(service: str) -> MagicMock:
    """Answers as the real restarter does - with the process that came up. The
    start time is arbitrary: what makes a restart checkable is that it moved."""
    dont_care_start_time = 1_756_000_600.0
    restart: MagicMock = create_autospec(PerformingWrites, instance=True).restart_service
    restart.return_value = RestartedService(
        service=service, process_start_time_seconds=dont_care_start_time
    )

    return restart


def _it_was_put_back_through(put_back: MagicMock,
                             its: ChangeKind[Any, Any],
                             descriptor: UndoDescriptor) -> Assertion[UndoAttempt]:
    """Put back once, by the tool of this row and no other, from the change as it
    was recorded."""
    def assertion(_attempt: UndoAttempt) -> bool:
        if put_back.call_args_list != [call(its, descriptor)]:
            raise AssertionError(
                f"Expected the change put back once as {call(its, descriptor)}, got "
                f"{put_back.call_args_list}."
            )

        return True

    return assertion


def _it_is_about(subject: str) -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if attempt.subject != subject:
            raise AssertionError(
                f"Expected the answer to be about [{subject}], and it was about "
                f"[{attempt.subject}]."
            )

        return True

    return assertion


def _it_says_what_is_still_changed(mentioned: str) -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if mentioned not in attempt.detail:
            raise AssertionError(
                f"Expected the report to name [{mentioned}], and it said: "
                f"{attempt.detail}"
            )

        return True

    return assertion


def _it_is_said_as(mentioned: str) -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if attempt.said_as is None or mentioned not in attempt.said_as:
            raise AssertionError(
                f"Expected the put-back said as something naming [{mentioned}], and "
                f"it was said as [{attempt.said_as}]."
            )

        return True

    return assertion


def _it_speaks_of_the_sync(*, expected: bool) -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if ("automated sync" in attempt.detail) is not expected:
            raise AssertionError(
                f"Expected the report {'to say' if expected else 'to say nothing of'} what "
                f"became of the automated sync, and it said [{attempt.detail}]."
            )

        return True

    return assertion


def _its_own_ending_speaks_of_the_sync(*, expected: bool) -> Assertion[UndoAttempt]:
    """The ending the account of a refutation takes in place of the kind's usual."""
    def assertion(attempt: UndoAttempt) -> bool:
        if ("automated sync" in (attempt.said_as or "")) is not expected:
            raise AssertionError(
                f"Expected the put-back's ending {'to say' if expected else 'to say nothing of'} "
                f"what became of the automated sync, and it was said as [{attempt.said_as}]."
            )

        return True

    return assertion


def _rollouts_reading(*progress: RolloutProgress) -> MagicMock:
    """A platform answering each read with the next of these, in turn."""
    rollouts: MagicMock = create_autospec(RolloutReader, instance=True)
    rollouts.side_effect = list(progress)

    return rollouts


def _the_looks_answered(expected: list[Arrival]) -> Assertion[list[Arrival]]:
    def assertion(answered: list[Arrival]) -> bool:
        if answered != expected:
            raise AssertionError(
                f"Expected the looks to answer {expected}, got {answered}"
            )

        return True

    return assertion


def _the_rollout_was_asked_about(rollouts: MagicMock,
                                 service: str) -> Assertion[Arrival]:
    """`call_args_list` compared directly, for the reason `the_write_was_asked`
    gives."""
    def assertion(dont_care_arrival: Arrival) -> bool:
        if rollouts.call_args_list != [call(service)]:
            raise AssertionError(
                f"Expected the rollout of [{service}] to be read once, got "
                f"{rollouts.call_args_list}"
            )

        return True

    return assertion
