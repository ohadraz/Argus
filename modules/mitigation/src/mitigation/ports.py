"""What an attempt asks of the world beside its ledger, said as a type rather
than as an import.

Every collaborator `Attempts` is built with has its shape here or in
`attempt_ledger`: the take and the plan, the mark on every write made for a
claim, the candidate's own row, and what a resumed attempt reads of the estate
and carries on with. The real ones go in where the worker's root builds the
attempt, and a test puts in whatever answers the same call.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from core.replay import Replay
from core.still_wanted import StillWanted
from incident_events import Publisher, nobody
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
from mitigation.trying import ChangeMade, NobodyCanSay, PutBackOwed


class TakeAction(Protocol):
    # The admitted action is positional, so any callable naming it whatever it
    # likes is one - and an admission rather than an action, so nothing reaches
    # the write that `mitigation.autonomy.admit` did not build a proof for. A double
    # standing in for the agent is handed the real proof, since no other can be
    # made. The rest are keyword-only and defaulted: the incident and the
    # publisher are what the action narrates itself against, and `still_wanted`
    # is how the verification wait hears that somebody stopped the
    # walk. A caller with none of the three takes the same action, tells nobody,
    # and is stopped by nothing.
    #
    # `still_wanted` is the walk's question already bound to the incident: the
    # attempt is handed it bound, and the agent below asks without knowing which
    # incident it is asking about.
    #
    # `onset` rides here for the same reason, and carries the least of the four: a
    # minute the alert stated, which the wait needs because an incident whose own
    # minutes were never published is judged by whether readings come back rather
    # than by whether a level does. The agent cannot derive it - nothing else it is
    # handed says when the incident began - and `None`, which is every incident
    # whose onset was measured, leaves the judgement exactly as it was.
    #
    # `incident_began` is the minute the investigation dated the incident from,
    # which the recovery is dated after. Distinct from `onset` above, which only
    # an alert states and which answers a different question.
    #
    # `rule` is the alert rule that paged, for an alert about a series: the
    # action is judged by whether it stops firing. `None` leaves it to the
    # judgement it has without a rule - the levels, the readings returning, or
    # the action's own receipt - which is what a finding and an alert naming no
    # rule get.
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
    # for an action with nothing to plan. Not defaulted: an action taken on a
    # plan nobody chose would be compared against a state nothing wrote down.
    #
    # `acted_from` is when the claim was written - after the plan's read and
    # before the write, so the latest moment known to come before the write is
    # sent, on the attempt's own clock as the arrival and the deadlines are -
    # and is where the wait ends the minutes it asks whether the incident was
    # ever watched in. The agent cannot know it: the moment its write answers
    # can be a minute after the service acted, and the service restores its rows
    # from its own minute. Not defaulted either, for the same reason as the plan.
    #
    # `replay` is the incident's receipts, which every call the attempt makes
    # keeps one in (spec §4 principle 6). The walk binds the recorder and the
    # incident into it, because the agent below is bound once for the process
    # and knows neither. Required, here and on every port the attempt asks the
    # agent through, so a call that forgot it is a type error rather than a
    # call the log never hears of.
    def __call__(
        self,
        admitted: Admitted[Action],
        /,
        *,
        plan: Planned[Any] | None,
        acted_from: datetime,
        still_wanted: StillWanted = ...,
        incident_id: str | None = None,
        publisher: Publisher = nobody,
        onset: datetime | None = None,
        incident_began: str | None = None,
        rule: str | None = None,
        change_made: ChangeMade = ...,
        put_back_owed: PutBackOwed = ...,
        replay: Replay
    ) -> Outcome: ...


class PlanAction(Protocol):
    """The change an action will make, worked out by the write tier before the
    action is claimed - or the outcome the attempt comes to where the tier
    refused to work it out, or `None` for an action with nothing to plan.

    Positional-only: the action is the whole question. The writes it is asked
    through are bound where the attempt is assembled; the incident's receipts,
    which the plan's read keeps one in, are handed in by the attempt, as
    `TakeAction`'s are.
    """

    def __call__(self,
                 action: Action,
                 /,
                 *,
                 replay: Replay) -> Planned[Any] | Outcome | None: ...


# Makes the action named, by its claim's id, the one every change made inside the
# block is for - so the write tier marks each with it. `Holding.acting_for`.
type ActingFor = Callable[[str], AbstractContextManager[None]]


class RecordOutcome(Protocol):
    """Keeps on the candidate's own row what its attempt found out: tested, with
    the verdict, or passed over untested, with why."""

    def __call__(self, hypothesis_id: str, *, tested: bool, result: str) -> None: ...


class WhetherItWasMade(Protocol):
    """Whether a claim's change on its plan was made, for an attempt resumed
    after the worker that claimed it died - the write's own rule, with the write
    left out (`mitigation.whether_it_was_made`).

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
                 change_made: ChangeMade = ...,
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
    watch refutes it (`mitigation.watch_what_was_performed`) - `TakeAction` from
    the moment its write landed, for a change an earlier worker made.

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
                 still_wanted: StillWanted = ...,
                 incident_id: str | None = None,
                 publisher: Publisher = nobody,
                 onset: datetime | None = None,
                 incident_began: str | None = None,
                 rule: str | None = None,
                 put_back_owed: PutBackOwed = ...,
                 replay: Replay) -> Outcome: ...


class SettleTheRefutation(Protocol):
    """Puts back a change the watch refuted, and says what came of it
    (`mitigation.settle_the_refutation`) - for a change an earlier worker's
    watch refuted and owed back."""

    def __call__(self,
                 action_type: ActionType,
                 performed: Performed,
                 because: str,
                 /,
                 *,
                 still_wanted: StillWanted = ...,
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
