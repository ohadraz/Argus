"""A receipt for every call the Mitigator makes (spec §4 principle 6).

Every call out of the process is written to the replay log, with what was asked
and what came back, so an incident can be examined later without reaching the
estate again. The Mitigator's calls are the ones a later reader most needs: the
writes that changed production and the ones that put it back, the plans each
was written from, the reads a resumed walk asks of the estate, and the reads
the verification wait judged the change on.

Kept around the bundles the calls are made through rather than at each place
that makes one: the bundles are bound once for the process, and an incident is
known only when an action is taken for it - so whoever takes it receipts the
bundle it was handed, under the incident it is taking it for. The receipt itself
is `core.replay.receipted`'s, one place every call passes through.

Each member of the bundles is one call to a tier, so each is filed under the
tier's own name for it, and its arguments under the names the tier asks them
by. A call that raised files nothing: nothing came back.
"""

from __future__ import annotations

from typing import Final

from core.replay import Replay, receipted

from mitigation.tools import PerformingWrites, PuttingBack

__all__ = [
    "ACCELERATOR_ARGUMENT",
    "ACCELERATOR_PIN_STILL_ARGUS_S_TOOL",
    "ALERT_RULE_TOOL",
    "APPLICATION_ARGUMENT",
    "AUTOSCALER_PIN_STILL_ARGUS_S_TOOL",
    "DESCRIPTOR_ARGUMENT",
    "DISCARD_CACHE_ENTRIES_TOOL",
    "ENABLED_ARGUMENT",
    "FLAG_ARGUMENT",
    "FLAG_CHANGED_BY_OTHERS_TOOL",
    "FLAG_STILL_ARGUS_S_TOOL",
    "KEYS_ARGUMENT",
    "METRICS_SUMMARY_TOOL",
    "PIN_AUTOSCALER_TOOL",
    "PIN_TO_ACCELERATOR_TOOL",
    "PLANNED_ARGUMENT",
    "PLAN_ACCELERATOR_PIN_TOOL",
    "PLAN_AUTOSCALER_PIN_TOOL",
    "PLAN_FLAG_TOOL",
    "PLAN_ROLLBACK_TOOL",
    "PLAN_SCALE_OUT_TOOL",
    "RESTART_SERVICE_TOOL",
    "RESTORE_ACCELERATOR_PIN_TOOL",
    "RESTORE_AUTOSCALER_FLOOR_TOOL",
    "RESTORE_DEPLOYMENT_TOOL",
    "RESTORE_REPLICA_COUNT_TOOL",
    "ROLLBACK_STILL_ARGUS_S_TOOL",
    "ROLLOUT_PROGRESS_TOOL",
    "ROLL_BACK_DEPLOYMENT_TOOL",
    "RULE_ARGUMENT",
    "SCALE_OUT_STILL_ARGUS_S_TOOL",
    "SCALE_OUT_TOOL",
    "SERVICE_ARGUMENT",
    "SET_FEATURE_FLAG_TOOL",
    "SINCE_ARGUMENT",
    "WHETHER_ACCELERATOR_PIN_WAS_MADE_TOOL",
    "WHETHER_AUTOSCALER_PIN_WAS_MADE_TOOL",
    "WHETHER_FLAG_WAS_MADE_TOOL",
    "WHETHER_ROLLBACK_WAS_MADE_TOOL",
    "WHETHER_SCALE_OUT_WAS_MADE_TOOL",
    "receipted_putting_back",
    "receipted_writes",
]

# The write tier's names for the writes that perform a mitigation.
SET_FEATURE_FLAG_TOOL: Final = "set_feature_flag"
RESTART_SERVICE_TOOL: Final = "restart_service"
ROLL_BACK_DEPLOYMENT_TOOL: Final = "roll_back_deployment"
SCALE_OUT_TOOL: Final = "scale_out"
PIN_AUTOSCALER_TOOL: Final = "pin_autoscaler"
DISCARD_CACHE_ENTRIES_TOOL: Final = "discard_cache_entries"
PIN_TO_ACCELERATOR_TOOL: Final = "pin_to_accelerator"

# And for the plans each is written from.
PLAN_FLAG_TOOL: Final = "plan_flag"
PLAN_ROLLBACK_TOOL: Final = "plan_rollback"
PLAN_SCALE_OUT_TOOL: Final = "plan_scale_out"
PLAN_AUTOSCALER_PIN_TOOL: Final = "plan_autoscaler_pin"
PLAN_ACCELERATOR_PIN_TOOL: Final = "plan_accelerator_pin"

# And for the reads a resumed walk asks: whether a change is still as Argus left
# it, and whether a claim's change was made.
FLAG_STILL_ARGUS_S_TOOL: Final = "flag_still_argus_s"
ROLLBACK_STILL_ARGUS_S_TOOL: Final = "rollback_still_argus_s"
SCALE_OUT_STILL_ARGUS_S_TOOL: Final = "scale_out_still_argus_s"
AUTOSCALER_PIN_STILL_ARGUS_S_TOOL: Final = "autoscaler_pin_still_argus_s"
ACCELERATOR_PIN_STILL_ARGUS_S_TOOL: Final = "accelerator_pin_still_argus_s"
WHETHER_FLAG_WAS_MADE_TOOL: Final = "whether_flag_was_made"
WHETHER_ROLLBACK_WAS_MADE_TOOL: Final = "whether_rollback_was_made"
WHETHER_SCALE_OUT_WAS_MADE_TOOL: Final = "whether_scale_out_was_made"
WHETHER_AUTOSCALER_PIN_WAS_MADE_TOOL: Final = "whether_autoscaler_pin_was_made"
WHETHER_ACCELERATOR_PIN_WAS_MADE_TOOL: Final = "whether_accelerator_pin_was_made"

# And for what puts a change back, and the check that guards a flag's.
RESTORE_DEPLOYMENT_TOOL: Final = "restore_deployment"
RESTORE_REPLICA_COUNT_TOOL: Final = "restore_replica_count"
RESTORE_AUTOSCALER_FLOOR_TOOL: Final = "restore_autoscaler_floor"
RESTORE_ACCELERATOR_PIN_TOOL: Final = "restore_accelerator_pin"
FLAG_CHANGED_BY_OTHERS_TOOL: Final = "was_flag_changed_by_others_since"

# The read tier's names for the reads the verification wait judges a change on.
METRICS_SUMMARY_TOOL: Final = "get_metrics_summary"
ALERT_RULE_TOOL: Final = "get_alert_rule"
ROLLOUT_PROGRESS_TOOL: Final = "get_rollout_progress"

# The names the tiers ask the calls above by.
PLANNED_ARGUMENT: Final = "planned"
ENABLED_ARGUMENT: Final = "enabled"
SERVICE_ARGUMENT: Final = "service"
KEYS_ARGUMENT: Final = "keys"
FLAG_ARGUMENT: Final = "flag"
APPLICATION_ARGUMENT: Final = "application"
ACCELERATOR_ARGUMENT: Final = "accelerator"
DESCRIPTOR_ARGUMENT: Final = "descriptor"
SINCE_ARGUMENT: Final = "since"
RULE_ARGUMENT: Final = "rule"


def receipted_writes(writes: PerformingWrites, replay: Replay) -> PerformingWrites:
    """`writes`, every member keeping a receipt in `replay` for each answer it
    returns.

    Every member, each spelled out: a member added to the bundle and not here is
    a type error rather than a call the log never hears of.
    """
    return PerformingWrites(
        set_state=receipted(replay, SET_FEATURE_FLAG_TOOL, writes.set_state,
                            PLANNED_ARGUMENT, ENABLED_ARGUMENT),
        restart=receipted(replay, RESTART_SERVICE_TOOL, writes.restart, SERVICE_ARGUMENT),
        roll_back=receipted(replay, ROLL_BACK_DEPLOYMENT_TOOL, writes.roll_back,
                            PLANNED_ARGUMENT),
        scale_out=receipted(replay, SCALE_OUT_TOOL, writes.scale_out, PLANNED_ARGUMENT),
        pin=receipted(replay, PIN_AUTOSCALER_TOOL, writes.pin, PLANNED_ARGUMENT),
        discard=receipted(replay, DISCARD_CACHE_ENTRIES_TOOL, writes.discard, KEYS_ARGUMENT),
        pin_to_accelerator=receipted(replay, PIN_TO_ACCELERATOR_TOOL,
                                     writes.pin_to_accelerator, PLANNED_ARGUMENT),
        plan_flag=receipted(replay, PLAN_FLAG_TOOL, writes.plan_flag,
                            FLAG_ARGUMENT, ENABLED_ARGUMENT),
        plan_rollback=receipted(replay, PLAN_ROLLBACK_TOOL, writes.plan_rollback,
                                APPLICATION_ARGUMENT),
        plan_scale_out=receipted(replay, PLAN_SCALE_OUT_TOOL, writes.plan_scale_out,
                                 APPLICATION_ARGUMENT),
        plan_autoscaler_pin=receipted(replay, PLAN_AUTOSCALER_PIN_TOOL,
                                      writes.plan_autoscaler_pin, APPLICATION_ARGUMENT),
        plan_accelerator_pin=receipted(replay, PLAN_ACCELERATOR_PIN_TOOL,
                                       writes.plan_accelerator_pin,
                                       APPLICATION_ARGUMENT, ACCELERATOR_ARGUMENT),
        flag_still_argus_s=receipted(replay, FLAG_STILL_ARGUS_S_TOOL,
                                     writes.flag_still_argus_s,
                                     PLANNED_ARGUMENT, DESCRIPTOR_ARGUMENT),
        rollback_still_argus_s=receipted(replay, ROLLBACK_STILL_ARGUS_S_TOOL,
                                         writes.rollback_still_argus_s, DESCRIPTOR_ARGUMENT),
        scale_out_still_argus_s=receipted(replay, SCALE_OUT_STILL_ARGUS_S_TOOL,
                                          writes.scale_out_still_argus_s, DESCRIPTOR_ARGUMENT),
        autoscaler_pin_still_argus_s=receipted(replay, AUTOSCALER_PIN_STILL_ARGUS_S_TOOL,
                                               writes.autoscaler_pin_still_argus_s,
                                               DESCRIPTOR_ARGUMENT),
        accelerator_pin_still_argus_s=receipted(replay, ACCELERATOR_PIN_STILL_ARGUS_S_TOOL,
                                                writes.accelerator_pin_still_argus_s,
                                                DESCRIPTOR_ARGUMENT),
        whether_flag_was_made=receipted(replay, WHETHER_FLAG_WAS_MADE_TOOL,
                                        writes.whether_flag_was_made, PLANNED_ARGUMENT),
        whether_rollback_was_made=receipted(replay, WHETHER_ROLLBACK_WAS_MADE_TOOL,
                                            writes.whether_rollback_was_made, PLANNED_ARGUMENT),
        whether_scale_out_was_made=receipted(replay, WHETHER_SCALE_OUT_WAS_MADE_TOOL,
                                             writes.whether_scale_out_was_made,
                                             PLANNED_ARGUMENT),
        whether_autoscaler_pin_was_made=receipted(replay, WHETHER_AUTOSCALER_PIN_WAS_MADE_TOOL,
                                                  writes.whether_autoscaler_pin_was_made,
                                                  PLANNED_ARGUMENT),
        whether_accelerator_pin_was_made=receipted(replay,
                                                   WHETHER_ACCELERATOR_PIN_WAS_MADE_TOOL,
                                                   writes.whether_accelerator_pin_was_made,
                                                   PLANNED_ARGUMENT)
    )


def receipted_putting_back(putting_back: PuttingBack, replay: Replay) -> PuttingBack:
    """`putting_back`, every member keeping a receipt in `replay` for each answer
    it returns - each spelled out, for `receipted_writes`' reason."""
    return PuttingBack(
        plan_flag=receipted(replay, PLAN_FLAG_TOOL, putting_back.plan_flag,
                            FLAG_ARGUMENT, ENABLED_ARGUMENT),
        set_state=receipted(replay, SET_FEATURE_FLAG_TOOL, putting_back.set_state,
                            PLANNED_ARGUMENT, ENABLED_ARGUMENT),
        restore_deployment=receipted(replay, RESTORE_DEPLOYMENT_TOOL,
                                     putting_back.restore_deployment, DESCRIPTOR_ARGUMENT),
        restore_capacity=receipted(replay, RESTORE_REPLICA_COUNT_TOOL,
                                   putting_back.restore_capacity, DESCRIPTOR_ARGUMENT),
        restore_autoscaling=receipted(replay, RESTORE_AUTOSCALER_FLOOR_TOOL,
                                      putting_back.restore_autoscaling, DESCRIPTOR_ARGUMENT),
        restore_accelerator_pin=receipted(replay, RESTORE_ACCELERATOR_PIN_TOOL,
                                          putting_back.restore_accelerator_pin,
                                          DESCRIPTOR_ARGUMENT),
        changed_from_outside=receipted(replay, FLAG_CHANGED_BY_OTHERS_TOOL,
                                       putting_back.changed_from_outside,
                                       FLAG_ARGUMENT, SINCE_ARGUMENT)
    )
