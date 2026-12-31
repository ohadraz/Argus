from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any, Literal, assert_never

from core.stored import NotRecorded, known
from pydantic import BaseModel, Field, TypeAdapter

from mitigation_contract.named_service import KEPT_UNDER_ITS_KEY, TheService


class FlagUndo(BaseModel):
    """The record of one change, in the shape that puts it back (spec §7.3, §13).

    Here rather than in `mitigation` for the reason `Action` is here: it
    crosses every boundary the change itself does. The write tier returns one,
    the Orchestrator's gate requires one before anything mutating is called, the
    `action` table stores it, and a withdrawal reads it back hours later to undo
    what the walk left behind.

    Modelled rather than carried as the tool's raw JSON because of that
    distance. Read out of a `dict` by hand, a descriptor that never recorded its
    flag surfaces as a `KeyError` inside the undo - the last thing an incident
    does, and the one moment where nothing can be done about it. The fields it
    cannot work without are required here, where the descriptor is built and a
    caller still has somewhere to go.

    `was_enabled` is the state that existed *before* the change, which is what
    restores it - not the state the flag was set to. There is no default: the
    two directions are equally real, and a guess would clear a flag that was on
    before Argus touched it while calling itself a restore.

    `written_at` is the provider's own time for the write, and absent is a
    meaning rather than a gap. An action chosen but not yet taken has nothing to
    date, and a provider that accepted a change without saying when leaves the
    same hole. Both reach an undo that has an answer for them - it reports the
    state could not be established - which it can only give if the record admits
    the moment is missing.
    """

    # What kind of change this puts back, in Argus's own vocabulary - and the
    # whole of what says so. No tool name beside it, though one tool performs
    # it today: the tool name is the write tier's MCP wire word, nothing reads
    # it off a record, and storing it would re-type every row already written
    # the day a tool is renamed - and would promise one tool per kind of change
    # for ever, in both directions. Which tools a kind is asked through is the
    # table's to say (`changes`), which is code and stored nowhere. A row stored
    # with one still reads: the key is ignored.
    kind: Literal["feature-flag"] = "feature-flag"
    flag: str
    # Whose flag it is, by the name the service's alerts call it: with several
    # services, what the provider finds the flag by. Absent from a change recorded
    # before it was, whose flag is where every flag was then. Defaulted, because a
    # walk's saved state holds one and no step brings a saved state up.
    service: str | None = None
    was_enabled: bool
    # The provider environment the change was made in, as the provider's answer
    # to the write named it. Absent where the descriptor was not taken from that
    # answer - a plan, or a change answered as made or found in the history.
    environment: str | None = None
    written_at: datetime | None = None


class DeploymentRef(BaseModel):
    """One deployment the platform recorded, as a change names it: the
    platform's own name for it, and the source revision it applied.

    `id` is opaque to everything but the adapter of the platform that minted
    it - a numbered history entry on one platform, a release revision or a task
    definition's address on another - and is what a rollback is addressed to. A
    string, because only some platforms number their deployments. A revision
    alone does not name a deployment: one commit is deployed from different
    sources, paths or values, and a source edited at the same commit is a new
    deployment of it.

    `revision` is the commit that deployment applied, which is what a person
    reading the record can look up. Both, because they answer different
    questions, and together so neither is ever recorded without the other.
    """

    id: str
    revision: str


class DeploymentRollbackUndo(BaseModel):
    """The record of a deployment rolled back, in the shape that puts it back.

    Two pieces of prior state rather than one, and that is the whole of what
    makes this descriptor different from the flag's. Rolling a deployment back
    requires suspending the platform's own reconciliation first - it refuses
    otherwise, and would re-apply the revision being rolled away from at the
    next pass - so the action changed two things and an undo that restored
    only the revision would leave the deployment silently receiving nothing
    anybody ships to it.

    `was_on` is the deployment the rollback found running, which is what a
    withdrawal returns to.

    `was_reconciling_itself` is the setting as it was found, never a default.
    An application somebody had already stopped reconciling must be left
    stopped - putting it back to "on" because that is the usual arrangement
    would be Argus turning on a thing it did not turn off.

    `rolled_back_to` is the deployment the rollback returns to, chosen when the
    rollback is planned and never again: the write it is handed to returns to
    the one the claim recorded rather than one worked out from a history that
    may have moved since, and a withdrawal asks the platform whether the newest
    deployment is still Argus's return to it.

    `deployed_as` is what the platform calls the service, where that is not the
    service's own name: whoever is sent to the platform by hand has to be told the
    name it knows. `None` says the two are the same. Not recorded, of a change from
    before this was kept: nobody wrote down whether they are, and it is spoken of by
    the service's own name.
    """

    model_config = KEPT_UNDER_ITS_KEY

    kind: Literal["deployment-revision"] = "deployment-revision"
    service: TheService
    deployed_as: str | None | NotRecorded
    was_on: DeploymentRef
    was_reconciling_itself: bool
    rolled_back_to: DeploymentRef
    written_at: datetime | None = None


class ReplicaUndo(BaseModel):
    """The record of a deployment made larger, in the shape that puts it back.

    Two pieces of prior state, for the reason `DeploymentRollbackUndo` has two: the
    platform sets the replica count back to the repository's at its next pass.

    `was_replicas` is the count that was running, read from the platform's live
    resource rather than from the repository. The two are the same number until
    somebody scales and different afterwards, and it is the running one a
    withdrawal has to put back.

    `was_reconciling_itself` is the setting as it was found, never a default, as
    `DeploymentRollbackUndo`'s is.

    `replicas_asked_for` is the count this scale-out asked for, which a
    withdrawal compares with the live count to find out whether anybody has
    changed it since Argus wrote: still this, and the scale-out is still Argus's
    to put back. Not recorded only on a row from before it was kept, which the
    put-back answers as not established rather than guessing whose the count
    now is.

    `deployed_as` is as `DeploymentRollbackUndo` has it.
    """

    model_config = KEPT_UNDER_ITS_KEY

    kind: Literal["replica-count"] = "replica-count"
    service: TheService
    deployed_as: str | None | NotRecorded
    was_replicas: int
    was_reconciling_itself: bool
    replicas_asked_for: int | NotRecorded
    written_at: datetime | None = None


class AutoscalerUndo(BaseModel):
    """The record of an autoscaler held still, in the shape that lets it move again.

    Two pieces of prior state, for the reason `DeploymentRollbackUndo` has two: the
    platform re-applies the autoscaler's manifest at its next pass, floor included.

    `was_min_replicas` is the floor the controller had, read from the platform's
    live resource rather than from the repository. The two are the same number
    until somebody pins and different afterwards, and it is the running one a
    withdrawal has to put back.

    `was_reconciling_itself` is the setting as it was found, never a default, as
    `DeploymentRollbackUndo`'s is.

    A descriptor of its own rather than `ReplicaUndo` reused, because the field is
    a different claim. A replica count put back and an autoscaler's floor put back
    are not the same fact: one is how large the deployment is, the other is how
    small it is allowed to become, and a reader of `was_replicas` on a pin would be
    told something nobody established. The two actions also undo in the same estate
    at the same time, so a single descriptor would leave a withdrawal unable to say
    which of them it was putting back.

    `min_replicas_asked_for` is the floor this pin actually asked for, which is not
    derivable from anything else recorded. The tier raises the floor to whichever
    is smaller of the autoscaler's declared ceiling and the most replicas Argus may
    ask for, so a reader reconstructing the destination from the ceiling is wrong
    exactly when Argus's own cap was the binding one - and that is the case nobody
    would notice, because the ceiling is a plausible number that happens to be
    somebody else's.

    Recorded here rather than left to the sentence the action reported, because the
    two readers need it at different times. The sentence is read once, by whoever is
    watching; this is read hours later by a withdrawal, which can compare it against
    the floor in force to find out whether anybody has been in the estate since
    Argus wrote. Both floors together are also what makes the record a transition
    rather than half of one.

    `deployed_as` is as `DeploymentRollbackUndo` has it.
    """

    model_config = KEPT_UNDER_ITS_KEY

    kind: Literal["autoscaler-floor"] = "autoscaler-floor"
    service: TheService
    deployed_as: str | None | NotRecorded
    was_min_replicas: int
    min_replicas_asked_for: int
    was_reconciling_itself: bool
    written_at: datetime | None = None


class AcceleratorPinUndo(BaseModel):
    """The record of a deployment held to one card, in the shape that lets it go.

    Two pieces of prior state, for the reason `DeploymentRollbackUndo` has two: the
    platform re-applies the declared pod template at its next pass, selector included.

    `was_pinned_to` is the card the live deployment was already held to, or
    `None` where it was held to none - and it is required, with no default.
    "There was no selector" and "nobody wrote down what there was" are different
    facts, and an undo that read the second as the first would strip a pin
    somebody else had set.

    `pinned_to` is the card this pin asked for, which is what lets a withdrawal
    hours later find out whether anybody has moved the deployment since Argus
    did.

    `deployed_as` is as `DeploymentRollbackUndo` has it.
    """

    model_config = KEPT_UNDER_ITS_KEY

    kind: Literal["accelerator-pin"] = "accelerator-pin"
    service: TheService
    deployed_as: str | None | NotRecorded
    was_pinned_to: str | None
    pinned_to: str
    was_reconciling_itself: bool
    written_at: datetime | None = None


# Five members, and the tag is what chooses between them. Everything that
# matches on `kind` carries a branch for each, which is what this was a tagged
# union for while it still had only one.
type UndoDescriptor = Annotated[
    FlagUndo | DeploymentRollbackUndo | ReplicaUndo | AutoscalerUndo
    | AcceleratorPinUndo,
    Field(discriminator="kind")
]

# The four of them that put back a change to the deployment platform: each made of
# the kind's own change and the platform's reconciliation suspended for it, and put
# back by one tool, where a flag is put back by being planned and set again. Listed
# beside the union rather than used in it, since an alias inside a tagged union
# changes the schema the write tier's tools declare. A record this one forgets is a
# type error at its row in `changes`.
type PlatformUndo = DeploymentRollbackUndo | ReplicaUndo | AutoscalerUndo | AcceleratorPinUndo

_descriptors = TypeAdapter[UndoDescriptor](UndoDescriptor)


def whose_sync_is_stopped_for(change: UndoDescriptor | None) -> str | None:
    """What the platform calls the service whose reconciliation making `change` stops -
    the name to turn it back on by - and `None` for one nobody had reconciling, and for a
    flag, which has none."""
    match change:
        case (DeploymentRollbackUndo() | ReplicaUndo() | AutoscalerUndo()
              | AcceleratorPinUndo()):
            return ((known(change.deployed_as) or change.service)
                    if change.was_reconciling_itself else None)
        case FlagUndo() | None:
            return None
        case _:
            assert_never(change)


def as_the_platform_calls_it(change: UndoDescriptor | None) -> str:
    """What follows the words for the sync `change` stops, where the platform calls its
    service something else: that name, since whoever turns the sync back on looks for it
    there - and nothing where the two are one name, or no sync was stopped."""
    whose = whose_sync_is_stopped_for(change)

    if whose is None or change is None or whose == change.service:
        return ""

    return f" (of [{whose}], as the platform calls it)"


def said_of_its_sync(change: UndoDescriptor | None) -> str:
    """What follows the words for a `change` that may still stand: that the sync
    stopped to make it may be suspended still - nothing, where none was stopped.

    Said wherever nobody can say, because whoever puts the change alone back by
    hand sees it fixed, and nothing shipped afterwards arrives."""
    if whose_sync_is_stopped_for(change) is None:
        return ""

    return f", and its automated sync{as_the_platform_calls_it(change)} may still be suspended"


def parse_undo_descriptor(stored: Mapping[str, Any]) -> UndoDescriptor:
    """One descriptor, read back out of the JSONB column or off the wire.

    Here rather than at each reader for the reason `parse_event` is: the union
    decides which member a stored object is, and a caller that reached for a
    member directly would be deciding that for itself - correctly today, and
    silently wrongly the first time a second kind of change is stored.
    """
    return _descriptors.validate_python(stored)
