"""What an attempt asks of the world beside its ledger, said as a type rather
than as an import.

Every collaborator `Attempts` is built with has its shape here or in
`attempt_ledger`: the take and the plan, the mark on every write made for a
claim, and what a resumed attempt reads of the estate and carries on with. The
real ones go in where the worker's root builds the attempt, and a test puts in
whatever answers the same call.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from core.replay import Replay
from core.still_wanted import StillWanted
from mitigation_contract import (
    Action,
    ActionType,
    ChangeFound,
    Made,
    NotMade,
    Outcome,
    Planned,
    UndoDescriptor,
)

from mitigation.autonomy import Admitted
from mitigation.kinds import Performed
from mitigation.trying import ChangeMade, IncidentWaitedOn, NobodyCanSay, PutBackOwed


class TakeAction(Protocol):
    # The admitted action is positional, so any callable naming it whatever it
    # likes is one - and an admission rather than an action, so nothing reaches
    # the write that `mitigation.autonomy.admit` did not build a proof for. A double
    # standing in for the agent is handed the real proof, since no other can be
    # made. The rest are keyword-only, and none is defaulted, here and on every
    # port the attempt asks the agent through: what a port defaults is what a
    # caller can leave out with nothing saying so.
    #
    # `waiting_on` is what the verification wait knows of the incident, whose
    # `None`s are the incident's own (`IncidentWaitedOn`). The agent cannot
    # derive any of it, being built once for the process.
    #
    # `change_made` is told the moment the change is made, before the wait,
    # with what would put it back - the attempt binds the row it claimed into
    # it, so a worker that dies during the wait leaves the change on record.
    #
    # `put_back_owed` is told once the wait has refuted a change that left
    # something to put back, with what the wait found, before the put-back -
    # the attempt binds the same row into it, so a worker that dies putting the
    # change back leaves it owed back on record.
    #
    # `plan` is the change `PlanAction` worked out and the claim carries, `None`
    # for an action with nothing to plan. An action taken on a plan nobody chose
    # would be compared against a state nothing wrote down.
    #
    # `acted_from` is when the claim was written - after the plan's read and
    # before the write, so the latest moment known to come before the write is
    # sent, on the attempt's own clock as the arrival and the deadlines are -
    # and is where the wait ends the minutes it asks whether the incident was
    # ever watched in. The agent cannot know it: the moment its write answers
    # can be a minute after the service acted, and the service restores its rows
    # from its own minute.
    #
    # `replay` is the incident's receipts, which every call the attempt makes
    # keeps one in (spec §4 principle 6). The walk binds the recorder and the
    # incident into it, because the agent below is built once for the process
    # and knows neither.
    def __call__(
        self,
        admitted: Admitted[Action],
        /,
        *,
        plan: Planned[Any] | None,
        acted_from: datetime,
        waiting_on: IncidentWaitedOn,
        change_made: ChangeMade,
        put_back_owed: PutBackOwed,
        replay: Replay
    ) -> Outcome: ...


class PlanAction(Protocol):
    """The change an action will make, worked out by the write tier before the
    action is claimed - or the outcome the attempt comes to where the tier
    refused to work it out, or `None` for an action with nothing to plan.

    Positional-only: the action is the whole question. The writes it is asked
    through are the Mitigator's own; the incident's receipts, which the plan's
    read keeps one in, are handed in by the attempt, as `TakeAction`'s are.
    """

    def __call__(self,
                 action: Action,
                 /,
                 *,
                 replay: Replay) -> Planned[Any] | Outcome | None: ...


# Makes the action named, by its claim's id, the one every change made inside the
# block is for - so the write tier marks each with it. `Holding.acting_for`.
type ActingFor = Callable[[str], AbstractContextManager[None]]


class WhetherItWasMade(Protocol):
    """Whether a claim's change on its plan was made, for an attempt resumed
    after the worker that claimed it died - the write's own rule, with the write
    left out (`Mitigator.whether_it_was_made`).

    Made, with when; not made, with what of the claim's is out there all the
    same; somebody's change since, answered as the outcome the live write's
    refusal comes to; or nobody can say. A change the refusal says landed is
    told to `change_made`, as the live write tells it. `replay` is the
    incident's receipts, as `TakeAction`'s.
    """

    def __call__(self,
                 action: Action,
                 planned: Planned[Any],
                 /,
                 *,
                 change_made: ChangeMade,
                 replay: Replay
                 ) -> Made[Any] | NotMade[Any] | Outcome | NobodyCanSay: ...


class StillArgusS(Protocol):
    """Whether a change Argus made, from the plan its claim carries, is still as
    Argus left it - asked by an attempt resumed after the worker that made it
    died, before it watches it. A read.

    The plan is `None` for a claim that kept none. Every kind but a flag asks
    of the change alone, and so asks all the same; a flag's history is read
    from the plan's own read, so a flag with no plan is a question nobody can
    answer. `replay` is the incident's receipts, as `TakeAction`'s.
    """

    def __call__(self,
                 planned: Planned[Any] | None,
                 descriptor: UndoDescriptor,
                 /,
                 *,
                 replay: Replay) -> ChangeFound: ...


class WatchWhatWasPerformed(Protocol):
    """Watches a change already made, judges it, and puts it back where the
    watch refutes it (`Mitigator.watch`) - `TakeAction` from the moment its write
    landed, for a change an earlier worker made.

    Keyword-only after the change, for `TakeAction`'s reasons. `acted_from` is
    `TakeAction`'s too: when the earlier worker's claim was written, never when
    this attempt begins watching, which is minutes after the write was sent.
    """

    def __call__(self,
                 action: Action,
                 performed: Performed,
                 /,
                 *,
                 acted_from: datetime,
                 waiting_on: IncidentWaitedOn,
                 put_back_owed: PutBackOwed,
                 replay: Replay) -> Outcome: ...


class SettleTheRefutation(Protocol):
    """Puts back a change the watch refuted, and says what came of it
    (`Mitigator.settle`) - for a change an earlier worker's watch refuted and
    owed back."""

    def __call__(self,
                 action_type: ActionType,
                 performed: Performed,
                 because: str,
                 /,
                 *,
                 still_wanted: StillWanted,
                 replay: Replay) -> Outcome: ...


@dataclass(frozen=True)
class Resuming:
    """What an attempt resumed after its worker died reads of the estate and
    carries on with, in one value: whether a claim's change was made, whether a
    change made is still Argus's, and the watch and the put-back from where an
    earlier worker stopped. What it reads and writes of its own rows is the
    ledger's.

    `metrics_window` is how far back the metrics are kept: a change is watched
    against the service as it was before the incident, and an incident that
    began further back than that has no such minutes left to be judged by.
    """

    whether_it_was_made: WhetherItWasMade
    still_argus_s: StillArgusS
    watch: WatchWhatWasPerformed
    settle: SettleTheRefutation
    metrics_window: timedelta
