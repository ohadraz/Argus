"""What an earlier attempt on a candidate staked, as the record reads it back
for an attempt resumed after the worker that wrote it died.

Here rather than with the Mitigator that reads it, because the record builds it:
a type both parties name is a contract, and the record may not install the
Mitigator to say what it read."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from mitigation_contract.action import UnreadVerdict, Verdict
from mitigation_contract.planned import Planned
from mitigation_contract.taken_action import ActionProgress
from mitigation_contract.undo_descriptor import UndoDescriptor
from mitigation_contract.undone import Undone


class ClaimedAction(BaseModel):
    """What an earlier attempt on this candidate staked, and what came of it.

    Both, because the resumed attempt needs both and needs them to describe one
    attempt. Asked separately they were two reads of the same row, which is a
    round trip nobody needed and, worse, two answers that a write landing
    between them could draw from different moments.

    `outcome` is `None` where the claim exists and nothing was recorded against
    it: the worker holding it stopped between taking the action and saying what
    happened, which is the one case a resumed attempt cannot answer for itself.
    It is then `claimed_at` that matters - the moment the provider's log is asked
    about, since a change to the same flag before it belongs to whoever made
    the incident, and only one after it can be the attempt that stopped halfway.

    The verdict itself rather than the text of the column it was read from. The
    attempt branches on this, and a branch on a string is a branch that goes on
    compiling after somebody changes how a verdict is spelt.

    Which is why there is a third state rather than two. A row can carry an
    outcome spelled by a version that is gone, and it is neither a verdict an
    attempt can report nor the absence of one: reported, it reaches everything
    downstream that reads a verdict; read as absent, it sends the attempt to ask
    the provider whether a change it already has a verdict for ever landed.
    Carried as itself, the attempt stops on it and says what it could not read.

    `progress` is how far the attempt got, which is what a claim with no
    outcome is decided on: a change already told as made needs no provider to
    say so, and one nobody could account for stays that way.

    `action_id` is the claim's own id, which an attempt acting again under it
    marks its writes with - the same action, so the same mark.

    `planned` is the plan the claim was written with, which an attempt acting
    again under it acts on - the same action, so the same plan: the write
    compares the estate with what the claim recorded. `None` for a claim that
    planned nothing.

    `undo_descriptor`, `performed_at` and `put_back_because` are what the row
    says of a change it was told was made - what puts it back, and when it was
    made - and, where it got that far, why it is owed back. A resumed attempt
    watches or puts back the change from them, and `None` where the row says
    nothing of one. `put_back_because` is kept once the attempt settled, and is
    then how a verdict that did not help failed to: what the round that reads
    the attempt is told.

    `undone` is what putting the change back did, `None` where nothing was put back:
    an attempt resumed on a settled claim waits for a change restored to be in force.
    """

    action_id: str
    outcome: Verdict | UnreadVerdict | None
    claimed_at: datetime
    progress: ActionProgress = ActionProgress.CLAIMED
    planned: Planned[UndoDescriptor] | None = None
    undo_descriptor: UndoDescriptor | None = None
    performed_at: datetime | None = None
    put_back_because: str | None = None
    undone: Undone | None = None
