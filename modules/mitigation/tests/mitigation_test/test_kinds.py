"""Each kind of action Argus takes: the write it makes and the words for it, what
it waits for, and how the change it made is put back.

Putting a change back is conditional, and for a flag the condition is a question
about the provider's record, not about the flag's current value: has anybody but
Argus changed this flag since Argus wrote it. A value comparison answers a
different question - what does the provider's evaluation cache currently serve -
and answers it wrongly for as long as that cache is stale, which is exactly the
window in which a human's deliberate change would be overwritten.

For a change to a deployment the condition is the write tier's to settle, where
it reads the platform inside the same held change that would write: the restore
answers either that it put the change back, or what it found instead and whether the
reconciliation Argus suspended still stands. A change left as it was found with
Argus's suspension still in place is left standing, which a person has to decide
about; one with nothing of Argus's still in place is left as found.

Waiting differs by kind too. Four kinds have a count to wait on - every pod being a
new one, or the replicas asked for being there - and the rest are in force once they are
acknowledged, a flag for as long as its service holds none of what it reads. A
put-back is waited for as well, by its own count, which is not always the change's.

The five kinds that leave a change behind are planned before they are claimed:
the write tier works out the change and when it read the state it worked it out
from, the walk writes that onto the claim, and the write is handed it back to
compare the estate with. A restart and a discard leave nothing to compare and
have no plan.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any, Final, Protocol, cast
from unittest.mock import MagicMock, call, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    one_record_was_logged,
    the_answer_was,
    the_same_error_reached_the_caller,
)
from core import RunLost
from core.stored import NOT_RECORDED, NotRecorded
from evidence_contract import PlatformSync, RolloutProgress
from mitigation import UndoAttempt, Undone
from mitigation.arriving import Arrival, an_action_in_force_at_once
from mitigation.kinds import (
    ActionKind,
    DiscardCacheEntriesKind,
    Performed,
    PinAutoscalerKind,
    PinToAcceleratorKind,
    RestartServiceKind,
    RevertFeatureFlagKind,
    RollBackDeploymentKind,
    ScaleOutKind,
    UndoableKind,
    arrival_of,
    kind_of,
    kind_of_where_a_flag_takes,
    kind_planning,
    kind_undoing,
    performed_as_recorded,
    put_back_arrival_of,
    still_argus_s,
    undo_change,
    undoing_kind_where_a_flag_takes,
)
from mitigation.tier_ports import PerformingWrites, PuttingBack, RolloutReader
from mitigation_contract import (
    ACCELERATOR_PINS,
    AUTOSCALER_PINS,
    FLAG_CHANGES,
    ROLLBACKS,
    SCALE_OUTS,
    AcceleratorPinRestored,
    AcceleratorPinUndo,
    Action,
    AutoscalerUndo,
    AutoscalingRestored,
    CapacityRestored,
    ChangeFound,
    ChangeKind,
    ChangeRefused,
    DeploymentRef,
    DeploymentRestored,
    DeploymentRollbackUndo,
    DiscardCacheEntries,
    FlagUndo,
    Made,
    NotMade,
    OnAFlag,
    OnAService,
    OnAServicesCard,
    PinAutoscaler,
    PinToAccelerator,
    Planned,
    ReplicaUndo,
    RestartedService,
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
    WriteTierUnreachable,
    a_change_made_since,
    a_refusal_saying_what_it_left,
    an_exhausted_action,
    with_what_it_left,
)

from mitigation_test.framework.assertions import was_asked
from mitigation_test.framework.builders import (
    ACTION_TIME,
    AClockSleptOn,
    WhetherOthersChangedIt,
    a_call_answering,
    a_call_raising,
    a_discard_removing,
    a_flag_planner,
    a_plan_of,
    an_action_restarting,
    an_action_setting,
    an_undo_descriptor_for,
    nobody_can_say,
    somebody_changed_it,
    the_way_back,
    the_writes,
)

SOME_FLAG = "monthly-spend-feature"

SOME_OTHER_SERVICE = "io-shop"
SOME_SERVICE = "kuki-service"
THE_REVISION_IT_WAS_ON = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"
THE_REVISION_IT_ROLLED_BACK_TO = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
# The size the deployment was running before Argus made it larger.
THE_COUNT_IT_WAS_RUNNING = 3
# What a write tier found where it left a change as somebody had set it since,
# in its own words.
SOME_FINDING = "revision [9b2c4e1] by [alice]"
# The floor the autoscaler was allowed to fall to before Argus held it still.
THE_FLOOR_IT_WAS_HOLDING = 3
# And the floor it was raised to, which is the ceiling here and is not always: the
# tier asks for whichever is smaller of the ceiling and Argus's own cap.
THE_CEILING_IT_WAS_HELD_AT = 6
# The card Argus held the deployment's pods to, and one somebody else had held
# them to before - the case where letting go is putting a pin back rather than
# removing one.
THE_CARD_IT_WAS_HELD_TO = "Tesla-V100-SXM2-16GB"
A_CARD_SOMEBODY_ELSE_CHOSE = "Tesla-T4"
SOME_CACHE_KEY = "io-shop:summary:shopper-3"
# The state a flag action asks for, which its plan is asked for beside the flag:
# the one thing about a flag change the tier could not work out for itself.
THE_STATE_THE_FLAG_IS_ASKED_INTO = True
# A count of exactly one, where the noun has to agree with it.
ONE_REPLICA = 1
# The count an autoscaler had moved the deployment to between the plan and the
# write - one more than the plan read, which is all that matters about it.
THE_COUNT_THE_AUTOSCALER_MOVED_IT_TO = THE_COUNT_IT_WAS_RUNNING + 1
# When the flag's write landed, as the write tier answers it. What tells that
# write's answer apart from the plan it was handed, which carries no such
# moment; a deployment's write answers with the plan undated.
THE_WRITE_LANDED_AT = ACTION_TIME

# Six replicas with three updated, which is the split an arrival reads and also
# the point at which an in-flight incompatibility fails the most requests.
SOME_FLEET_SIZE = 6
HALF_THE_FLEET = 3

# Where the kinds log from.
THE_KINDS = "mitigation.kinds"

# The case lists below hold ways to build what a case is handed rather than the
# things themselves. A lambda looks its names up when it is called, so the
# builders it calls can be defined further down, and every case is handed
# collaborators of its own rather than one mock shared with every other. The
# kinds themselves are shared: they hold nothing.

# Every kind of action, one of each, with the kind that takes it.
EVERY_KIND_OF_ACTION = [
    pytest.param(lambda: an_action_setting(SOME_FLAG, enabled=True),
                 RevertFeatureFlagKind, id="flag"),
    pytest.param(lambda: an_action_restarting(SOME_SERVICE), RestartServiceKind, id="restart"),
    pytest.param(lambda: RollBackDeployment(service=SOME_OTHER_SERVICE),
                 RollBackDeploymentKind, id="rollback"),
    pytest.param(lambda: ScaleOut(service=SOME_OTHER_SERVICE), ScaleOutKind, id="scale-out"),
    pytest.param(lambda: PinAutoscaler(service=SOME_OTHER_SERVICE),
                 PinAutoscalerKind, id="autoscaler-pin"),
    pytest.param(lambda: a_pin_to(THE_CARD_IT_WAS_HELD_TO), PinToAcceleratorKind,
                 id="card-pin"),
    pytest.param(lambda: a_discard_of(SOME_CACHE_KEY), DiscardCacheEntriesKind, id="discard")
]

# Every kind of change, one of each, with the kind that puts it back.
EVERY_KIND_OF_CHANGE = [
    pytest.param(lambda: an_undo_descriptor_for(SOME_FLAG), RevertFeatureFlagKind, id="flag"),
    pytest.param(lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 RollBackDeploymentKind, id="rollback"),
    pytest.param(lambda: a_resize_descriptor_for(SOME_OTHER_SERVICE), ScaleOutKind,
                 id="scale-out"),
    pytest.param(lambda: a_pin_descriptor_for(SOME_OTHER_SERVICE), PinAutoscalerKind,
                 id="autoscaler-pin"),
    pytest.param(lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE), PinToAcceleratorKind,
                 id="card-pin")
]

# Every kind of action that is planned, with a plan of it and the row its write
# is asked through.
EVERY_KIND_OF_PLANNED_WRITE = [
    pytest.param(RevertFeatureFlagKind(), lambda: an_action_setting(SOME_FLAG, enabled=True),
                 lambda: a_plan_of(a_planned_flag_change_for(SOME_FLAG, was_enabled=False)),
                 FLAG_CHANGES, id="flag"),
    pytest.param(RollBackDeploymentKind(), lambda: RollBackDeployment(service=SOME_OTHER_SERVICE),
                 lambda: a_plan_of(a_rollback_descriptor_for(SOME_OTHER_SERVICE)),
                 ROLLBACKS, id="rollback"),
    pytest.param(ScaleOutKind(), lambda: ScaleOut(service=SOME_OTHER_SERVICE),
                 lambda: a_plan_of(a_resize_descriptor_for(SOME_OTHER_SERVICE)),
                 SCALE_OUTS, id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: PinAutoscaler(service=SOME_OTHER_SERVICE),
                 lambda: a_plan_of(a_pin_descriptor_for(SOME_OTHER_SERVICE)),
                 AUTOSCALER_PINS, id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(), lambda: a_pin_to(THE_CARD_IT_WAS_HELD_TO),
                 lambda: a_plan_of(a_card_pin_descriptor_for(SOME_OTHER_SERVICE)),
                 ACCELERATOR_PINS, id="card-pin")
]

# The two kinds of action with nothing to plan, with the write that performs
# each.
EVERY_KIND_OF_UNPLANNED_WRITE = [
    pytest.param(RestartServiceKind(), lambda: an_action_restarting(SOME_SERVICE),
                 "restart_service", id="restart"),
    pytest.param(DiscardCacheEntriesKind(), lambda: a_discard_of(SOME_CACHE_KEY),
                 "discard_cache_entries", id="discard")
]

# Every kind of action that is planned, with the row its plan is asked through
# and what it is asked for with: the address the action names, and for a flag the
# state asked for and for a pin to a card the card - the two things the tier could
# not work out for itself.
EVERY_KIND_OF_PLAN = [
    pytest.param(RevertFeatureFlagKind(),
                 lambda: an_action_setting(SOME_FLAG, enabled=THE_STATE_THE_FLAG_IS_ASKED_INTO,
                                           service=SOME_SERVICE),
                 FLAG_CHANGES,
                 OnAFlag(flag=SOME_FLAG, service=SOME_SERVICE,
                         enabled=THE_STATE_THE_FLAG_IS_ASKED_INTO), id="flag"),
    pytest.param(RollBackDeploymentKind(), lambda: RollBackDeployment(service=SOME_OTHER_SERVICE),
                 ROLLBACKS, OnAService(service=SOME_OTHER_SERVICE), id="rollback"),
    pytest.param(ScaleOutKind(), lambda: ScaleOut(service=SOME_OTHER_SERVICE),
                 SCALE_OUTS, OnAService(service=SOME_OTHER_SERVICE), id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: PinAutoscaler(service=SOME_OTHER_SERVICE),
                 AUTOSCALER_PINS, OnAService(service=SOME_OTHER_SERVICE),
                 id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(), lambda: a_pin_to(THE_CARD_IT_WAS_HELD_TO),
                 ACCELERATOR_PINS,
                 OnAServicesCard(service=SOME_OTHER_SERVICE,
                                 accelerator=THE_CARD_IT_WAS_HELD_TO),
                 id="card-pin")
]

# Every kind of action, with what it says it would have done. The words are the
# whole of what these say: each is quoted after "did not" or "could not" in a line
# that exists to explain why nothing happened.
EVERY_INTENT = [
    pytest.param(RevertFeatureFlagKind(), lambda: an_action_setting(SOME_FLAG, enabled=True),
                 f"set flag [{SOME_FLAG}] ON", id="flag"),
    pytest.param(RestartServiceKind(), lambda: an_action_restarting(SOME_SERVICE),
                 f"restart [{SOME_SERVICE}]", id="restart"),
    pytest.param(RollBackDeploymentKind(), lambda: RollBackDeployment(service=SOME_OTHER_SERVICE),
                 f"roll [{SOME_OTHER_SERVICE}] back to its previous revision", id="rollback"),
    pytest.param(ScaleOutKind(), lambda: ScaleOut(service=SOME_OTHER_SERVICE),
                 f"scale [{SOME_OTHER_SERVICE}] out", id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: PinAutoscaler(service=SOME_OTHER_SERVICE),
                 f"stop [{SOME_OTHER_SERVICE}]'s autoscaler scaling it down", id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(), lambda: a_pin_to(THE_CARD_IT_WAS_HELD_TO),
                 f"hold [{SOME_OTHER_SERVICE}]'s pods to [{THE_CARD_IT_WAS_HELD_TO}]",
                 id="card-pin"),
    # Figures thrown away, never data deleted or a cache cleared: what goes is a
    # copy, and a verb suggesting otherwise would describe an action a reader
    # should be alarmed by.
    pytest.param(DiscardCacheEntriesKind(), lambda: a_discard_of(SOME_CACHE_KEY),
                 f"discard [{SOME_OTHER_SERVICE}]'s stale cached figures", id="discard")
]

# Every kind of change, with the kind that puts it back, the call and the row it
# puts it back through, and what the answer is about. One case each, because each
# kind's restore is its own.
EVERY_KIND_OF_RESTORE = [
    pytest.param(RollBackDeploymentKind(), lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back", ROLLBACKS, SOME_OTHER_SERVICE, id="rollback"),
    pytest.param(ScaleOutKind(), lambda: a_resize_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back", SCALE_OUTS, SOME_OTHER_SERVICE, id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: a_pin_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back", AUTOSCALER_PINS, SOME_OTHER_SERVICE,
                 id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(), lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back", ACCELERATOR_PINS, SOME_OTHER_SERVICE,
                 id="card-pin"),
    pytest.param(RevertFeatureFlagKind(),
                 lambda: an_undo_descriptor_for(SOME_FLAG, was_enabled=True),
                 "make", FLAG_CHANGES, SOME_FLAG, id="flag")
]

# Every kind of change, with the call that writes its put-back, and that call
# putting the whole of it back.
EVERY_WHOLE_RESTORE = [
    pytest.param(RollBackDeploymentKind(), lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back", lambda: _a_restorer_that_puts_back(), id="rollback"),
    pytest.param(ScaleOutKind(), lambda: a_resize_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back", lambda: _a_capacity_restorer_that_puts_back(),
                 id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: a_pin_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back", lambda: _an_autoscaling_restorer_that_puts_back(),
                 id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(), lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE),
                 "put_back",
                 lambda: _an_accelerator_pin_restorer_that_puts_back(), id="card-pin"),
    pytest.param(RevertFeatureFlagKind(),
                 lambda: an_undo_descriptor_for(SOME_FLAG, was_enabled=True),
                 "make", lambda: _a_flag_setter(), id="flag")
]

# Every kind that restores two things, answering that only the first went back.
EVERY_HALF_RESTORE = [
    pytest.param(RollBackDeploymentKind(), lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: _a_restorer_that_puts_back(revision=True, automated_sync=False),
                 id="rollback"),
    pytest.param(ScaleOutKind(), lambda: a_resize_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: _a_capacity_restorer_that_puts_back(count=True, automated_sync=False),
                 id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: a_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: _an_autoscaling_restorer_that_puts_back(floor=True,
                                                                 automated_sync=False),
                 id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(), lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: _an_accelerator_pin_restorer_that_puts_back(pin=True,
                                                                     automated_sync=False),
                 id="card-pin")
]

# What the platform calls a service it does not have under the service's own name.
THE_PLATFORM_S_NAME_FOR_IT: Final = "prod-some-application"

# Every kind that restores two things, with a way to build its restorer from
# whether each half went back - its own change first, the sync second.
EVERY_TWO_HALVED_RESTORE = [
    pytest.param(RollBackDeploymentKind(), lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 lambda change, sync: _a_restorer_that_puts_back(revision=change,
                                                                 automated_sync=sync),
                 id="rollback"),
    pytest.param(ScaleOutKind(), lambda: a_resize_descriptor_for(SOME_OTHER_SERVICE),
                 lambda change, sync: _a_capacity_restorer_that_puts_back(count=change,
                                                                          automated_sync=sync),
                 id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: a_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda change, sync: _an_autoscaling_restorer_that_puts_back(
                     floor=change, automated_sync=sync),
                 id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(), lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda change, sync: _an_accelerator_pin_restorer_that_puts_back(
                     pin=change, automated_sync=sync),
                 id="card-pin")
]

# Every answer but a restore, with the way back that brings it about.
EVERY_ANSWER_BUT_A_RESTORE = [
    pytest.param(RollBackDeploymentKind(), lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=_a_restorer_that_puts_back(automated_sync=False)),
                 id="rollback-partly"),
    pytest.param(RollBackDeploymentKind(), lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=_a_call_not_answered(ROLLBACKS)),
                 id="rollback-refused"),
    pytest.param(ScaleOutKind(), lambda: a_resize_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=_a_capacity_restorer_that_puts_back(automated_sync=False)),
                 id="scale-out-partly"),
    pytest.param(ScaleOutKind(), lambda: a_resize_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=_a_call_not_answered(SCALE_OUTS)),
                 id="scale-out-refused"),
    pytest.param(PinAutoscalerKind(), lambda: a_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=_an_autoscaling_restorer_that_puts_back(
                         automated_sync=False)),
                 id="autoscaler-pin-partly"),
    pytest.param(PinAutoscalerKind(), lambda: a_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=_a_call_not_answered(AUTOSCALER_PINS)),
                 id="autoscaler-pin-refused"),
    pytest.param(PinToAcceleratorKind(), lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=_an_accelerator_pin_restorer_that_puts_back(
                         automated_sync=False)),
                 id="card-pin-partly"),
    pytest.param(PinToAcceleratorKind(), lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(
                     put_back=_a_call_not_answered(ACCELERATOR_PINS)),
                 id="card-pin-refused"),
    pytest.param(RevertFeatureFlagKind(),
                 lambda: an_undo_descriptor_for(SOME_FLAG, was_enabled=True),
                 lambda: the_way_back(was_flag_changed_by_others_since=somebody_changed_it()),
                 id="flag-left-as-found"),
    pytest.param(RevertFeatureFlagKind(),
                 lambda: an_undo_descriptor_for(SOME_FLAG, was_enabled=True),
                 lambda: the_way_back(was_flag_changed_by_others_since=nobody_can_say()),
                 id="flag-unaccounted-for"),
    pytest.param(RevertFeatureFlagKind(),
                 lambda: an_undated_flag_change_for(SOME_FLAG),
                 lambda: the_way_back(),
                 id="flag-undated"),
    pytest.param(RevertFeatureFlagKind(),
                 lambda: an_undo_descriptor_for(SOME_FLAG, was_enabled=True),
                 lambda: the_way_back(make=_a_call_not_answered(FLAG_CHANGES)),
                 id="flag-refused"),
    pytest.param(RollBackDeploymentKind(), lambda: a_rollback_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(put_back=a_call_answering(
                     ROLLBACKS, _a_deployment_left(SOME_FINDING, still_suspended=True))),
                 id="rollback-left-standing"),
    pytest.param(PinToAcceleratorKind(), lambda: a_card_pin_descriptor_for(SOME_OTHER_SERVICE),
                 lambda: the_way_back(put_back=a_call_answering(
                     ACCELERATOR_PINS,
                     _an_accelerator_pin_left(SOME_FINDING, still_suspended=False))),
                 id="card-pin-left-as-found")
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
                 lambda found, suspended: _a_deployment_left(found, still_suspended=suspended),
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
                 lambda found, suspended: _an_accelerator_pin_left(found,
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
                 lambda: _a_restorer_that_puts_back(),
                 "was put back on revision", id="rollback"),
    pytest.param(ScaleOutKind(),
                 lambda syncing: a_resize_descriptor_for(SOME_OTHER_SERVICE,
                                                         was_reconciling_itself=syncing),
                 lambda: _a_capacity_restorer_that_puts_back(),
                 "was put back to", id="scale-out"),
    pytest.param(PinAutoscalerKind(),
                 lambda syncing: a_pin_descriptor_for(SOME_OTHER_SERVICE,
                                                      was_reconciling_itself=syncing),
                 lambda: _an_autoscaling_restorer_that_puts_back(),
                 "had its autoscaler floor put back to", id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(),
                 lambda syncing: a_card_pin_descriptor_for(SOME_OTHER_SERVICE,
                                                           was_reconciling_itself=syncing),
                 lambda: _an_accelerator_pin_restorer_that_puts_back(),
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


# ---- which kind ----


@pytest.mark.unit
@pytest.mark.parametrize(("an_action", "expected"), EVERY_KIND_OF_ACTION)
def test_each_kind_of_action_is_taken_by_its_own_kind(
    an_action: Callable[[], Action], expected: type
) -> None:
    # One example of each member of the union. The `match` behind this is what
    # the type checker holds exhaustive; what it cannot hold is that each arm
    # returns the right kind rather than the one beside it.
    Scenario() \
        .given(action := an_action()) \
        .when(lambda: kind_of(action)) \
        .then(_it_is_a(expected))


@pytest.mark.unit
@pytest.mark.parametrize(("a_descriptor", "expected"), EVERY_KIND_OF_CHANGE)
def test_each_kind_of_change_is_put_back_by_the_kind_that_made_it(
    a_descriptor: Callable[[], UndoDescriptor], expected: type
) -> None:
    # A change routed to another kind's undo is the dispatch the descriptor
    # union exists to rule out: a rollback sent to something that writes flags,
    # or a pin to a card sent to the autoscaler's restorer.
    Scenario() \
        .given(descriptor := a_descriptor()) \
        .when(lambda: kind_undoing(descriptor)) \
        .then(_it_is_a(expected))


# ---- planning ----


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "its", "expected"), EVERY_KIND_OF_PLAN)
def test_each_kind_is_planned_by_the_write_tier_for_what_its_action_names(
    kind: UndoableKind[Any], an_action: Callable[[], Action], its: ChangeKind[Any, Any],
    expected: object
) -> None:
    # Through the write tier, which is where the write that is handed the plan
    # compares the estate with it: one port for the read and the compare, and
    # for a flag the admin read only that tier holds the token for. What the
    # tier answers is the plan, and nothing here works it out again - so any
    # plan would do, and one shape stands in for all five.
    Scenario() \
        .given(
            the_plan_answered := a_plan_of(a_resize_descriptor_for(SOME_OTHER_SERVICE)),
            planning := a_call_answering(its, the_plan_answered)
        ) \
        .when(
            lambda: kind.plan(an_action(), the_writes(plan=planning))
        ) \
        .then(all_of(
            _the_planner_was_asked(planning, its, expected),
            _it_is_the_plan(the_plan_answered)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "its", "dont_care_asked"), EVERY_KIND_OF_PLAN)
def test_a_plan_writes_nothing(
    kind: UndoableKind[Any], an_action: Callable[[], Action], its: ChangeKind[Any, Any],
    dont_care_asked: object
) -> None:
    # A plan is made before the claim, and a change made before the claim is
    # one no row records - the withdrawal would never find it, and the write-up
    # would never say it happened.
    Scenario() \
        .given(
            writes := the_writes(plan=a_call_answering(
                its, a_plan_of(a_resize_descriptor_for(SOME_OTHER_SERVICE))
            ))
        ) \
        .when(
            lambda: kind.plan(an_action(), writes)
        ) \
        .then(
            _nothing_was_written_through(writes)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "its", "dont_care_asked"), EVERY_KIND_OF_PLAN)
def test_a_plan_refused_reaches_whoever_planned_it_as_the_tier_raised_it(
    kind: UndoableKind[Any], an_action: Callable[[], Action], its: ChangeKind[Any, Any],
    dont_care_asked: object
) -> None:
    # A deployment already as large as Argus may make it, or a flag already as
    # asked, is refused at the plan as the write used to refuse it - and which
    # refusal it was decides the verdict, from the refusal's own kind. A kind
    # that caught it, or wrapped it, would turn an exhausted action into an
    # escalation.
    dont_care_refusal = "nothing left to do"
    exhausted = ChangeRefused(an_exhausted_action(dont_care_refusal))

    Scenario() \
        .given(
            nothing_left_to_do := a_call_raising(its, exhausted)
        ) \
        .when(attempting(
            lambda: kind.plan(an_action(), the_writes(plan=nothing_left_to_do))
        )) \
        .then(
            the_same_error_reached_the_caller(exhausted)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "dont_care_its", "dont_care_asked"),
                         EVERY_KIND_OF_PLAN)
def test_every_action_that_leaves_a_change_behind_is_planned_by_its_own_kind(
    kind: UndoableKind[Any], an_action: Callable[[], Action],
    dont_care_its: ChangeKind[Any, Any], dont_care_asked: object
) -> None:
    # Taken for one with nothing to plan, an action is claimed with no plan, and its write
    # has nothing to compare the estate with.
    Scenario() \
        .given(action := an_action()) \
        .when(
            lambda: kind_planning(action)
        ) \
        .then(
            _it_is_a(type(kind))
        )


# ---- performing ----


@pytest.mark.unit
def test_a_flag_revert_sets_the_flag_to_the_state_it_names_from_its_plan() -> None:
    # The plan, and not the flag's name: the write compares the provider's
    # history since the plan's read before it writes anything, so a write handed
    # the name alone would have nothing to compare with.
    some_old_state = False

    Scenario() \
        .given(
            the_plan := a_plan_of(a_planned_flag_change_for(SOME_FLAG, was_enabled=some_old_state)),
            set_state := a_call_answering(
                FLAG_CHANGES, what_it_left := _as_written(the_plan.descriptor)
            )
        ) \
        .when(
            lambda: RevertFeatureFlagKind().perform(
                an_action_setting(SOME_FLAG, enabled=(not some_old_state)),
                the_plan,
                the_writes(make=set_state)
            )
        ) \
        .then(all_of(
            _the_write_was_asked(set_state, FLAG_CHANGES, the_plan),
            _it_says(f"set flag [{SOME_FLAG}] ON"),
            _it_leaves(what_it_left)
        ))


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
            _the_write_was_asked(restart, SOME_SERVICE),
            _it_says(f"restarted [{SOME_SERVICE}]")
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
        .then(_it_leaves(None))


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
        .then(_the_write_was_asked(roll_back, ROLLBACKS, the_plan))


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
            _it_says(f"[{THE_REVISION_IT_WAS_ON}]"),
            _it_does_not_say("history entry")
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
        .then(_it_leaves(what_it_left))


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
        .then(_the_write_was_asked(scale_out, SCALE_OUTS, the_plan))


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
            _it_says(f"from [{THE_COUNT_IT_WAS_RUNNING}] replicas"),
            _it_leaves(what_it_left)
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
            _it_says(f"from [{THE_COUNT_THE_AUTOSCALER_MOVED_IT_TO}] replicas"),
            _it_does_not_say(f"[{THE_COUNT_IT_WAS_RUNNING}]"),
            _it_leaves(what_it_left)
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
            _it_says(f"from [{ONE_REPLICA}] replica"),
            _it_does_not_say(f"[{ONE_REPLICA}] replicas")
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
            _it_says(f"from [{THE_FLOOR_IT_WAS_HOLDING}] replicas"),
            _it_says(f"to [{THE_CEILING_IT_WAS_HELD_AT}]"),
            _it_does_not_say("its ceiling")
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
            _it_says(f"from [{ONE_REPLICA}] replica to"),
            _it_does_not_say(f"[{ONE_REPLICA}] replicas")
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
        .then(_the_write_was_asked(pin, AUTOSCALER_PINS, the_plan))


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
        .then(_it_leaves(what_it_left))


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
        .then(_the_write_was_asked(pin_to_accelerator, ACCELERATOR_PINS, the_plan))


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
            _it_says(f"[{SOME_OTHER_SERVICE}]'s pods to [{THE_CARD_IT_WAS_HELD_TO}]"),
            _it_says("no card")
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
        .then(_it_says(f"[{A_CARD_SOMEBODY_ELSE_CHOSE}]"))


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
        .then(_it_leaves(what_it_left))


@pytest.mark.unit
def test_a_discard_reports_the_count_the_store_gave_back() -> None:
    # The figure is the store's, and that is the whole reason this action can be
    # judged by its own answer. Three keys were named and the store found two of
    # them: an entry something else had already discarded is an entry absent,
    # which is what the incident needed - so two is honest and three would be a
    # number Argus made up about a world it had not looked at.
    #
    # Bracketed, as every figure a detail quotes is, so the assertion cannot be
    # satisfied by a digit that happens to fall in some other part of the line.
    some_keys = (
        SOME_CACHE_KEY,
        "io-shop:summary:shopper-7",
        "io-shop:summary:shopper-9"
    )
    fewer_than_were_named = len(some_keys) - 1

    Scenario() \
        .given(the_store_found_fewer := a_discard_removing(fewer_than_were_named)) \
        .when(
            lambda: DiscardCacheEntriesKind().perform(
                a_discard_of(*some_keys), None,
                the_writes(discard_cache_entries=the_store_found_fewer)
            )
        ) \
        .then(all_of(
            _it_says(f"[{fewer_than_were_named}]"),
            _it_does_not_say(f"[{len(some_keys)}]")
        ))


@pytest.mark.unit
def test_a_discard_is_made_in_the_cache_of_the_service_the_action_names() -> None:
    dont_care_count = 1

    Scenario() \
        .given(discarding := a_discard_removing(dont_care_count)) \
        .when(
            lambda: DiscardCacheEntriesKind().perform(
                a_discard_of(SOME_CACHE_KEY), None, the_writes(discard_cache_entries=discarding)
            )
        ) \
        .then(_the_write_was_asked(discarding, SOME_OTHER_SERVICE, (SOME_CACHE_KEY,)))


@pytest.mark.unit
def test_a_discard_leaves_no_way_back() -> None:
    # The only action that changes something persistent and still owes no undo.
    # A restart records no descriptor because it changed nothing to record; this
    # changed something and there is nothing to restore: the entries were a copy
    # of records it never touched, so writing the old figures back would be
    # recreating the incident.
    dont_care_count = 1

    Scenario() \
        .given(the_store_found_it := a_discard_removing(dont_care_count)) \
        .when(
            lambda: DiscardCacheEntriesKind().perform(
                a_discard_of(SOME_CACHE_KEY), None,
                the_writes(discard_cache_entries=the_store_found_it)
            )
        ) \
        .then(_it_leaves(None))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "a_plan", "its"), EVERY_KIND_OF_PLANNED_WRITE)
def test_a_refusal_reaches_whoever_took_the_action_as_the_tier_raised_it(
    kind: UndoableKind[Any], an_action: Callable[[], Action],
    a_plan: Callable[[], Planned[Any]], its: ChangeKind[Any, Any]
) -> None:
    # Which refusal it was is what decides the verdict - an exhausted action is
    # passed over, an unreachable platform narrows the walk, anything else
    # escalates - and that is decided by whoever took the action, from the
    # refusal's own kind. A kind that caught it, or wrapped it, would turn
    # every one of the three into the third.
    dont_care_refusal = "nothing left to do"
    exhausted = ChangeRefused(an_exhausted_action(dont_care_refusal))

    Scenario() \
        .given(
            nothing_left_to_do := a_call_raising(its, exhausted)
        ) \
        .when(attempting(
            lambda: kind.perform(an_action(), a_plan(), the_writes(make=nothing_left_to_do))
        )) \
        .then(
            the_same_error_reached_the_caller(exhausted)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "write"), EVERY_KIND_OF_UNPLANNED_WRITE)
def test_a_refusal_of_an_action_with_no_plan_reaches_whoever_took_it_as_the_tier_raised_it(
    kind: ActionKind[Any, Any], an_action: Callable[[], Action], write: str
) -> None:
    # The same, for the two kinds that leave nothing to compare and are
    # performed from no plan at all.
    dont_care_refusal = "nothing left to do"
    exhausted = ChangeRefused(an_exhausted_action(dont_care_refusal))

    Scenario() \
        .given(
            nothing_left_to_do := _a_write_refusing(write, exhausted)
        ) \
        .when(attempting(
            lambda: kind.perform(an_action(), None, the_writes(**{write: nothing_left_to_do}))
        )) \
        .then(
            the_same_error_reached_the_caller(exhausted)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "a_plan", "its"), EVERY_KIND_OF_PLANNED_WRITE)
def test_a_change_made_since_the_plan_reaches_whoever_took_the_action_as_the_tier_raised_it(
    kind: UndoableKind[Any], an_action: Callable[[], Action],
    a_plan: Callable[[], Planned[Any]], its: ChangeKind[Any, Any]
) -> None:
    # The refusal that says somebody is acting on the service now. It escalates
    # where an exhausted action is passed over, and the walk tells the two apart
    # by the refusal's kind - so a kind that caught it, or wrapped it, would
    # have Argus act on the next candidate beside a person already acting.
    dont_care_finding = "the count is [5], and the plan found [3]"
    changed_since = ChangeRefused(a_change_made_since(dont_care_finding,
                                                      left_behind=None, performed=False))

    Scenario() \
        .given(
            somebody_has_been_in_there := a_call_raising(its, changed_since)
        ) \
        .when(attempting(
            lambda: kind.perform(an_action(), a_plan(),
                                 the_writes(make=somebody_has_been_in_there))
        )) \
        .then(
            the_same_error_reached_the_caller(changed_since)
        )


# ---- what it would have done ----


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "expected"), EVERY_INTENT)
def test_each_kind_says_what_it_would_have_done(
    kind: ActionKind[Any, Any], an_action: Callable[[], Action], expected: str
) -> None:
    # Separate from what a performed action says, and different in tense and in
    # what it may claim: this is quoted where nothing happened, and a sentence
    # saying something did would be a record of a change nobody made.
    Scenario() \
        .given(action := an_action()) \
        .when(lambda: kind.intent(action)) \
        .then(the_answer_was(expected))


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
def test_each_kind_of_action_waits_for_what_it_actually_changes() -> None:
    # Three of the seven actions have nothing to wait for: a flag is in force on
    # the next request because the shop reads it fresh every time, an autoscaler's
    # floor is a field on its own object rather than a state anything converges on,
    # and a discard is answered with how many entries went.
    #
    # The four that do wait on different counts - a rollback, a restart and a pin to
    # a card for every replica to be a new one, a scale-out for the replicas it asked
    # for existing. Asserted together because the claim is that they *differ*: one
    # check for all seven would either make three actions wait for a rollout that is
    # not happening, or let the four that matter be judged on minutes their change was
    # not in.
    #
    # The platform here reports a split fleet at the size it was told to be, which
    # is the one window that tells the counts apart - the pods are still being
    # replaced and the capacity is already there.
    a_split_fleet_at_full_size = _a_rollout_reporting(
        wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE, updated=HALF_THE_FLEET
    )
    every_kind: dict[str, tuple[ActionKind[Any, Any], Action]] = {
        "a rollback": (RollBackDeploymentKind(),
                       RollBackDeployment(service=SOME_OTHER_SERVICE)),
        "a scale-out": (ScaleOutKind(), ScaleOut(service=SOME_OTHER_SERVICE)),
        "a flag": (RevertFeatureFlagKind(), an_action_setting(SOME_FLAG, enabled=True)),
        "a restart": (RestartServiceKind(), an_action_restarting(SOME_SERVICE)),
        "an autoscaler pin": (PinAutoscalerKind(),
                              PinAutoscaler(service=SOME_OTHER_SERVICE)),
        "a pin to a card": (PinToAcceleratorKind(), a_pin_to(THE_CARD_IT_WAS_HELD_TO)),
        "a discard": (DiscardCacheEntriesKind(), a_discard_of(SOME_CACHE_KEY))
    }

    Scenario() \
        .given(a_split_fleet_at_full_size) \
        .when(lambda: {
            name: kind.arrival(action, None, a_split_fleet_at_full_size)()
            for name, (kind, action) in every_kind.items()
        }) \
        .then(_each_kind_waits_for({
            "a rollback": Arrival.STILL_ARRIVING,
            "a scale-out": Arrival.ARRIVED,
            "a flag": Arrival.ARRIVED,
            "a restart": Arrival.STILL_ARRIVING,
            "an autoscaler pin": Arrival.ARRIVED,
            "a pin to a card": Arrival.STILL_ARRIVING,
            # The keys are gone when the store says they are gone. Nothing
            # converges on their absence and nothing has to be waited for, which
            # is the same answer the flag gets and for the same reason: the
            # change is complete at the moment it is accepted.
            "a discard": Arrival.ARRIVED
        }))


@pytest.mark.unit
def test_an_action_arrives_as_its_own_kind_says() -> None:
    # What the walk binds once over its read tier, before it knows which
    # action it will take. One window that the two answers differ on, so an
    # arrival that asked the wrong kind - or one kind for both - cannot pass.
    a_split_fleet = _a_rollout_reporting(
        wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE, updated=HALF_THE_FLEET
    )

    Scenario() \
        .given(a_split_fleet) \
        .when(lambda: {
            "a rollback": arrival_of(
                RollBackDeployment(service=SOME_OTHER_SERVICE), None,
                rollouts=a_split_fleet
            )(),
            "a flag": arrival_of(
                an_action_setting(SOME_FLAG, enabled=True), None,
                rollouts=a_split_fleet
            )()
        }) \
        .then(_each_kind_waits_for({
            "a rollback": Arrival.STILL_ARRIVING,
            "a flag": Arrival.ARRIVED
        }))


@pytest.mark.unit
def test_a_flag_is_in_force_at_once_where_its_service_holds_none() -> None:
    # What a deployment that says nothing gets. The claim is that nothing is waited for
    # at all, and not that a wait of no time ends at once.
    no_time = timedelta(0)

    Scenario() \
        .given(
            a_flags_kind := RevertFeatureFlagKind(no_time)
        ) \
        .when(
            lambda: a_flags_kind.arrival(
                an_action_setting(SOME_FLAG, enabled=True), None, _a_rollout_nobody_reads()
            )
        ) \
        .then(
            the_answer_was(an_action_in_force_at_once)
        )


@pytest.mark.unit
def test_a_flag_its_service_holds_arrives_once_it_has_been_held_for_that_long() -> None:
    # Until then the service serves the value Argus replaced, and a verdict read off
    # those minutes puts a right revert back.
    as_long_as_it_is_held = timedelta(minutes=2)
    a_moment = timedelta(milliseconds=1)
    each_reading_of_the_clock = iter([
        ACTION_TIME,
        ACTION_TIME,
        ACTION_TIME + as_long_as_it_is_held - a_moment,
        ACTION_TIME + as_long_as_it_is_held
    ])

    Scenario() \
        .given(
            has_arrived := RevertFeatureFlagKind(
                as_long_as_it_is_held, lambda: next(each_reading_of_the_clock)
            ).arrival(an_action_setting(SOME_FLAG, enabled=True), None, _a_rollout_nobody_reads())
        ) \
        .when(
            lambda: [has_arrived(), has_arrived(), has_arrived()]
        ) \
        .then(
            the_answer_was([Arrival.STILL_ARRIVING, Arrival.STILL_ARRIVING, Arrival.ARRIVED])
        )


@pytest.mark.unit
def test_a_flag_and_no_other_kind_waits_as_long_as_the_deployment_says() -> None:
    # How long is said once, where the walk is put together, before it is known which
    # action it will take. A restart taken by the same walk waits for its pods alone.
    as_long_as_it_is_held = timedelta(minutes=2)
    each_action: dict[str, Action] = {
        "a flag": an_action_setting(SOME_FLAG, enabled=True),
        "a restart": an_action_restarting(SOME_SERVICE)
    }

    Scenario() \
        .given(
            kinds := kind_of_where_a_flag_takes(as_long_as_it_is_held, now=lambda: ACTION_TIME),
            a_finished_fleet := _a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE, updated=SOME_FLEET_SIZE
            )
        ) \
        .when(lambda: {
            name: arrival_of(action, None, rollouts=a_finished_fleet, kinds=kinds)()
            for name, action in each_action.items()
        }) \
        .then(_each_kind_waits_for({
            "a flag": Arrival.STILL_ARRIVING,
            "a restart": Arrival.ARRIVED
        }))


# Each change that leaves something behind, as its put-back is waited for.
A_FLAG_PUT_BACK = FlagUndo(flag=SOME_FLAG, was_enabled=True)
A_ROLLBACK_PUT_BACK = DeploymentRollbackUndo(
    service=SOME_OTHER_SERVICE, was_on=DeploymentRef(id="7", revision="b2"),
    rolled_back_to=DeploymentRef(id="6", revision="a1"), was_reconciling_itself=True,
    deployed_as=None
)
A_SCALE_OUT_PUT_BACK = ReplicaUndo(
    service=SOME_OTHER_SERVICE, was_replicas=THE_COUNT_IT_WAS_RUNNING,
    replicas_asked_for=2 * THE_COUNT_IT_WAS_RUNNING, was_reconciling_itself=True,
    deployed_as=None
)
AN_AUTOSCALER_PUT_BACK = AutoscalerUndo(
    service=SOME_OTHER_SERVICE, was_min_replicas=2, min_replicas_asked_for=8,
    was_reconciling_itself=True,
    deployed_as=None
)
A_CARD_LET_GO = AcceleratorPinUndo(
    service=SOME_OTHER_SERVICE, was_pinned_to=None, pinned_to="V100",
    was_reconciling_itself=True,
    deployed_as=None
)
# Before the last of the replicas a scale-out added has gone.
ONE_TOO_MANY = THE_COUNT_IT_WAS_RUNNING + 1


@pytest.mark.unit
@pytest.mark.parametrize(("put_back", "rollout", "arrival"), [
    pytest.param(A_ROLLBACK_PUT_BACK, {"updated": 1}, Arrival.STILL_ARRIVING,
                 id="a-rollback-half-way"),
    pytest.param(A_ROLLBACK_PUT_BACK, {"unavailable": 1}, Arrival.STILL_ARRIVING,
                 id="a-rollback-not-all-available"),
    pytest.param(A_ROLLBACK_PUT_BACK, {}, Arrival.ARRIVED, id="a-rollback-there"),
    pytest.param(A_ROLLBACK_PUT_BACK, {"unavailable": 1, "failed": True},
                 Arrival.WILL_NOT_ARRIVE, id="a-rollback-that-cannot-finish"),
    # Every replica is still converged on the revision the put-back is to leave.
    pytest.param(A_ROLLBACK_PUT_BACK, {"last_sync": PlatformSync.UNDER_WAY},
                 Arrival.STILL_ARRIVING, id="a-rollback-whose-sync-is-under-way"),
    pytest.param(A_ROLLBACK_PUT_BACK, {"last_sync": PlatformSync.NOT_APPLIED},
                 Arrival.WILL_NOT_ARRIVE, id="a-rollback-whose-sync-failed"),
    # Enough replicas already, which is all the scale-out itself waited for.
    pytest.param(A_SCALE_OUT_PUT_BACK, {"serving": ONE_TOO_MANY, "updated": ONE_TOO_MANY},
                 Arrival.STILL_ARRIVING, id="a-scale-out-with-one-too-many"),
    pytest.param(A_SCALE_OUT_PUT_BACK, {}, Arrival.ARRIVED, id="a-scale-out-gone"),
    # Asking for fewer creates no replica, so one unavailable is the incident's own.
    pytest.param(A_SCALE_OUT_PUT_BACK, {"unavailable": 1}, Arrival.ARRIVED,
                 id="a-scale-out-not-all-available"),
    pytest.param(A_SCALE_OUT_PUT_BACK, {"awaiting": True}, Arrival.STILL_ARRIVING,
                 id="a-scale-out-not-looked-at"),
    pytest.param(A_SCALE_OUT_PUT_BACK,
                 {"serving": ONE_TOO_MANY, "updated": ONE_TOO_MANY, "failed": True},
                 Arrival.STILL_ARRIVING, id="a-scale-out-one-too-many-that-failed"),
    pytest.param(A_SCALE_OUT_PUT_BACK, {"last_sync": PlatformSync.UNDER_WAY}, Arrival.ARRIVED,
                 id="a-scale-out-beside-a-sync-under-way"),
    pytest.param(A_CARD_LET_GO, {"updated": 1}, Arrival.STILL_ARRIVING, id="a-card-half-way"),
    pytest.param(A_CARD_LET_GO, {}, Arrival.ARRIVED, id="a-card-let-go"),
    pytest.param(A_CARD_LET_GO, {"unavailable": 1}, Arrival.STILL_ARRIVING,
                 id="a-card-not-all-available"),
    pytest.param(A_CARD_LET_GO, {"unavailable": 1, "failed": True}, Arrival.WILL_NOT_ARRIVE,
                 id="a-card-that-cannot-finish"),
    # No sync wrote the card, so somebody else's says nothing of it.
    pytest.param(A_CARD_LET_GO, {"last_sync": PlatformSync.NOT_APPLIED}, Arrival.ARRIVED,
                 id="a-card-after-a-failed-sync"),
    pytest.param(A_CARD_LET_GO, {"last_sync": PlatformSync.UNDER_WAY}, Arrival.ARRIVED,
                 id="a-card-beside-a-sync-under-way"),
    pytest.param(A_CARD_LET_GO, {"updated": 1, "last_sync": PlatformSync.UNDER_WAY},
                 Arrival.STILL_ARRIVING, id="a-card-half-way-beside-a-sync-under-way")
])
def test_a_put_back_a_deployment_carries_waits_for_its_own_count(
        put_back: UndoDescriptor, rollout: dict[str, Any], arrival: Arrival) -> None:
    Scenario() \
        .given(rollouts := _a_fleet_s_rollout(**rollout)) \
        .when(lambda: put_back_arrival_of(put_back, rollouts=rollouts)()) \
        .then(all_of(the_answer_was(arrival),
                     was_asked(rollouts, [call(SOME_OTHER_SERVICE)])))


@pytest.mark.unit
@pytest.mark.parametrize("put_back", [
    pytest.param(A_FLAG_PUT_BACK, id="flag"),
    pytest.param(AN_AUTOSCALER_PUT_BACK, id="autoscaler")
])
def test_a_put_back_nothing_converges_on_is_in_force_at_once(put_back: UndoDescriptor) -> None:
    Scenario() \
        .given(rollouts := _a_fleet_s_rollout(awaiting=True)) \
        .when(lambda: put_back_arrival_of(put_back, rollouts=rollouts)()) \
        .then(all_of(the_answer_was(Arrival.ARRIVED), was_asked(rollouts, [])))


@pytest.mark.unit
def test_a_flag_put_back_on_a_service_that_holds_its_flags_takes_as_long_as_one_written() -> None:
    clock = AClockSleptOn(ACTION_TIME)
    a_flag_takes = timedelta(seconds=10)

    def looked_at_before_and_after() -> list[Arrival]:
        in_force = put_back_arrival_of(
            A_FLAG_PUT_BACK, rollouts=_a_fleet_s_rollout(),
            undoing_kinds=undoing_kind_where_a_flag_takes(a_flag_takes, now=clock.now)
        )
        before = in_force()
        clock.sleep(a_flag_takes.total_seconds())

        return [before, in_force()]

    Scenario() \
        .when(looked_at_before_and_after) \
        .then(the_answer_was([Arrival.STILL_ARRIVING, Arrival.ARRIVED]))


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
            rollouts := _a_rollout_reporting(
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
    still_turning_over = _a_rollout_of(
        wanted=SOME_FLEET_SIZE, serving=HALF_THE_FLEET + 1, updated=HALF_THE_FLEET
    )
    turned_over = _a_rollout_of(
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
            every_replica_has_it := _a_rollout_reporting(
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
            _the_arrival_is(Arrival.ARRIVED)
        )


@pytest.mark.unit
def test_a_rollback_is_still_arriving_while_the_fleet_is_split() -> None:
    # The ordinary condition of every deployment for a minute or two, and not a
    # fault. Nothing is judged yet and nothing is given up on.
    Scenario() \
        .given(
            half_of_them_have_it := _a_rollout_reporting(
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
            _the_arrival_is(Arrival.STILL_ARRIVING)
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
            one_still_starting := _a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE, updated=SOME_FLEET_SIZE,
                unavailable=1, paused=paused, failed=failed
            )
        ) \
        .when(lambda: kind.arrival(an_action(), None, one_still_starting)()) \
        .then(_the_arrival_is(arrival))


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
            not_looked_at_yet := _a_rollout_reporting(
                wanted=SOME_FLEET_SIZE, serving=SOME_FLEET_SIZE, updated=updated,
                paused=paused, failed=failed, awaiting_the_platform=True
            )
        ) \
        .when(lambda: kind.arrival(an_action(), None, not_looked_at_yet)()) \
        .then(_the_arrival_is(Arrival.STILL_ARRIVING))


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
            the_platform_has_stopped := _a_rollout_reporting(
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
            _the_arrival_is(Arrival.WILL_NOT_ARRIVE)
        )


@pytest.mark.unit
def test_a_rolling_update_the_platform_reports_failed_will_not_arrive() -> None:
    # The other way a rollback is held, and one a pause does not cover: a
    # Deployment past the deadline it declares, or one whose pods cannot be
    # created, is not converging either - and Kubernetes does not measure the
    # deadline while paused, so a failed rollout is never also a paused one.
    Scenario() \
        .given(
            the_platform_has_given_up := _a_rollout_reporting(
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
            _the_arrival_is(Arrival.WILL_NOT_ARRIVE)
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
            the_whole_fleet_updated_then_held := _a_rollout_reporting(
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
            _the_arrival_is(Arrival.ARRIVED)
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
            half_the_capacity_asked_for := _a_rollout_reporting(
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
            _the_arrival_is(Arrival.STILL_ARRIVING)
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
            short_of_what_it_asked_for_and_paused := _a_rollout_reporting(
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
            _the_arrival_is(Arrival.STILL_ARRIVING)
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
            the_platform_cannot_create_them := _a_rollout_reporting(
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
            _the_arrival_is(Arrival.WILL_NOT_ARRIVE)
        )


@pytest.mark.unit
def test_added_capacity_has_arrived_once_the_replicas_are_up() -> None:
    # And the same window a rollback would call unfinished: the fleet is at the
    # size it was told to be, and the replicas are not all on the newest revision.
    # One answer for both actions would be wrong for one of them.
    Scenario() \
        .given(
            the_capacity_is_there := _a_rollout_reporting(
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
            _the_arrival_is(Arrival.ARRIVED)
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
            fewer_than_were_asked_for := _a_rollout_reporting(
                wanted=HALF_THE_FLEET, serving=serving, updated=serving
            )
        ) \
        .when(
            lambda: ScaleOutKind().arrival(
                ScaleOut(service=SOME_OTHER_SERVICE),
                _a_scale_out_left_behind(asked_for=SOME_FLEET_SIZE),
                fewer_than_were_asked_for
            )()
        ) \
        .then(_the_arrival_is(Arrival.TAKEN_BACK))


@pytest.mark.unit
@pytest.mark.parametrize(("serving", "arrival"), [
    pytest.param(SOME_FLEET_SIZE, Arrival.STILL_ARRIVING, id="the ones added since to come"),
    pytest.param(SOME_FLEET_SIZE + 1, Arrival.ARRIVED, id="every one of them there")
])
def test_capacity_somebody_added_to_is_waited_for(serving: int, arrival: Arrival) -> None:
    # What was asked for is still asked for, and more: nothing was taken back.
    Scenario() \
        .given(
            more_than_were_asked_for := _a_rollout_reporting(
                wanted=SOME_FLEET_SIZE + 1, serving=serving, updated=serving
            )
        ) \
        .when(
            lambda: ScaleOutKind().arrival(
                ScaleOut(service=SOME_OTHER_SERVICE),
                _a_scale_out_left_behind(asked_for=SOME_FLEET_SIZE),
                more_than_were_asked_for
            )()
        ) \
        .then(_the_arrival_is(arrival))


@pytest.mark.unit
def test_a_scale_out_recorded_without_its_count_arrives_by_what_is_asked_for_now() -> None:
    # A record of before the count was kept says nothing to compare with.
    Scenario() \
        .given(
            every_replica_is_there := _a_rollout_reporting(
                wanted=HALF_THE_FLEET, serving=HALF_THE_FLEET, updated=HALF_THE_FLEET
            )
        ) \
        .when(
            lambda: ScaleOutKind().arrival(
                ScaleOut(service=SOME_OTHER_SERVICE),
                _a_scale_out_left_behind(asked_for=NOT_RECORDED), every_replica_is_there
            )()
        ) \
        .then(_the_arrival_is(Arrival.ARRIVED))


@pytest.mark.unit
def test_a_count_the_platform_has_yet_to_look_at_is_not_taken_back_yet() -> None:
    # Whether the platform has looked is asked first, here as for every kind.
    Scenario() \
        .given(
            not_looked_at_yet := _a_rollout_reporting(
                wanted=HALF_THE_FLEET, serving=HALF_THE_FLEET, updated=HALF_THE_FLEET,
                awaiting_the_platform=True
            )
        ) \
        .when(
            lambda: ScaleOutKind().arrival(
                ScaleOut(service=SOME_OTHER_SERVICE),
                _a_scale_out_left_behind(asked_for=SOME_FLEET_SIZE), not_looked_at_yet
            )()
        ) \
        .then(_the_arrival_is(Arrival.STILL_ARRIVING))


@pytest.mark.unit
def test_an_arrival_is_told_what_the_write_left_behind() -> None:
    # Only the record of the write holds the count that was asked for.
    Scenario() \
        .given(
            fewer_than_were_asked_for := _a_rollout_reporting(
                wanted=HALF_THE_FLEET, serving=HALF_THE_FLEET, updated=HALF_THE_FLEET
            )
        ) \
        .when(
            lambda: arrival_of(
                ScaleOut(service=SOME_OTHER_SERVICE),
                _a_scale_out_left_behind(asked_for=SOME_FLEET_SIZE),
                rollouts=fewer_than_were_asked_for
            )()
        ) \
        .then(_the_arrival_is(Arrival.TAKEN_BACK))


# ---- putting a change back ----


@pytest.mark.unit
@pytest.mark.parametrize(("dont_care_kind", "a_descriptor", "write", "a_whole_restore"),
                         EVERY_WHOLE_RESTORE)
def test_a_change_is_put_back_by_the_kind_that_made_it(
    dont_care_kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor], write: str,
    a_whole_restore: Callable[[], MagicMock]
) -> None:
    # `undo_change` is what both callers hold - a refuted action and a withdrawn
    # incident - and all it adds to the kinds below is which of them it asks. A
    # change sent to another kind's undo would reach a write that has nothing to
    # do with it, and every other part of the way back here is a spy nobody calls.
    restore = a_whole_restore()

    Scenario() \
        .given(descriptor := a_descriptor()) \
        .when(
            lambda: undo_change(descriptor,
                                the_way_back(**{write: restore}))
        ) \
        .then(all_of(
            _it_reports(Undone.RESTORED),
            _the_restore_was_used(restore, descriptor)
        ))


@pytest.mark.unit
def test_a_flag_nobody_touched_is_put_back() -> None:
    set_state = _a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(make=set_state))
        ) \
        .then(all_of(
            _it_reports(Undone.RESTORED),
            _the_flag_was_set_to(set_state, SOME_FLAG, enabled=True)
        ))


@pytest.mark.unit
def test_a_flag_somebody_changed_is_left_as_found() -> None:
    # The case a value comparison gets wrong. The flag may well still read as
    # what Argus wrote - the provider's evaluation is a cache, and a change made
    # a moment ago has not reached it - but the record says somebody has been in
    # there, and their change is not Argus's to overwrite.
    set_state = _a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(
                descriptor,
                the_way_back(make=set_state,
                             was_flag_changed_by_others_since=somebody_changed_it())
            )
        ) \
        .then(all_of(
            _it_reports(Undone.LEFT_AS_FOUND),
            _nothing_was_written(set_state),
            _it_says_exactly("was left as found: it has been changed from outside since "
                             "Argus set it")
        ))


@pytest.mark.unit
def test_a_descriptor_that_does_not_say_when_argus_wrote_is_not_acted_on() -> None:
    # Rows written before the descriptor carried the moment. Guessing from the
    # current value is the failure this whole check exists to remove, so an
    # answer nobody can date is one of the three answers rather than a restore.
    set_state = _a_flag_setter()

    Scenario() \
        .given(
            a_descriptor_from_before := an_undated_flag_change_for(SOME_FLAG)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(
                a_descriptor_from_before, the_way_back(make=set_state)
            )
        ) \
        .then(all_of(
            _it_reports(Undone.NOT_ESTABLISHED),
            _nothing_was_written(set_state)
        ))


@pytest.mark.unit
def test_a_record_that_cannot_be_read_is_not_written_over() -> None:
    # "Nobody can say" and "nobody changed it" are opposite facts, and the whole
    # value of this check is the difference between them.
    set_state = _a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(
                descriptor,
                the_way_back(make=set_state,
                             was_flag_changed_by_others_since=nobody_can_say())
            )
        ) \
        .then(all_of(
            _it_reports(Undone.NOT_ESTABLISHED),
            _nothing_was_written(set_state)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("whose", [
    pytest.param(SOME_SERVICE, id="its-service-recorded"),
    # A row stored before a flag's change said whose the flag is.
    pytest.param(None, id="from-before-it-was")
])
def test_the_record_is_asked_about_the_service_s_flag_from_the_moment_argus_wrote(
    whose: str | None
) -> None:
    # Not from the moment of the undo, and not from a lookback window: a change
    # made before Argus wrote is not somebody overriding Argus, and asking from
    # anywhere but the write would count it as one. And of the service the row says,
    # which is where the provider finds the flag.
    the_moment_argus_wrote = ACTION_TIME
    asked = _a_record_asked_about(answering=False)

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(
                SOME_FLAG, was_enabled=True, written_at=the_moment_argus_wrote, service=whose)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(
                descriptor, the_way_back(was_flag_changed_by_others_since=asked.record)
            )
        ) \
        .then(
            _it_was_asked_from(asked, the_moment_argus_wrote, service=whose)
        )


@pytest.mark.unit
@pytest.mark.parametrize("whose", [
    pytest.param(SOME_SERVICE, id="its-service-recorded"),
    pytest.param(None, id="from-before-it-was")
])
def test_a_flag_is_put_back_for_the_service_the_record_says(whose: str | None) -> None:
    # The record is all a put-back has: planned for any other, the flag is one that is
    # not there, and what Argus changed is left changed.
    planner = a_flag_planner()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True, service=whose)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(plan=planner))
        ) \
        .then(all_of(
            _it_reports(Undone.RESTORED),
            _the_plan_was_asked_for(planner, OnAFlag(flag=SOME_FLAG, service=whose, enabled=True))
        ))


@pytest.mark.unit
def test_a_flag_put_back_says_what_became_of_it_and_nothing_else() -> None:
    # What the line says after the flag's name. The name is the subject the
    # narration already leads with, and the state is the one fact left to say.
    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back())
        ) \
        .then(
            _it_says_exactly("was put back ON")
        )


@pytest.mark.unit
def test_a_rollback_is_put_back_by_the_restorer_rather_than_the_flag_setter() -> None:
    # Several kinds of change share the way back, and the one that is not a flag
    # must not reach the part that writes flags - which, before the descriptor
    # was a union, is exactly what would have happened.
    set_state = _a_flag_setter()
    put_back = _a_restorer_that_puts_back()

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
            _it_reports(Undone.RESTORED),
            _nothing_was_written(set_state),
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
                descriptor, the_way_back(put_back=_a_restorer_that_puts_back())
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
                the_way_back(put_back=_a_restorer_that_puts_back(
                    revision=True, automated_sync=False
                ))
            )
        ) \
        .then(all_of(
            _it_reports(Undone.NOT_ESTABLISHED),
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
            _it_reports(Undone.NOT_ESTABLISHED),
            _it_says_exactly(f"could not be put back on revision "
                             f"[{descriptor.was_on.revision}], and its automated sync may "
                             f"still be suspended: {some_failure}")
        ))


@pytest.mark.unit
def test_a_scale_out_is_put_back_by_the_capacity_restorer_and_nothing_else() -> None:
    # A resize sent to something that writes flags would be an undo writing to
    # the wrong system, and one sent through a rollback's row would put a
    # *revision* back on a deployment whose revision nobody touched.
    set_state = _a_flag_setter()
    put_back = _a_capacity_restorer_that_puts_back()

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
            _it_reports(Undone.RESTORED),
            _nothing_was_written(set_state),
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
                descriptor, the_way_back(put_back=_a_capacity_restorer_that_puts_back())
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
                descriptor, the_way_back(put_back=_a_capacity_restorer_that_puts_back())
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
                the_way_back(put_back=_a_capacity_restorer_that_puts_back(
                    count=True, automated_sync=False
                ))
            )
        ) \
        .then(all_of(
            _it_reports(Undone.NOT_ESTABLISHED),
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
            _it_reports(Undone.NOT_ESTABLISHED),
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
                descriptor, the_way_back(put_back=_a_capacity_restorer_that_puts_back())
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
                the_way_back(put_back=_a_call_not_answered(SCALE_OUTS))
            )
        ) \
        .then(_it_says_what_is_still_changed(f"put back to [{ONE_REPLICA}] replica,"))


@pytest.mark.unit
def test_a_pin_is_put_back_by_the_autoscaling_restorer_and_nothing_else() -> None:
    # A pin sent through a scale-out's row would put a replica *count* back on a
    # deployment whose count Argus never set: the two act on the same number,
    # and only one of them wrote it.
    set_state = _a_flag_setter()
    put_back = _an_autoscaling_restorer_that_puts_back()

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
            _it_reports(Undone.RESTORED),
            _nothing_was_written(set_state),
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
                the_way_back(put_back=_an_autoscaling_restorer_that_puts_back())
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
                the_way_back(put_back=_an_autoscaling_restorer_that_puts_back(
                    floor=True, automated_sync=False
                ))
            )
        ) \
        .then(all_of(
            _it_reports(Undone.NOT_ESTABLISHED),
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
            _it_reports(Undone.NOT_ESTABLISHED),
            _it_says_what_is_still_changed(some_failure)
        ))


@pytest.mark.unit
def test_a_pin_to_a_card_is_put_back_by_its_own_restorer_and_nothing_else() -> None:
    # A pin to a card sent through the autoscaler pin's row would write a floor
    # onto a deployment whose floor Argus never set: both are pins, and only one of
    # them wrote that field.
    put_back = _an_accelerator_pin_restorer_that_puts_back()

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
            _it_reports(Undone.RESTORED),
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
                    put_back=_an_accelerator_pin_restorer_that_puts_back(
                        pin=True, automated_sync=False
                    )
                )
            )
        ) \
        .then(all_of(
            _it_reports(Undone.NOT_ESTABLISHED),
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
            _it_reports(Undone.NOT_ESTABLISHED),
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
            the_restore_raises := _a_call_not_answered(its)
        ) \
        .when(
            lambda: kind.undo(a_descriptor(syncing=was_reconciling_itself),
                              the_way_back(put_back=the_restore_raises))
        ) \
        .then(all_of(
            _it_reports(Undone.NOT_ESTABLISHED),
            _it_speaks_of_the_sync(expected=was_reconciling_itself),
            _its_reconciliation_was_put_back(expected=None)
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
            _it_reports(Undone.LEFT_STANDING),
            _it_says_exactly(_left_standing_on(SOME_FINDING)),
            _its_reconciliation_was_put_back(expected=False)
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
                    ROLLBACKS, _a_deployment_left(the_sync_was_stopped, still_suspended=True))
            )
        ) \
        .when(
            lambda: RollBackDeploymentKind().undo(
                a_rollback_descriptor_for(SOME_OTHER_SERVICE), putting_back)
        ) \
        .then(all_of(
            _it_reports(Undone.LEFT_STANDING),
            _it_says_exactly(_left_standing_on(the_sync_was_stopped))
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
            _it_reports(Undone.LEFT_AS_FOUND),
            _it_says_exactly(f"was left as found: {SOME_FINDING}"),
            _its_reconciliation_was_put_back(expected=True)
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
            _it_reports(Undone.NOT_ESTABLISHED)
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
            _it_reports(Undone.NOT_ESTABLISHED),
            _its_reconciliation_was_put_back(expected=reconciliation_put_back)
        ))


@pytest.mark.unit
def test_a_sync_left_off_is_said_by_the_platform_s_name_where_that_is_another() -> None:
    # Whoever turns it back on looks for it on the platform, which has nothing under
    # the service's own name.
    Scenario() \
        .given(
            a_change := _called_something_else(a_resize_descriptor_for(SOME_OTHER_SERVICE)),
            putting_back := the_way_back(put_back=_a_capacity_restorer_that_puts_back(
                count=True, automated_sync=False
            ))
        ) \
        .when(
            lambda: ScaleOutKind().undo(a_change, putting_back)
        ) \
        .then(
            _it_says_exactly(f"was only partly put back - automated sync (of "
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
            _it_says_exactly(f"was left as it was found ({SOME_FINDING}) - and the reconciliation "
                             f"Argus suspended (of [{THE_PLATFORM_S_NAME_FOR_IT}], as the platform "
                             f"calls it) still stands, because resuming it would overwrite what "
                             f"was found")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "write", "a_whole_restore"),
                         [case for case in EVERY_WHOLE_RESTORE if case.id != "flag"])
def test_a_change_put_back_whole_keeps_that_its_reconciliation_came_back(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor], write: str,
    a_whole_restore: Callable[[], MagicMock]
) -> None:
    Scenario() \
        .given(
            putting_back := the_way_back(**{write: a_whole_restore()})
        ) \
        .when(
            lambda: kind.undo(a_descriptor(), putting_back)
        ) \
        .then(all_of(
            _it_reports(Undone.RESTORED),
            _its_reconciliation_was_put_back(expected=True)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "write", "its", "dont_care_subject"),
                         EVERY_KIND_OF_RESTORE)
def test_a_restore_that_raised_says_nothing_of_whether_its_reconciliation_came_back(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor], write: str,
    its: ChangeKind[Any, Any],
    dont_care_subject: str
) -> None:
    # Nobody answered, so nobody can say: neither that the sync came back nor
    # that it did not - a flag's change has none either way.
    Scenario() \
        .given(
            the_restore_raises := _a_call_not_answered(its)
        ) \
        .when(
            lambda: kind.undo(a_descriptor(), the_way_back(**{write: the_restore_raises}))
        ) \
        .then(all_of(
            _it_reports(Undone.NOT_ESTABLISHED),
            _its_reconciliation_was_put_back(expected=None)
        ))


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
            _it_reports(Undone.RESTORED),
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
            _it_reports(Undone.RESTORED),
            _it_says_what_is_still_changed("left to its autoscaler"),
            # And the account of the refutation says the same, rather than the
            # kind's usual ending, which names a count nobody wrote back.
            _it_is_said_as("left to its autoscaler"),
            # Both speak of the sync only where Argus had stopped it.
            _it_speaks_of_the_sync(expected=was_reconciling_itself),
            _its_own_ending_speaks_of_the_sync(expected=was_reconciling_itself)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "write", "a_whole_restore"),
                         EVERY_WHOLE_RESTORE)
def test_a_change_put_back_does_not_name_its_subject_again(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor], write: str,
    a_whole_restore: Callable[[], MagicMock]
) -> None:
    # The narration leads with the subject and follows it with this, so a
    # detail that named it again said it twice on one line.
    Scenario() \
        .given(
            putting_back := the_way_back(**{write: a_whole_restore()})
        ) \
        .when(
            lambda: kind.undo(a_descriptor(), putting_back)
        ) \
        .then(all_of(
            _it_reports(Undone.RESTORED),
            _it_does_not_name_its_subject()
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "the_way_back_handed"),
                         EVERY_ANSWER_BUT_A_RESTORE)
def test_a_change_not_put_back_does_not_name_its_subject_again(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor],
    the_way_back_handed: Callable[[], PuttingBack]
) -> None:
    # Said as a restore is: the narration leads with the subject and follows it
    # with this, verb and all - a write that failed could not be put back, one
    # half done was only partly put back - so a detail naming the subject again
    # said it twice on one line.
    Scenario() \
        .given(
            handed := the_way_back_handed()
        ) \
        .when(
            lambda: kind.undo(a_descriptor(), handed)
        ) \
        .then(
            _it_does_not_name_its_subject()
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "write", "its", "subject"),
                         EVERY_KIND_OF_RESTORE)
def test_a_restore_that_raised_is_logged_as_a_warning(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor], write: str,
    its: ChangeKind[Any, Any],
    subject: str, caplog: pytest.LogCaptureFixture
) -> None:
    # The answer says not established and whoever asked escalates on it, and
    # neither of those carries the traceback - the one thing that says why.
    Scenario() \
        .given(
            the_restore_raises := _a_call_not_answered(its)
        ) \
        .when(
            lambda: kind.undo(a_descriptor(), the_way_back(**{write: the_restore_raises}))
        ) \
        .then(
            one_record_was_logged(caplog, THE_KINDS, logging.WARNING, "restore failed",
                                  values={"subject": subject}, failure=RuntimeError)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "write", "its", "dont_care_subject"),
                         EVERY_KIND_OF_RESTORE)
def test_a_restore_refused_because_the_run_was_lost_is_raised_rather_than_answered(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor], write: str,
    its: ChangeKind[Any, Any],
    dont_care_subject: str
) -> None:
    # Not established would have whoever asked escalate an incident another
    # claim is walking - and a change put back from here would be put back
    # under the walk that holds it now.
    dont_care_why = "a newer claim holds this run"

    Scenario() \
        .given(
            the_run_was_lost := a_call_raising(its, RunLost(dont_care_why))
        ) \
        .when(attempting(
            lambda: kind.undo(a_descriptor(), the_way_back(**{write: the_run_was_lost})),
            even=RunLost
        )) \
        .then(
            an_error_was_raised(RunLost)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_descriptor", "write", "its", "dont_care_subject"),
                         EVERY_KIND_OF_RESTORE)
def test_a_restore_that_finds_the_write_server_away_is_left_to_a_later_try(
    kind: UndoableKind[Any], a_descriptor: Callable[[], UndoDescriptor], write: str,
    its: ChangeKind[Any, Any],
    dont_care_subject: str
) -> None:
    # Argus's own server, some seconds away for a new version of it. Answered as not
    # established, the run would be settled and the change left in production for good.
    Scenario() \
        .given(
            the_server_is_away := a_call_raising(its, WriteTierUnreachable("no session"))
        ) \
        .when(attempting(
            lambda: kind.undo(a_descriptor(), the_way_back(**{write: the_server_is_away}))
        )) \
        .then(
            an_error_was_raised(WriteTierUnreachable)
        )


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
            one_record_was_logged(caplog, THE_KINDS, logging.WARNING,
                                  "change only partly put back",
                                  values={"subject": SOME_OTHER_SERVICE,
                                          "still_changed": "automated sync"})
        )


@pytest.mark.unit
def test_a_flag_change_that_does_not_say_when_argus_wrote_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            a_descriptor_from_before := an_undated_flag_change_for(SOME_FLAG)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(a_descriptor_from_before, the_way_back())
        ) \
        .then(
            one_record_was_logged(caplog, THE_KINDS, logging.WARNING,
                                  "flag change carries no write time",
                                  values={"subject": SOME_FLAG})
        )


@pytest.mark.unit
def test_a_record_that_cannot_be_read_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            putting_back := the_way_back(was_flag_changed_by_others_since=nobody_can_say())
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(
                an_undo_descriptor_for(SOME_FLAG, was_enabled=True), putting_back
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_KINDS, logging.WARNING,
                                  "outside change could not be established",
                                  values={"subject": SOME_FLAG})
        )


@pytest.mark.unit
def test_a_flag_left_as_found_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # Nothing was written, so the write server says nothing - and a flag Argus
    # changed and then deliberately left is the one thing a person should know
    # before they go looking for it.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            putting_back := the_way_back(
                was_flag_changed_by_others_since=somebody_changed_it()
            )
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(
                an_undo_descriptor_for(SOME_FLAG, was_enabled=True), putting_back
            )
        ) \
        .then(
            one_record_was_logged(caplog, THE_KINDS, logging.INFO, "flag left as found",
                                  values={"subject": SOME_FLAG})
        )


class _ARecordAskedAbout:
    """The question the undo asked, kept so a test can assert on it."""

    def __init__(self, *, answering: bool) -> None:
        self.asked_about: tuple[str | None, str, datetime] | None = None
        self._answer = answering

    def record(self, service: str | None, flag: str, since: datetime) -> bool | None:
        self.asked_about = (service, flag, since)

        return self._answer


def a_pin_to(card: str) -> PinToAccelerator:
    return PinToAccelerator(service=SOME_OTHER_SERVICE, accelerator=card)


def a_discard_of(*keys: str) -> DiscardCacheEntries:
    return DiscardCacheEntries(service=SOME_OTHER_SERVICE, keys=keys)


def an_undated_flag_change_for(flag: str) -> FlagUndo:
    """A flag change recorded before the descriptor carried the moment Argus
    wrote it - which `an_undo_descriptor_for` cannot build, since it always
    dates one."""
    return FlagUndo(flag=flag, was_enabled=True, environment="production")


def a_planned_flag_change_for(flag: str, *, was_enabled: bool) -> FlagUndo:
    """A flag change as a plan holds it: the state found, and no moment of a
    write - nothing has been written yet - and no environment, which only the
    provider's answer to a write names."""
    return FlagUndo(flag=flag, was_enabled=was_enabled)


def _as_written(planned: FlagUndo) -> FlagUndo:
    """What the flag's write answers with: the change it was handed, dated by
    the moment it landed. The flag's alone - a deployment's write answers with
    the plan as it was handed over, undated."""
    return planned.model_copy(update={"written_at": THE_WRITE_LANDED_AT})


def a_rollback_descriptor_for(service: str,
                              *, was_reconciling_itself: bool = True) -> DeploymentRollbackUndo:
    return DeploymentRollbackUndo(
        service=service,
        was_on=DeploymentRef(id="2", revision=THE_REVISION_IT_WAS_ON),
        rolled_back_to=DeploymentRef(id="1", revision=THE_REVISION_IT_ROLLED_BACK_TO),
        was_reconciling_itself=was_reconciling_itself,
        deployed_as=None
    )


def a_resize_descriptor_for(service: str,
                            *, was_reconciling_itself: bool = True,
                            was_replicas: int = THE_COUNT_IT_WAS_RUNNING) -> ReplicaUndo:
    return ReplicaUndo(
        service=service,
        was_replicas=was_replicas,
        replicas_asked_for=was_replicas * 2,
        was_reconciling_itself=was_reconciling_itself,
        deployed_as=None
    )


def a_pin_descriptor_for(service: str,
                         *, was_reconciling_itself: bool = True,
                         was_min_replicas: int = THE_FLOOR_IT_WAS_HOLDING) -> AutoscalerUndo:
    return AutoscalerUndo(
        service=service,
        was_min_replicas=was_min_replicas,
        min_replicas_asked_for=THE_CEILING_IT_WAS_HELD_AT,
        was_reconciling_itself=was_reconciling_itself,
        deployed_as=None
    )


def a_card_pin_descriptor_for(service: str,
                              was_pinned_to: str | None = None,
                              *, was_reconciling_itself: bool = True) -> AcceleratorPinUndo:
    return AcceleratorPinUndo(
        service=service,
        was_pinned_to=was_pinned_to,
        pinned_to=THE_CARD_IT_WAS_HELD_TO,
        was_reconciling_itself=was_reconciling_itself,
        deployed_as=None
    )


def _called_something_else(change: ReplicaUndo) -> ReplicaUndo:
    """`change`, to a service the platform has under `THE_PLATFORM_S_NAME_FOR_IT`."""
    return change.model_copy(update={"deployed_as": THE_PLATFORM_S_NAME_FOR_IT})


def _left_standing_on(found: str) -> str:
    """How a change left standing is said, the tier having `found` that."""
    return (f"was left as it was found ({found}) - and the reconciliation Argus suspended still "
            f"stands, because resuming it would overwrite what was found")


def _a_deployment_left(found: str, *, still_suspended: bool) -> DeploymentRestored:
    """A rollback the write tier left as somebody set it: nothing written."""
    return DeploymentRestored(revision_put_back=False, reconciliation_put_back=False,
                              left_because=found, reconciliation_still_suspended=still_suspended)


def _a_capacity_left(found: str, *, still_suspended: bool) -> CapacityRestored:
    """A scale-out the write tier left as somebody set it: nothing written."""
    return CapacityRestored(count_put_back=False, reconciliation_put_back=False,
                            left_because=found, reconciliation_still_suspended=still_suspended)


def _an_autoscaling_left(found: str, *, still_suspended: bool) -> AutoscalingRestored:
    """An autoscaler pin the write tier left as somebody set it: nothing written."""
    return AutoscalingRestored(floor_put_back=False, reconciliation_put_back=False,
                               left_because=found, reconciliation_still_suspended=still_suspended)


def _an_accelerator_pin_left(found: str, *, still_suspended: bool) -> AcceleratorPinRestored:
    """A pin to a card the write tier left as somebody set it: nothing written."""
    return AcceleratorPinRestored(pin_put_back=False, reconciliation_put_back=False,
                                  left_because=found,
                                  reconciliation_still_suspended=still_suspended)


def _a_flag_setter() -> MagicMock:
    """The flag's write, answering as the real one does - with the descriptor that
    would put the change back."""
    return a_call_answering(FLAG_CHANGES, an_undo_descriptor_for(SOME_FLAG))


def _a_call_not_answered(its: ChangeKind[Any, Any]) -> MagicMock:
    """The tier asked through `its`, with a platform behind it that would not
    answer."""
    return a_call_raising(its, RuntimeError("the platform would not answer"))


def _a_check_answering(found: ChangeFound) -> MagicMock:
    """The write tier's read of whether a change is still as Argus left it,
    answering `found` however it is asked - a flag's is asked with a plan and a
    change and every other kind's with a row and a change, and which it was is the
    case's to assert."""
    check: MagicMock = create_autospec(PerformingWrites, instance=True).still_argus_s
    check.return_value = found

    return check


def _a_write_refusing(write: str, refused: ChangeRefused) -> MagicMock:
    """The write of a kind that has no row, refusing as the tier's client raises
    a refusal."""
    refusing: MagicMock = getattr(create_autospec(PerformingWrites, instance=True), write)
    refusing.side_effect = refused

    return refusing


def _a_restarter_bringing_up(service: str) -> MagicMock:
    """Answers as the real restarter does - with the process that came up. The
    start time is arbitrary: what makes a restart checkable is that it moved."""
    dont_care_start_time = 1_756_000_600.0
    restart: MagicMock = create_autospec(PerformingWrites, instance=True).restart_service
    restart.return_value = RestartedService(
        service=service, process_start_time_seconds=dont_care_start_time
    )

    return restart


def _a_record_asked_about(*, answering: bool) -> _ARecordAskedAbout:
    return _ARecordAskedAbout(answering=answering)


def _it_is_a(expected: type) -> Assertion[object]:
    def assertion(kind: object) -> bool:
        if not isinstance(kind, expected):
            raise AssertionError(
                f"Expected a [{expected.__name__}], got [{type(kind).__name__}]."
            )

        return True

    return assertion


def _the_write_was_asked(write: MagicMock, *expected: object) -> Assertion[Performed]:
    """Asked once, for exactly this: the kind's row and the plan, for a write
    made through one."""
    def assertion(dont_care_performed: Performed) -> bool:
        if write.call_args_list != [call(*expected)]:
            raise AssertionError(
                f"Expected the write to be asked once for {call(*expected)}, got "
                f"{write.call_args_list}."
            )

        return True

    return assertion


def _the_planner_was_asked(planner: MagicMock, *expected: object) -> Assertion[Planned[Any]]:
    """Asked once, for exactly this: the kind's row, and what its plan is asked for
    with."""
    def assertion(dont_care_plan: Planned[Any]) -> bool:
        if planner.call_args_list != [call(*expected)]:
            raise AssertionError(
                f"Expected the plan to be asked for once as {call(*expected)}, got "
                f"{planner.call_args_list}."
            )

        return True

    return assertion


def _it_is_the_plan(expected: Planned[Any]) -> Assertion[Planned[Any]]:
    def assertion(planned: Planned[Any]) -> bool:
        if planned != expected:
            raise AssertionError(f"Expected the plan [{expected}], got [{planned}].")

        return True

    return assertion


def _nothing_was_written_through(writes: PerformingWrites) -> Assertion[object]:
    """None of the tier's writes asked - every one a spy, so a plan, or a question
    whether a change is still Argus's, that wrote anything at all, of any kind, is
    caught here."""
    def assertion(dont_care_answer: object) -> bool:
        every_write: dict[str, object] = {
            "make": writes.make,
            "restart_service": writes.restart_service,
            "discard_cache_entries": writes.discard_cache_entries
        }
        written = {
            name: cast(MagicMock, write).call_args_list
            for name, write in every_write.items()
            if cast(MagicMock, write).called
        }

        if written:
            raise AssertionError(f"Expected a plan to write nothing, and it wrote {written}")

        return True

    return assertion


def _it_says(mentioned: str) -> Assertion[Performed]:
    def assertion(performed: Performed) -> bool:
        if mentioned not in performed.said:
            raise AssertionError(
                f"Expected what was done to mention [{mentioned}], got [{performed.said}]."
            )

        return True

    return assertion


def _it_does_not_say(forbidden: str) -> Assertion[Performed]:
    def assertion(performed: Performed) -> bool:
        if forbidden in performed.said:
            raise AssertionError(
                f"Expected what was done not to mention [{forbidden}], got "
                f"[{performed.said}]."
            )

        return True

    return assertion


def _it_leaves(expected: UndoDescriptor | None) -> Assertion[Performed]:
    def assertion(performed: Performed) -> bool:
        if performed.undo_descriptor != expected:
            raise AssertionError(
                f"Expected the way back [{expected}], got [{performed.undo_descriptor}]."
            )

        return True

    return assertion


def _it_reports(expected: Undone) -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if attempt.outcome is not expected:
            raise AssertionError(
                f"Expected the undo to report [{expected}], got "
                f"[{attempt.outcome}]: {attempt.detail}."
            )

        return True

    return assertion


def _its_reconciliation_was_put_back(*, expected: bool | None) -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if attempt.reconciliation_put_back is not expected:
            raise AssertionError(
                f"Expected the undo to say whether its sync was put back as [{expected}], "
                f"got [{attempt.reconciliation_put_back}]: {attempt.detail}."
            )

        return True

    return assertion


def _the_flag_was_set_to(set_state: MagicMock,
                         flag: str,
                         *, enabled: bool) -> Assertion[UndoAttempt]:
    """Written once, through a flag's row, from a plan of `flag` to `enabled`."""
    def assertion(_attempt: UndoAttempt) -> bool:
        written = [(asked.args[0], FLAG_CHANGES.to_make(asked.args[1])["enabled"],
                    asked.args[1].descriptor.flag)
                   for asked in set_state.call_args_list]

        if written != [(FLAG_CHANGES, enabled, flag)]:
            raise AssertionError(
                f"Expected flag [{flag}] written once to [{enabled}], got "
                f"{set_state.call_args_list}."
            )

        return True

    return assertion


def _nothing_was_written(set_state: MagicMock) -> Assertion[UndoAttempt]:
    def assertion(_attempt: UndoAttempt) -> bool:
        if set_state.called:
            raise AssertionError(
                f"Expected nothing to be written, and the flag was set: "
                f"{set_state.call_args}."
            )

        return True

    return assertion


def _the_restore_was_used(restore: MagicMock,
                          descriptor: UndoDescriptor) -> Assertion[UndoAttempt]:
    """The put-back written, once, of this very change: handed whole, or for a
    flag planned from it."""
    def assertion(_attempt: UndoAttempt) -> bool:
        of_what = [asked.args[1] for asked in restore.call_args_list]
        subjects = [handed.descriptor.flag if isinstance(handed, Planned) else handed
                    for handed in of_what]
        expected = descriptor.flag if isinstance(descriptor, FlagUndo) else descriptor

        if subjects != [expected]:
            raise AssertionError(
                f"Expected [{expected}] put back once, through its own kind's row, got "
                f"{restore.call_args_list}."
            )

        return True

    return assertion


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


def _the_plan_was_asked_for(planner: MagicMock,
                            expected: OnAFlag) -> Assertion[UndoAttempt]:
    def assertion(_attempt: UndoAttempt) -> bool:
        if planner.call_args_list != [call(FLAG_CHANGES, expected)]:
            raise AssertionError(
                f"Expected the put-back planned once, for [{expected}], and the tier was "
                f"asked {planner.call_args_list}."
            )

        return True

    return assertion


def _it_was_asked_from(asked: _ARecordAskedAbout,
                       moment: datetime,
                       *, service: str | None) -> Assertion[UndoAttempt]:
    def assertion(_attempt: UndoAttempt) -> bool:
        if asked.asked_about != (service, SOME_FLAG, moment):
            raise AssertionError(
                f"Expected the record to be asked about [{service}]'s [{SOME_FLAG}] from "
                f"[{moment}], and it was asked {asked.asked_about}."
            )

        return True

    return assertion


def _a_restorer_that_puts_back(*, revision: bool = True,
                               automated_sync: bool = True) -> MagicMock:
    return a_call_answering(ROLLBACKS, DeploymentRestored(
        revision_put_back=revision, reconciliation_put_back=automated_sync
    ))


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


def _it_says_exactly(expected: str) -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if attempt.detail != expected:
            raise AssertionError(
                f"Expected the report to say [{expected}], and it said "
                f"[{attempt.detail}]."
            )

        return True

    return assertion


def _it_does_not_name_its_subject() -> Assertion[UndoAttempt]:
    def assertion(attempt: UndoAttempt) -> bool:
        if attempt.subject in attempt.detail:
            raise AssertionError(
                f"Expected the report not to name [{attempt.subject}] again, and "
                f"it said [{attempt.detail}]."
            )

        return True

    return assertion


def _an_autoscaling_restorer_that_puts_back(
    *, floor: bool = True,
    automated_sync: bool = True
) -> MagicMock:
    return a_call_answering(AUTOSCALER_PINS, AutoscalingRestored(
        floor_put_back=floor, reconciliation_put_back=automated_sync
    ))


def _a_capacity_restorer_that_puts_back(*, count: bool = True,
                                        automated_sync: bool = True) -> MagicMock:
    return a_call_answering(SCALE_OUTS, CapacityRestored(
        count_put_back=count, reconciliation_put_back=automated_sync
    ))


def _an_accelerator_pin_restorer_that_puts_back(
    *, pin: bool = True,
    automated_sync: bool = True
) -> MagicMock:
    return a_call_answering(ACCELERATOR_PINS, AcceleratorPinRestored(
        pin_put_back=pin, reconciliation_put_back=automated_sync
    ))


def _a_scale_out_left_behind(*, asked_for: int | NotRecorded) -> ReplicaUndo:
    """What a scale-out that asked for `asked_for` replicas left to put back."""
    return ReplicaUndo(service=SOME_OTHER_SERVICE, was_replicas=1, was_reconciling_itself=True,
                       replicas_asked_for=asked_for,
                       deployed_as=None)


def _a_rollout_of(wanted: int,
                  serving: int,
                  updated: int,
                  *, unavailable: int = 0,
                  paused: bool = False,
                  failed: bool = False,
                  awaiting_the_platform: bool = False) -> RolloutProgress:
    return RolloutProgress(
        replicas_wanted=wanted,
        replicas_serving=serving,
        replicas_updated=updated,
        replicas_unavailable=unavailable,
        is_paused=paused,
        has_failed=failed,
        is_awaiting_the_platform=awaiting_the_platform
    )


def _a_rollout_reporting(wanted: int,
                         serving: int,
                         updated: int,
                         *, unavailable: int = 0,
                         paused: bool = False,
                         failed: bool = False,
                         awaiting_the_platform: bool = False) -> MagicMock:
    """A platform answering with one rollout's counts, however often it is asked."""
    rollouts: MagicMock = create_autospec(RolloutReader, instance=True)
    rollouts.return_value = _a_rollout_of(
        wanted, serving, updated, unavailable=unavailable, paused=paused, failed=failed,
        awaiting_the_platform=awaiting_the_platform
    )

    return rollouts


def _a_fleet_s_rollout(*,
                       serving: int = THE_COUNT_IT_WAS_RUNNING,
                       updated: int = THE_COUNT_IT_WAS_RUNNING,
                       unavailable: int = 0,
                       failed: bool = False,
                       awaiting: bool = False,
                       last_sync: PlatformSync | None = None) -> MagicMock:
    """A platform answering with one rollout of a deployment asked to run the count it was
    running before Argus changed it."""
    rollouts = cast(MagicMock, create_autospec(RolloutReader, instance=True))
    rollouts.return_value = RolloutProgress(
        replicas_wanted=THE_COUNT_IT_WAS_RUNNING, replicas_serving=serving,
        replicas_updated=updated, replicas_unavailable=unavailable, has_failed=failed,
        is_awaiting_the_platform=awaiting, last_sync=last_sync
    )

    return rollouts


def _a_rollout_nobody_reads() -> MagicMock:
    """A platform an arrival has no reason to ask, failing the case where it does."""
    rollouts: MagicMock = create_autospec(
        RolloutReader, instance=True,
        side_effect=AssertionError("Expected no rollout to be read, and one was.")
    )

    return rollouts


def _rollouts_reading(*progress: RolloutProgress) -> MagicMock:
    """A platform answering each read with the next of these, in turn."""
    rollouts: MagicMock = create_autospec(RolloutReader, instance=True)
    rollouts.side_effect = list(progress)

    return rollouts


def _the_arrival_is(expected: Arrival) -> Assertion[Arrival]:
    """That the kind read the counts as this state of arrival."""
    def the_arrival_is(arrival: Arrival) -> bool:
        if arrival is not expected:
            raise AssertionError(
                f"Expected the arrival [{expected}], got [{arrival}]."
            )

        return True

    return the_arrival_is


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
    """`call_args_list` compared directly, for the reason `_the_write_was_asked`
    gives."""
    def assertion(dont_care_arrival: Arrival) -> bool:
        if rollouts.call_args_list != [call(service)]:
            raise AssertionError(
                f"Expected the rollout of [{service}] to be read once, got "
                f"{rollouts.call_args_list}"
            )

        return True

    return assertion


def _each_kind_waits_for(expected: dict[str, Arrival]) -> Assertion[dict[str, Arrival]]:
    """That every kind of action read this one window the way its own change
    arrives.

    Every kind named in one assertion rather than one test each, because a kind
    answering `ARRIVED` for everything satisfies all but the one that waits, and
    is the bug this exists to catch.
    """
    def each_kind_waits_for(measured: dict[str, Arrival]) -> bool:
        if measured != expected:
            disagreed = [
                f"[{kind}] answered [{measured.get(kind)}] rather than [{arrival}]"
                for kind, arrival in expected.items()
                if measured.get(kind) is not arrival
            ]
            raise AssertionError(
                "Expected each kind to wait for its own change, and "
                + "; ".join(disagreed) + "."
            )

        return True

    return each_kind_waits_for


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "a_plan", "its"), EVERY_KIND_OF_PLANNED_WRITE)
def test_a_change_made_is_said_from_its_action_and_its_way_back_as_its_write_said_it(
    kind: UndoableKind[Any], an_action: Callable[[], Action],
    a_plan: Callable[[], Planned[Any]], its: ChangeKind[Any, Any]
) -> None:
    # One sentence for a change, whoever builds it: the write that made it, and
    # a resumed walk holding only the action and the row's way back - which
    # puts the change back, or watches it, in the words the first walk would
    # have used.
    the_action = an_action()
    some_change_made = a_plan().descriptor
    as_its_write_said_it = kind.perform(
        the_action, a_plan(), the_writes(make=a_call_answering(its, some_change_made))
    ).said

    Scenario() \
        .given(
            the_action
        ) \
        .when(
            lambda: kind.said(the_action, some_change_made)
        ) \
        .then(
            the_answer_was(as_its_write_said_it)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "an_action", "a_plan", "its"), EVERY_KIND_OF_PLANNED_WRITE)
def test_a_change_as_recorded_is_the_change_its_write_performed(
    kind: UndoableKind[Any], an_action: Callable[[], Action],
    a_plan: Callable[[], Planned[Any]], its: ChangeKind[Any, Any]
) -> None:
    # What a resumed walk holds of a change it did not make is the action and
    # the row's way back. Rebuilt from those, it is what the write produced -
    # the same words and the same way back - so a change watched or put back by
    # a walk that did not make it is said as the walk that made it said it.
    the_action = an_action()
    some_change_made = a_plan().descriptor
    as_its_write_performed_it = kind.perform(
        the_action, a_plan(), the_writes(make=a_call_answering(its, some_change_made))
    )

    Scenario() \
        .given(
            the_action
        ) \
        .when(
            lambda: performed_as_recorded(the_action, some_change_made)
        ) \
        .then(
            the_answer_was(as_its_write_performed_it)
        )


@pytest.mark.unit
def test_a_change_as_recorded_is_said_by_the_kind_that_made_it() -> None:
    # Whose words are the kind's that made the change, found by the change -
    # the way a change is put back by the kind that made it.
    some_change_made = an_undo_descriptor_for(SOME_FLAG)
    some_words_for_it = "set the kuki flag the buki way"

    Scenario() \
        .given(
            a_kind := _a_kind_saying(some_words_for_it)
        ) \
        .when(
            lambda: performed_as_recorded(an_action_setting(SOME_FLAG, enabled=True),
                                          some_change_made,
                                          undoing_kinds=lambda dont_care_descriptor: a_kind)
        ) \
        .then(
            the_answer_was(Performed(said=some_words_for_it, undo_descriptor=some_change_made))
        )


def _a_kind_saying(words: str) -> MagicMock:
    """A kind of change whose words for any change are `words`."""
    kind: MagicMock = create_autospec(UndoableKind, instance=True)
    kind.said.return_value = words

    return kind


# Every kind of change, with the kind that made it, the plan the claim carried
# for it, the write tier's call that reads whether the change is still as Argus
# left it, and what that call is asked of the plan it is handed - `None` where a
# claim kept none - and the change. A flag's is a call of its own, asked with the
# plan beside the change, since a flag's history is read from the plan's own read,
# as the write reads it: with no plan it is asked nothing (`None`). Every other
# kind's is asked through the kind's row, of the change alone, plan or none.
EVERY_KIND_OF_CHECK = [
    pytest.param(RevertFeatureFlagKind(),
                 lambda: a_plan_of(a_planned_flag_change_for(SOME_FLAG, was_enabled=False)),
                 "flag_still_argus_s",
                 lambda planned, change: None if planned is None else (planned, change),
                 id="flag"),
    pytest.param(RollBackDeploymentKind(),
                 lambda: a_plan_of(a_rollback_descriptor_for(SOME_OTHER_SERVICE)),
                 "still_argus_s",
                 lambda dont_care_planned, change: (ROLLBACKS, change), id="rollback"),
    pytest.param(ScaleOutKind(), lambda: a_plan_of(a_resize_descriptor_for(SOME_OTHER_SERVICE)),
                 "still_argus_s",
                 lambda dont_care_planned, change: (SCALE_OUTS, change), id="scale-out"),
    pytest.param(PinAutoscalerKind(), lambda: a_plan_of(a_pin_descriptor_for(SOME_OTHER_SERVICE)),
                 "still_argus_s",
                 lambda dont_care_planned, change: (AUTOSCALER_PINS, change),
                 id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(),
                 lambda: a_plan_of(a_card_pin_descriptor_for(SOME_OTHER_SERVICE)),
                 "still_argus_s",
                 lambda dont_care_planned, change: (ACCELERATOR_PINS, change), id="card-pin")
]
# What a kind's read is asked of the plan a call hands it and the change -
# `None` where it asks the tier nothing.
type WhatTheReadIsAsked = Callable[[Planned[Any] | None, Any], tuple[object, ...] | None]

# What the write tier found of a change, in its own words: somebody's change
# since, and why nobody can say.
SOMEBODY_S_CHANGE_FOUND = "somebody set it to something else since"
WHY_NOBODY_CAN_SAY = "the platform did not answer"
# What a flag's kind says itself, of a claim that kept no plan.
NO_PLAN_KEPT = "keeps no plan"

# What the write tier can answer about a change Argus made, in its own words
# where it has any: still as Argus left it, changed since, or nobody can say.
EVERY_ANSWER_ABOUT_A_CHANGE = [
    pytest.param(lambda: ChangeFound(still_argus_s=True), id="still-argus-s"),
    pytest.param(lambda: ChangeFound(still_argus_s=False, found=SOMEBODY_S_CHANGE_FOUND),
                 id="changed-since"),
    pytest.param(lambda: ChangeFound(still_argus_s=None, found=WHY_NOBODY_CAN_SAY),
                 id="nobody-can-say")
]


@pytest.mark.unit
@pytest.mark.parametrize("an_answer", EVERY_ANSWER_ABOUT_A_CHANGE)
@pytest.mark.parametrize(("kind", "a_plan", "check", "asked"), EVERY_KIND_OF_CHECK)
def test_each_kind_asks_the_write_tier_whether_its_change_is_still_argus_s(
    kind: UndoableKind[Any], a_plan: Callable[[], Planned[Any]], check: str,
    asked: WhatTheReadIsAsked, an_answer: Callable[[], ChangeFound]
) -> None:
    # The write's own "made" rule, asked without the write: through the tier the
    # write compares through, with what that kind's read takes. What the tier
    # answers is the answer - nothing here reads the estate, and nothing turns
    # "nobody can say" into either of the others.
    the_plan = a_plan()
    the_answer = an_answer()

    Scenario() \
        .given(
            asking := _a_check_answering(the_answer)
        ) \
        .when(
            lambda: kind.still_argus_s(the_plan, the_plan.descriptor,
                                       the_writes(**{check: asking}))
        ) \
        .then(all_of(
            _asked_as_its_read_needs(asking, asked(the_plan, the_plan.descriptor)),
            the_answer_was(the_answer)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_plan", "check", "asked"), EVERY_KIND_OF_CHECK)
def test_each_kind_asked_of_a_change_whose_claim_kept_no_plan_asks_what_its_read_needs(
    kind: UndoableKind[Any], a_plan: Callable[[], Planned[Any]], check: str,
    asked: WhatTheReadIsAsked
) -> None:
    # Every kind but a flag reads the change alone, and asks the tier all the
    # same. A flag's history is read from the plan's own read, so with none
    # nobody can say, saying why - and the tier is asked nothing.
    no_plan = None
    the_change = a_plan().descriptor

    Scenario() \
        .given(
            asking := _a_check_answering(ChangeFound(still_argus_s=True))
        ) \
        .when(
            lambda: kind.still_argus_s(no_plan, the_change, the_writes(**{check: asking}))
        ) \
        .then(
            _asked_as_its_read_needs(asking, asked(no_plan, the_change))
        )


def _asked_as_its_read_needs(asking: MagicMock,
                             expected: tuple[object, ...] | None) -> Assertion[ChangeFound]:
    """The tier asked once with `expected` - or, where `expected` is `None`,
    asked nothing and nobody able to say, for want of a plan."""
    def assertion(found: ChangeFound) -> bool:
        if expected is not None:
            return _the_check_was_asked(asking, *expected)(found)

        if (asking.called or found.still_argus_s is not None
                or NO_PLAN_KEPT not in (found.found or "")):
            raise AssertionError(
                f"Expected the tier asked nothing and nobody able to say, naming "
                f"[{NO_PLAN_KEPT}], got [{found.still_argus_s}] finding [{found.found}], the "
                f"tier asked {asking.call_args_list}."
            )

        return True

    return assertion


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_plan", "check", "dont_care_asked"), EVERY_KIND_OF_CHECK)
def test_asking_whether_a_change_is_still_argus_s_writes_nothing(
    kind: UndoableKind[Any], a_plan: Callable[[], Planned[Any]], check: str,
    dont_care_asked: WhatTheReadIsAsked
) -> None:
    # A resumed walk asks it before it watches a change it did not make, and a
    # question that wrote would be a second change made on a guess.
    the_plan = a_plan()

    Scenario() \
        .given(
            writes := the_writes(**{check: _a_check_answering(ChangeFound(still_argus_s=True))})
        ) \
        .when(
            lambda: kind.still_argus_s(the_plan, the_plan.descriptor, writes)
        ) \
        .then(
            _nothing_was_written_through(writes)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("dont_care_kind", "a_plan", "check", "asked"), EVERY_KIND_OF_CHECK)
def test_whether_a_change_is_still_argus_s_is_asked_by_the_kind_that_made_it(
    dont_care_kind: UndoableKind[Any], a_plan: Callable[[], Planned[Any]], check: str,
    asked: WhatTheReadIsAsked
) -> None:
    # A resumed walk holds the claim's plan and the row's way back, and nothing
    # saying which kind made the change but the way back itself - so the change
    # finds its kind, as it does to be put back, and is asked after through that
    # kind's own read: another's row beside it is another kind's question.
    the_plan = a_plan()
    the_answer = ChangeFound(still_argus_s=True)

    Scenario() \
        .given(
            asking := _a_check_answering(the_answer)
        ) \
        .when(
            lambda: still_argus_s(the_plan,
                                  the_plan.descriptor,
                                  writes=the_writes(**{check: asking}))
        ) \
        .then(all_of(
            _asked_as_its_read_needs(asking, asked(the_plan, the_plan.descriptor)),
            the_answer_was(the_answer)
        ))


def _the_check_was_asked(check: MagicMock, *about: object) -> Assertion[object]:
    """Asked once, about `about` - the change as the row records it, the plan
    the claim carries, or both. `call_args_list` compared directly, for the
    reason `_the_write_was_asked` gives."""
    def assertion(dont_care_answer: object) -> bool:
        if check.call_args_list != [call(*about)]:
            raise AssertionError(
                f"Expected the write tier asked once about {list(about)}, got "
                f"{check.call_args_list}."
            )

        return True

    return assertion


# Every kind of action that is planned, with a plan of it and the row the write
# tier is asked through whether a claim's change on that plan was made.
EVERY_KIND_OF_MADE_READ = [
    pytest.param(RevertFeatureFlagKind(),
                 lambda: a_plan_of(a_planned_flag_change_for(SOME_FLAG, was_enabled=False)),
                 FLAG_CHANGES, id="flag"),
    pytest.param(RollBackDeploymentKind(),
                 lambda: a_plan_of(a_rollback_descriptor_for(SOME_OTHER_SERVICE)),
                 ROLLBACKS, id="rollback"),
    pytest.param(ScaleOutKind(),
                 lambda: a_plan_of(a_resize_descriptor_for(SOME_OTHER_SERVICE)),
                 SCALE_OUTS, id="scale-out"),
    pytest.param(PinAutoscalerKind(),
                 lambda: a_plan_of(a_pin_descriptor_for(SOME_OTHER_SERVICE)),
                 AUTOSCALER_PINS, id="autoscaler-pin"),
    pytest.param(PinToAcceleratorKind(),
                 lambda: a_plan_of(a_card_pin_descriptor_for(SOME_OTHER_SERVICE)),
                 ACCELERATOR_PINS, id="card-pin")
]

# What the write tier can answer about a claim's change on its plan, built from
# the plan: made - the plan's change, and when - or not made, carrying nothing,
# or carrying the plan where the suspension before the change landed alone.
EVERY_ANSWER_ABOUT_A_CLAIM = [
    pytest.param(lambda planned: Made(descriptor=planned.descriptor,
                                      made_at=THE_WRITE_LANDED_AT), id="made"),
    pytest.param(lambda dont_care_planned: NotMade(left_behind=None), id="nothing-landed"),
    pytest.param(lambda planned: NotMade(left_behind=planned.descriptor),
                 id="its-suspension-alone-landed")
]

# What a read refused for, in the tier's own words: somebody's change since the
# plan, and an answer it could not read.
SOMEBODY_CHANGED_IT_SINCE_THE_PLAN = "somebody changed it since the plan"
AN_ANSWER_NOBODY_COULD_READ = "the platform's answer could not be read"

# The two refusals a read can raise, as the tier's client raises them:
# somebody's change since the plan, and a refusal that says nothing of what is
# there.
EVERY_REFUSAL_OF_A_READ = [
    pytest.param(lambda: ChangeRefused(
        a_change_made_since(SOMEBODY_CHANGED_IT_SINCE_THE_PLAN, left_behind=None,
                            performed=False)
    ), id="changed-since"),
    pytest.param(lambda: ChangeRefused(with_what_it_left(AN_ANSWER_NOBODY_COULD_READ, None)),
                 id="nobody-can-say")
]


@pytest.mark.unit
@pytest.mark.parametrize("an_answer", EVERY_ANSWER_ABOUT_A_CLAIM)
@pytest.mark.parametrize(("kind", "a_plan", "its"), EVERY_KIND_OF_MADE_READ)
def test_each_kind_asks_the_write_tier_whether_the_claim_s_change_was_made(
    kind: UndoableKind[Any], a_plan: Callable[[], Planned[Any]], its: ChangeKind[Any, Any],
    an_answer: Callable[[Planned[Any]], Made[Any] | NotMade[Any]]
) -> None:
    # A resumed walk asks before anything else, on the plan the claim carries:
    # through the tier the write compares through, the write's own rule without
    # the write. What the tier answers is the answer - made, with when, or not
    # made, with what it left - and nothing here works either out again.
    the_plan = a_plan()
    the_answer = an_answer(the_plan)

    Scenario() \
        .given(
            asking := a_call_answering(its, the_answer)
        ) \
        .when(
            lambda: kind.whether_it_was_made(the_plan, the_writes(was_made=asking))
        ) \
        .then(all_of(
            _the_check_was_asked(asking, its, the_plan),
            the_answer_was(the_answer)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "a_plan", "its"), EVERY_KIND_OF_MADE_READ)
def test_asking_whether_the_claim_s_change_was_made_writes_nothing(
    kind: UndoableKind[Any], a_plan: Callable[[], Planned[Any]], its: ChangeKind[Any, Any]
) -> None:
    # Asked before the walk decides whether to act again: a question that wrote
    # would be the second write the read exists to rule out.
    Scenario() \
        .given(
            writes := the_writes(was_made=a_call_answering(its, NotMade(left_behind=None)))
        ) \
        .when(
            lambda: kind.whether_it_was_made(a_plan(), writes)
        ) \
        .then(
            _nothing_was_written_through(writes)
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_refusal", EVERY_REFUSAL_OF_A_READ)
@pytest.mark.parametrize(("kind", "a_plan", "its"), EVERY_KIND_OF_MADE_READ)
def test_a_read_refused_reaches_whoever_asked_whether_it_was_made_as_the_tier_raised_it(
    kind: UndoableKind[Any], a_plan: Callable[[], Planned[Any]], its: ChangeKind[Any, Any],
    a_refusal: Callable[[], ChangeRefused]
) -> None:
    # Somebody's change since the plan, or an estate nobody can read: which it
    # was decides whether the walk escalates carrying what landed or says nobody
    # can say - from the refusal's own kind. A kind that caught it, or wrapped
    # it, would turn the one into the other.
    refused = a_refusal()

    Scenario() \
        .given(
            refusing := a_call_raising(its, refused)
        ) \
        .when(attempting(
            lambda: kind.whether_it_was_made(a_plan(), the_writes(was_made=refusing))
        )) \
        .then(
            the_same_error_reached_the_caller(refused)
        )


# What stopped the write tier planning a flag, in the failure's own words.
WHY_THE_PLAN_FAILED = "the write tier is down"


@pytest.mark.unit
def test_a_flag_the_plan_finds_already_back_is_put_back_with_nothing_written() -> None:
    # A put-back whose answer was lost, asked again. Nobody but Argus has changed
    # the flag since Argus set it, so a flag the plan found already in the state
    # asked for is Argus's own put-back having landed: put back, as asked, and
    # writing it a second time is a write nothing asked for. Refused as spent, it
    # would report a change that is back where Argus found it as one nobody can
    # account for.
    set_state = _a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(
                plan=_a_flag_plan_refused_as_already_as_asked(), make=set_state))
        ) \
        .then(all_of(
            _it_reports(Undone.RESTORED),
            _nothing_was_written(set_state)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("a_planner", [
    pytest.param(lambda: _a_flag_plan_refused_as_already_as_asked(), id="switched-back"),
    pytest.param(a_flag_planner, id="switched-back-and-over-again"),
    pytest.param(lambda: _a_flag_plan_that_failed(), id="and-the-plan-failed")
])
def test_a_flag_somebody_changed_while_its_plan_was_being_read_is_left_as_found(
    a_planner: Callable[[], MagicMock]
) -> None:
    # The write refuses a change made since the plan was read, so one made
    # before it has to be seen by the question - which therefore comes after
    # the plan. Asked first, it would miss this one: a flag somebody switched
    # back would be reported as put back by Argus, one they then switched over
    # again would be written over, and one whose plan failed would be escalated
    # as a change of Argus's nobody can account for.
    set_state = _a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True),
            the_flag := _AFlagChangedWhileItIsPlanned(a_planner())
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(
                plan=the_flag.plan,
                was_flag_changed_by_others_since=the_flag.changed_from_outside,
                make=set_state))
        ) \
        .then(all_of(
            _it_reports(Undone.LEFT_AS_FOUND),
            _nothing_was_written(set_state),
            _it_says_exactly("was left as found: it has been changed from outside since "
                             "Argus set it")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("a_planner", [
    pytest.param(lambda: _a_flag_plan_that_failed(), id="never-answered"),
    pytest.param(lambda: _a_flag_plan_the_tier_refused(), id="refused-by-the-tier")
])
def test_a_flag_whose_plan_failed_is_not_put_back_and_says_why(
    a_planner: Callable[[], MagicMock]
) -> None:
    # The tier writes a flag only from a plan, so with none there is nothing to
    # write - and nobody else having changed the flag, the change left standing
    # is Argus's, in the words of what stopped the plan. The tier's own refusal
    # is no plan either: only one refused as spent says the flag is back.
    set_state = _a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(
                plan=a_planner(), make=set_state))
        ) \
        .then(all_of(
            _it_reports(Undone.NOT_ESTABLISHED),
            _nothing_was_written(set_state),
            _it_says_exactly(f"could not be put back ON: {WHY_THE_PLAN_FAILED}")
        ))


@pytest.mark.unit
def test_a_flag_whose_history_could_not_be_read_is_not_put_back() -> None:
    # A read that failed is nobody can say, as the tier's own answer of nobody
    # can say is - never "nobody has been in here", which would overwrite
    # whatever somebody did since.
    set_state = _a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(
                was_flag_changed_by_others_since=_a_flag_history_nobody_can_read(),
                make=set_state))
        ) \
        .then(all_of(
            _it_reports(Undone.NOT_ESTABLISHED),
            _nothing_was_written(set_state)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("what_finds_it_away", [
    pytest.param(lambda: {"plan": a_call_raising(FLAG_CHANGES,
                                                 WriteTierUnreachable("no session"))},
                 id="its-plan"),
    pytest.param(lambda: {"was_flag_changed_by_others_since":
                          _a_flag_history_asked_of_a_server_that_is_away()},
                 id="its-history")
])
def test_a_flag_s_put_back_that_finds_the_write_server_away_is_left_to_a_later_try(
    what_finds_it_away: Callable[[], dict[str, Callable[..., Any]]]
) -> None:
    # The server can go between any two of the questions a flag's put-back asks, and
    # none of them is an answer about the flag.
    set_state = _a_flag_setter()

    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(attempting(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(
                make=set_state, **what_finds_it_away()))
        )) \
        .then(all_of(
            an_error_was_raised(WriteTierUnreachable),
            _nothing_was_written(set_state)
        ))


@pytest.mark.unit
def test_a_flag_history_that_could_not_be_read_is_logged(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Answered as nobody can say, which is right, and which loses the reason -
    # so the reason is logged here, where the exception still is.
    Scenario() \
        .given(
            descriptor := an_undo_descriptor_for(SOME_FLAG, was_enabled=True)
        ) \
        .when(
            lambda: RevertFeatureFlagKind().undo(descriptor, the_way_back(
                was_flag_changed_by_others_since=_a_flag_history_nobody_can_read()))
        ) \
        .then(
            one_record_was_logged(caplog, THE_KINDS, logging.WARNING,
                                  "flag history could not be read",
                                  values={"flag": SOME_FLAG}, failure=ConnectionError)
        )


def _a_flag_plan_refused_as_already_as_asked() -> MagicMock:
    """The write tier refusing the plan as an action already spent - the flag
    already in the state asked for - in the words of the refusal the tier
    builds, as the tier's client raises it."""
    return a_call_raising(FLAG_CHANGES, ChangeRefused(
        an_exhausted_action(f"flag [{SOME_FLAG}] is already ON")
    ))


def _a_flag_plan_that_failed() -> MagicMock:
    """The write tier answering neither with a plan nor with a refusal."""
    return a_call_raising(FLAG_CHANGES, ConnectionError(WHY_THE_PLAN_FAILED))


def _a_flag_plan_the_tier_refused() -> MagicMock:
    """The write tier refusing to plan for a reason other than the flag already
    being as asked, with nothing of Argus's left by the asking."""
    return a_call_raising(FLAG_CHANGES, ChangeRefused(
        a_refusal_saying_what_it_left(WHY_THE_PLAN_FAILED, left_behind=None)
    ))


class _AFlagChangedWhileItIsPlanned:
    """A flag somebody changes while the write tier reads it to plan from: the
    provider's history holds nothing of theirs until the plan is asked for, and
    their change from then on."""

    def __init__(self, planner: MagicMock) -> None:
        self._planner = planner
        self._changed = False

    def plan(self, its: ChangeKind[Any, Any], asked: OnAFlag, /) -> object:
        self._changed = True

        return self._planner(its, asked)

    def changed_from_outside(self,
                             dont_care_service: str | None,
                             dont_care_flag: str,
                             dont_care_since: datetime, /) -> bool:
        return self._changed


def _a_flag_history_asked_of_a_server_that_is_away() -> WhetherOthersChangedIt:
    """Argus's own write server gone by the time the event log is asked for."""
    def changed_from_outside(dont_care_service: str | None,
                             dont_care_flag: str,
                             dont_care_since: datetime) -> bool | None:
        raise WriteTierUnreachable("no session")

    return changed_from_outside


def _a_flag_history_nobody_can_read() -> WhetherOthersChangedIt:
    """The provider's event log could not be read at all."""
    def changed_from_outside(dont_care_service: str | None,
                             dont_care_flag: str,
                             dont_care_since: datetime) -> bool | None:
        raise ConnectionError("the write tier is down")

    return changed_from_outside
