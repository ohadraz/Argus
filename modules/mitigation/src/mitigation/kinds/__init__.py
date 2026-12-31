"""Each kind of action Argus takes, and each kind of change it puts back (spec
§7.3, §13).

One class per kind, holding everything that differs between kinds: the words for
the write that performs it, the words for it where nothing was done, what the
wait has to see before the change is in force, and - for a kind that leaves
something behind - its row (`mitigation_contract.ChangeKind`), what its plan is
asked for with, and the words for putting it back. The calls themselves do not
differ, so they are written once: every kind with a row plans, makes and asks
after its change through that row, and those that change the deployment
platform are put back by one method. The waiting and the judging are not here
either: `watching` asks every kind the same question of the same numbers by the
same rule.

Putting a change back is here rather than beside the walk for the reason it
was once a module of its own. One change, one answer, and nothing about who
asked. A refuted action puts back the change it made; a withdrawn incident puts
back every change it made. Both want the same conditional write and neither
wants the other's sequencing, so the capability lives here on its own and the
coordination lives with whoever holds the records.

What every kind answers is `kind`. The kinds are by the platform they act on:
`flag_provider`, `deployment_platform` and `cache_store`. `choosing` finds the kind of an
action or of a recorded change.
"""

from __future__ import annotations

from mitigation.kinds.cache_store import DiscardCacheEntriesKind
from mitigation.kinds.choosing import (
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
from mitigation.kinds.deployment_platform import (
    PinAutoscalerKind,
    PinToAcceleratorKind,
    RestartServiceKind,
    RollBackDeploymentKind,
    ScaleOutKind,
)
from mitigation.kinds.flag_provider import RevertFeatureFlagKind
from mitigation.kinds.kind import ActionKind, KindOf, Performed, UndoableKind, UndoingKindOf

__all__ = [
    "ActionKind",
    "DiscardCacheEntriesKind",
    "KindOf",
    "Performed",
    "PinAutoscalerKind",
    "PinToAcceleratorKind",
    "RestartServiceKind",
    "RevertFeatureFlagKind",
    "RollBackDeploymentKind",
    "ScaleOutKind",
    "UndoableKind",
    "UndoingKindOf",
    "arrival_of",
    "kind_of",
    "kind_of_where_a_flag_takes",
    "kind_planning",
    "kind_undoing",
    "performed_as_recorded",
    "put_back_arrival_of",
    "still_argus_s",
    "undo_change",
    "undoing_kind_where_a_flag_takes"
]
