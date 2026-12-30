"""What Argus does to a service, and what came of doing it.

The walk that takes an action, the Mitigator that makes it, the write tier that
carries it, the record that keeps it, the memory that recalls it and every
reader that tells of it have to agree about its shape, and a shape kept inside
one of them is one the others install it to read. So it lives here, knowing the
kernel, the evidence an action is worked out from (`evidence_contract`) and the
hypothesis a candidate answers (`investigation_contract`): the circumstances a
round established for an action, the kinds of action and the verdict on one,
what puts a change back and what putting it back did, the plan read before a
change, the table saying what each kind that leaves something to put back is
asked for with and through which of the write tier's tools, how long a change may
take, a platform's refusal and the gate's, the row an action leaves, whether its
change still stands and the sentence that says so, the words an action is said in
wherever it is told of, the claim a resumed walk reads back, what an attempt found
out about its candidate, and the candidate, the attempt and the record that name an
action by its identity.
Which actions Argus may take on its own is the Mitigator's policy and no part of
this. A caller names this package and nothing under it.

A walk's saved state holds these models, and is brought up by no step: a field
or a value added to one it holds raises the orchestrator's `WALK_STATE_SHAPE`,
as `core.stored` says of the kernel's.
"""

from mitigation_contract.action import (
    CACHE,
    DEPLOYMENT_PLATFORM,
    DISCARD_CACHE_ENTRIES,
    FLAG_PROVIDER,
    PIN_AUTOSCALER,
    PIN_TO_ACCELERATOR,
    RESTART_SERVICE,
    REVERT_FEATURE_FLAG,
    ROLL_BACK_DEPLOYMENT,
    SCALE_OUT,
    AcceleratorPinRestored,
    Action,
    ActionIdentity,
    ActionKind,
    ActionType,
    AutoscalingRestored,
    CacheEntriesDiscarded,
    CapacityRestored,
    DeploymentRestored,
    DiscardCacheEntries,
    Leaves,
    Outcome,
    PinAutoscaler,
    PinToAccelerator,
    Platform,
    RestartedService,
    RestartService,
    RevertFeatureFlag,
    RollBackDeployment,
    ScaleOut,
    UnreadVerdict,
    Verdict,
    WhatArgusDid,
    changes_something_persistent,
    leaves_something_to_put_back,
    the_actions_through,
    the_identity_of,
    the_identity_recorded,
    the_kind,
)
from mitigation_contract.attempt import (
    Attempt,
)
from mitigation_contract.candidate import (
    CandidateResult,
    WhatWouldBeTried,
)
from mitigation_contract.change_refusal import (
    ChangeRefusal,
    ChangeRefusalKind,
    ChangeRefused,
    OutcomeUnknown,
    a_change_made_since,
    a_lost_run,
    a_refusal_saying_what_it_left,
    an_exhausted_action,
    an_unreachable_platform,
    with_what_it_left,
)
from mitigation_contract.changes import (
    A_CHANGE_TAKES_AT_MOST,
    ACCELERATOR_PINS,
    AUTOSCALER_PINS,
    FLAG_CHANGES,
    ROLLBACKS,
    SCALE_OUTS,
    THE_CHANGE_KINDS,
    ChangeKind,
    ChangeTool,
    OnAFlag,
    OnAService,
    OnAServicesCard,
    PlatformChangeKind,
    PutBack,
    ReadTool,
    the_tools_of,
)
from mitigation_contract.circumstances import (
    Circumstances,
)
from mitigation_contract.claimed_action import (
    ClaimedAction,
)
from mitigation_contract.planned import (
    ChangeFound,
    FlagState,
    Made,
    NotMade,
    Planned,
)
from mitigation_contract.refusal import (
    RECOMMENDED_RATHER_THAN_TAKEN,
    Refusal,
    an_incident_said_short,
    whose_open_change,
    why_it_was_refused,
)
from mitigation_contract.remembered import (
    WhatWasTried,
)
from mitigation_contract.saying import (
    an_action_not_said,
    an_action_said,
    for_the_candidate,
    to_the_card,
    what_the_action_does,
    what_to_do,
    what_was_done,
    what_was_not_done,
    what_was_tried,
    whether_it_can_be_put_back,
)
from mitigation_contract.standing import (
    NOTHING_LEFT_TO_PUT_BACK,
    ChangeMade,
    ChangeStanding,
    HowItStands,
    as_it_was_found,
    how_it_stands,
    what_became_of,
)
from mitigation_contract.taken_action import (
    ActionProgress,
    AlreadyClaimed,
    ClaimAnswer,
    Claimed,
    SubjectOpen,
    TakenAction,
    UnreadableAction,
    nobody_can_account_for,
)
from mitigation_contract.undo_descriptor import (
    AcceleratorPinUndo,
    AutoscalerUndo,
    DeploymentRef,
    DeploymentRollbackUndo,
    FlagUndo,
    PlatformUndo,
    ReplicaUndo,
    UndoDescriptor,
    as_the_platform_calls_it,
    parse_undo_descriptor,
    said_of_its_sync,
    whose_sync_is_stopped_for,
)
from mitigation_contract.undone import (
    Undone,
)

__all__ = [
    "A_CHANGE_TAKES_AT_MOST",
    "ACCELERATOR_PINS",
    "AUTOSCALER_PINS",
    "CACHE",
    "DEPLOYMENT_PLATFORM",
    "DISCARD_CACHE_ENTRIES",
    "FLAG_CHANGES",
    "FLAG_PROVIDER",
    "NOTHING_LEFT_TO_PUT_BACK",
    "PIN_AUTOSCALER",
    "PIN_TO_ACCELERATOR",
    "RESTART_SERVICE",
    "REVERT_FEATURE_FLAG",
    "ROLLBACKS",
    "ROLL_BACK_DEPLOYMENT",
    "SCALE_OUT",
    "SCALE_OUTS",
    "THE_CHANGE_KINDS",
    "AcceleratorPinRestored",
    "AcceleratorPinUndo",
    "Action",
    "ActionIdentity",
    "ActionKind",
    "ActionProgress",
    "ActionType",
    "AlreadyClaimed",
    "Attempt",
    "AutoscalerUndo",
    "AutoscalingRestored",
    "CacheEntriesDiscarded",
    "CandidateResult",
    "CapacityRestored",
    "ChangeFound",
    "ChangeKind",
    "ChangeMade",
    "ChangeRefusal",
    "ChangeRefusalKind",
    "ChangeRefused",
    "ChangeStanding",
    "ChangeTool",
    "Circumstances",
    "ClaimAnswer",
    "Claimed",
    "ClaimedAction",
    "DeploymentRef",
    "DeploymentRestored",
    "DeploymentRollbackUndo",
    "DiscardCacheEntries",
    "FlagState",
    "FlagUndo",
    "HowItStands",
    "Leaves",
    "Made",
    "NotMade",
    "OnAFlag",
    "OnAService",
    "OnAServicesCard",
    "Outcome",
    "OutcomeUnknown",
    "PinAutoscaler",
    "PinToAccelerator",
    "Planned",
    "Platform",
    "PlatformChangeKind",
    "PlatformUndo",
    "PutBack",
    "ReadTool",
    "RECOMMENDED_RATHER_THAN_TAKEN",
    "Refusal",
    "ReplicaUndo",
    "RestartService",
    "RestartedService",
    "RevertFeatureFlag",
    "RollBackDeployment",
    "ScaleOut",
    "SubjectOpen",
    "TakenAction",
    "UndoDescriptor",
    "Undone",
    # Public because `ClaimedAction` names it in an annotation a consumer has
    # to be able to write, not because callers asked for it.
    "UnreadVerdict",
    "UnreadableAction",
    "Verdict",
    "WhatArgusDid",
    "WhatWasTried",
    "WhatWouldBeTried",
    "a_change_made_since",
    "a_lost_run",
    "a_refusal_saying_what_it_left",
    "an_action_not_said",
    "an_action_said",
    "an_exhausted_action",
    "an_incident_said_short",
    "an_unreachable_platform",
    "as_it_was_found",
    "as_the_platform_calls_it",
    "changes_something_persistent",
    "for_the_candidate",
    "how_it_stands",
    "leaves_something_to_put_back",
    "nobody_can_account_for",
    "parse_undo_descriptor",
    "said_of_its_sync",
    "the_actions_through",
    "the_identity_of",
    "the_identity_recorded",
    "the_kind",
    "the_tools_of",
    "to_the_card",
    "what_became_of",
    "what_the_action_does",
    "what_to_do",
    "what_was_done",
    "what_was_not_done",
    "what_was_tried",
    "whether_it_can_be_put_back",
    "whose_open_change",
    "whose_sync_is_stopped_for",
    "why_it_was_refused",
    "with_what_it_left"
]
