"""What a node asks of the world, said as a type rather than as an import.

Every collaborator a node takes as a default-argument parameter has its shape
here. The node then names a `Protocol`, not a function: the real thing goes in
where the graph is assembled, and a test puts in whatever answers the same
call.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from core.models import (
    Alert,
    ChangeEvent,
    ClaimedFix,
    ClaimFix,
    EstablishedOnset,
    Findings,
    FixClaimed,
    FlagHistory,
    Hypothesis,
    IncidentStatus,
    Leads,
    ProposedFix,
    Reading,
    ServiceDependency,
    ThreadMessage,
)

# `records_nothing` is aliased because `events` and `replay` each call their
# no-op sink `nobody`, correctly and for the same reason - and this module
# holds both.
from core.replay import Recorder, Replay
from core.replay import nobody as records_nothing
from core.still_wanted import StillWanted
from incident_events import IncidentEvent, Publisher, nobody
from incident_memory.records import RememberedIncident
from mitigation import (
    Action,
    ChangeMade,
    NobodyCanSay,
    Outcome,
    Performed,
    PutBackOwed,
    Verdict,
)
from mitigation.autonomy import Admitted
from mitigation_contract import (
    ActionProgress,
    ActionType,
    Attempt,
    ChangeFound,
    ClaimAnswer,
    Made,
    NotMade,
    Planned,
    Refusal,
    TakenAction,
    UndoDescriptor,
    Undone,
    UnreadVerdict,
    WhatArgusDid,
)
from postmortem_contract import ExecutiveSynopsisDocument, PostmortemDocument
from pydantic import BaseModel


class Investigate(Protocol):
    def __call__(
        self,
        alert: Alert,
        incident_id: str,
        # Keyword-only, because the real `investigate` carries its retrieval
        # seams between these and `incident_id`. A protocol that allowed them
        # positionally would be describing a call nothing can make.
        *,
        already_read: Sequence[Reading] | None = None,
        already_refuted: Sequence[Attempt] | None = None,
        publisher: Publisher = nobody,
        recorder: Recorder = records_nothing,
        still_wanted: StillWanted = ...,
        leads: Leads = ...,
        established_onset: EstablishedOnset | None = None,
        earlier_candidates: int = 0
    ) -> Findings: ...


class LeadsOf(Protocol):
    """What people have told an incident in its thread, as leads, in the order
    they wrote them - each with whatever an investigation last made of it.

    Takes the incident where the agent's own `Leads` takes nothing: the agent
    asks without knowing which incident it is working on, so the node binds
    it, as it binds `still_wanted`.
    """

    # Positional-only: the incident is the whole question.
    def __call__(self, incident_id: str, /) -> list[ThreadMessage]: ...


class RecordWeighing(Protocol):
    """Keeps what the Investigator made of a lead on the lead itself, and says
    so to the person who wrote it.

    Takes the lead carrying its weighing, which is how the findings hand it
    back. A lead carrying none is refused: there is nothing to keep, and a
    line saying it was weighed would tell its writer something nobody
    concluded.
    """

    # Positional-only: the lead is the whole of it.
    def __call__(self, lead: ThreadMessage, /) -> None: ...


class RecordHypothesis(Protocol):
    # Positional-only: the hypothesis is all this is called with, so any
    # single-argument callable is one, whatever it named its parameter.
    def __call__(self, hypothesis: Hypothesis, /) -> None: ...


class RecordOutcome(Protocol):
    def __call__(self, hypothesis_id: str, *, tested: bool, result: str) -> None: ...


class FetchFlagChanges(Protocol):
    """The provider's own history of who moved which flag, and when.

    Takes the onset the alert stated, which is `None` for almost every incident
    there is. The deployment's lookback settles how wide the window is; what
    this decides is where it ends. Ending it at the present asks what somebody
    just changed - right about an incident happening now, and wrong about one a
    scheduled check found long afterwards, where the flag moved before anything
    a window ending now can reach.

    Keyword-only, because the binding that supplies it is a `partial` over the
    deployment's settings and the write tier's flag history: a positional
    argument would land on the parameter after those two, which is the clock.

    `replay` is the incident's receipts, which the tier's call files under
    (spec §4 principle 6). Required, so a walk that forgets to hand them is a
    type error rather than a read the log never hears of.
    """

    def __call__(self, *, onset: datetime | None, replay: Replay) -> FlagHistory: ...


class FetchDeployments(Protocol):
    """The platform's own history of what was deployed to a service, and when.

    The flag history's question asked of the other change a service has, over
    the same window and ending at the same place. Takes the service where that
    one takes nothing, because a deployment belongs to an application and the
    platform is asked about one.

    Keyword-only for the flag history's reason: the binding is a `partial` over
    Mitigation's settings and the read tier's deploy history. `replay` is
    required for the flag history's reason too.
    """

    def __call__(self,
                 *,
                 service: str,
                 onset: datetime | None,
                 replay: Replay) -> list[ChangeEvent]: ...


class FetchDependencies(Protocol):
    """The register, asked what one service calls and whose each one is.

    Takes the service, where `FetchFlagChanges` takes nothing: a flag history is
    a stretch of time the deployment's own lookback settles, and a register is
    asked about a particular service - here, the one that was paged.

    The same channel the Investigator is handed, bound once by the process that
    holds the connection. One register read two ways would be two registers as
    far as an incident is concerned: the model would defend touching a service
    the gate had never heard of.

    The read tier's call itself, which is why it takes no receipts: whoever
    asks keeps the receipt around it, as the Investigator's dispatcher and the
    investigating node each do.
    """

    # Positional-only: the service is the whole question.
    def __call__(self, service: str, /) -> list[ServiceDependency]: ...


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
    # `still_wanted` is the same question as `incident_record`' `IsStillWanted`,
    # already bound to an incident. The walk holds both names because the walk is
    # what binds them: `mitigating` partials the incident id in before it calls
    # the agent, and the agent below asks without knowing which incident it is
    # asking about. The arity is the whole difference - neither is the other
    # spelt wrong.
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
    # with what would put it back - the walk binds the row it claimed into it,
    # so a worker that dies during the wait leaves the change on record.
    #
    # `put_back_owed` is told once the wait has refuted a change that left
    # something to put back, with what the wait found, before the put-back -
    # the walk binds the same row into it, so a worker that dies putting the
    # change back leaves it owed back on record.
    #
    # `plan` is the change `PlanAction` worked out and the claim carries, `None`
    # for an action with nothing to plan. Not defaulted: an action taken on a
    # plan nobody chose would be compared against a state nothing wrote down.
    #
    # `acted_from` is when the claim was written - after the plan's read and
    # before the write, so the latest moment known to come before the write is
    # sent, on the walk's own clock as the arrival and the deadlines are - and is
    # where the wait ends the minutes it asks whether the incident was ever
    # watched in. The agent cannot know it: the moment its write answers can be a
    # minute after the service acted, and the service restores its rows from its
    # own minute. Not defaulted either, for the same reason as the plan.
    #
    # `replay` is the incident's receipts, which every call the attempt makes
    # keeps one in (spec §4 principle 6). The walk binds the recorder and the
    # incident into it, because the agent below is bound once for the process
    # and knows neither. Required, here and on every port the walk asks the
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
    through are bound where the walk is assembled; the incident's receipts,
    which the plan's read keeps one in, are handed in by the walk, as
    `TakeAction`'s are.
    """

    def __call__(self,
                 action: Action,
                 /,
                 *,
                 replay: Replay) -> Planned[Any] | Outcome | None: ...


class RecordAction(Protocol):
    """Claims the right to act on one candidate, before anything is done.

    Answers `Claimed`, with the claim's id, where this walk is the one that
    took the action - what its writes are marked with. `AlreadyClaimed` means
    an earlier attempt already claimed it - which a walk only ever sees when it
    has been resumed inside this node, since the claim is written before the
    action and outlives the worker that wrote it. `SubjectOpen` means another
    change to the same subject may still stand - another incident's, or this
    one's own from an earlier candidate - and nothing was claimed.
    """

    def __call__(
        self,
        incident_id: str,
        hypothesis_id: str,
        # The tag, not a string. Every caller already holds one - the action it
        # is about to take - so the wider type buys nothing except the ability
        # to claim a row for a kind of action no renderer has words for.
        action_type: ActionType,
        # What the action changes, named while the walk is still holding it.
        # Everything that reads an incident back asks this of the row - the
        # write-up says what was done, and long-term memory keeps which actions
        # were taken and what each attempt was worth, reading the kind above
        # and the subject here as one identity - and neither can recover it
        # from anywhere else.
        subject: str | None,
        # When the claim is written, on the walk's clock rather than the
        # database's - the one a replay's simulated clock moves. Not when the
        # action was taken: that is its announcement's.
        at: datetime,
        *,
        # The change the claim is taken to make, worked out before it, and when
        # the platform said what it was worked out from - `None` for an action
        # with nothing to plan, or a plan the tier refused. Written with the
        # claim and by nothing after.
        planned: Planned[Any] | None = None
    ) -> ClaimAnswer: ...


# Makes the action named, by its claim's id, the one every change made inside the
# block is for - so the write tier marks each with it. `Holding.acting_for`.
type ActingFor = Callable[[str], AbstractContextManager[None]]


class CompleteAction(Protocol):
    """Records what came of an action already claimed, and says so.

    `narrating` for the reason `TransitionIncident` has one: the verdict and
    the line reporting it are one fact, and two writes of one fact can end up
    disagreeing about it.

    `left_behind_known` is whether the descriptor is the whole of what the
    attempt left behind, and has no default for the reason `Outcome`'s has
    none. `undone` is what the attempt's own putting back did, `None` where it
    attempted none, and `reconciliation_put_back` whether that left the
    reconciliation Argus suspended as Argus found it - `None` where nobody
    answered.
    """

    def __call__(
        self,
        incident_id: str,
        hypothesis_id: str,
        outcome: Verdict,
        undo_descriptor: UndoDescriptor | None,
        narrating: IncidentEvent,
        *,
        performed: bool = True,
        left_behind_known: bool,
        undone: Undone | None = None,
        reconciliation_put_back: bool | None = None
    ) -> None: ...


class AdvanceAction(Protocol):
    """Moves a claimed action on to what has since been learnt about it.

    Two moments write it: the change being made, before the wait, with what
    would put it back and when the walk recorded it, on its own clock; and a
    resumed walk's answer about a dead worker's claim, which has no moment to
    give. Only a claim moves - a completed row, or one nobody can account for,
    is left saying what it says.
    """

    def __call__(
        self,
        incident_id: str,
        hypothesis_id: str,
        to: ActionProgress,
        undo_descriptor: UndoDescriptor | None,
        performed_at: datetime | None = None
    ) -> None: ...


class OweAPutBack(Protocol):
    """Records a change the wait refuted as owed back, with what the wait
    found, before the put-back is attempted.

    Only a change made and not yet completed moves: a worker that dies putting
    it back leaves a claim saying the change is owed back and why.
    """

    def __call__(self, incident_id: str, hypothesis_id: str, because: str) -> None: ...


class Admit(Protocol):
    """Whether Argus may take this action unasked, and aimed where it is
    (spec §13): the action admitted, or the refusal saying which of the two
    questions it failed.

    The real answer is `mitigation.autonomy.admit`, the policy the gate applies; the
    gate names the question as a type so that it is asked of something a test
    can replace with an answer of no. Only of no: a stand-in cannot build an
    `Admitted`, so replacing this can narrow what Argus does and never widen it.
    """

    def __call__(self,
                 action: Action,
                 /,
                 *,
                 alerting_service: str,
                 dependencies: Sequence[ServiceDependency]) -> Admitted[Action] | Refusal: ...


class WhetherItWasMade(Protocol):
    """Whether a claim's change on its plan was made, for a walk resumed after
    the worker that claimed it died - the write's own rule, with the write left
    out (`mitigation.whether_it_was_made`).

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
    Argus left it - asked by a walk resumed after the worker that made it died,
    before it watches it. A read.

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
    this walk begins watching, which is minutes after the write was sent.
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


class PlanTheClaim(Protocol):
    """Writes onto a claim written with no plan the plan a resumed walk takes its
    action on, before the write - the plan lives on the claim, and the write
    compares with it. Only onto a claim still carrying none."""

    def __call__(self, incident_id: str, hypothesis_id: str, planned: Planned[Any]) -> None: ...


class ActionAnnounced(Protocol):
    """Whether the account already holds the line saying an action was taken
    for this candidate of this incident - the claim's own key."""

    def __call__(self, incident_id: str, hypothesis_id: str, /) -> bool: ...


@dataclass(frozen=True)
class Resuming:
    """What a walk resumed inside the mitigation node reads of the estate and
    carries on with, in one value: whether a claim's change was made, whether
    a change made is still Argus's, the watch and the put-back from where an
    earlier worker stopped, whether its line is already on file, and the plan
    a claim written with none is taken on.

    `metrics_window` is how far back the metrics are kept: a change is watched
    against the service as it was before the incident, and an incident that
    began further back than that has no such minutes left to be judged by.
    """

    whether_it_was_made: WhetherItWasMade
    still_argus_s: StillArgusS
    watch: WatchWhatWasPerformed
    settle: SettleTheRefutation
    announced: ActionAnnounced
    plan_the_claim: PlanTheClaim
    metrics_window: timedelta


class ClaimedAction(BaseModel):
    """What an earlier attempt on this candidate staked, and what came of it.

    Both, because the resuming walk needs both and needs them to describe one
    attempt. Asked separately they were two reads of the same row, which is a
    round trip nobody needed and, worse, two answers that a write landing
    between them could draw from different moments.

    `outcome` is `None` where the claim exists and nothing was recorded against
    it: the worker holding it stopped between taking the action and saying what
    happened, which is the one case this walk cannot answer for itself. It is
    then `claimed_at` that matters - the moment the provider's log is asked
    about, since a change to the same flag before it belongs to whoever made
    the incident, and only one after it can be the attempt that stopped halfway.

    The verdict itself rather than the text of the column it was read from. The
    walk branches on this, and a branch on a string is a branch that goes on
    compiling after somebody changes how a verdict is spelt.

    Which is why there is a third state rather than two. A row can carry an
    outcome spelled by a version that is gone, and it is neither a verdict this
    walk can report nor the absence of one: reported, it reaches everything
    downstream that reads a verdict; read as absent, it sends this walk to ask
    the provider whether a change it already has a verdict for ever landed.
    Carried as itself, the node stops on it and says what it could not read.

    `progress` is how far the attempt got, which is what a claim with no
    outcome is decided on: a change already told as made needs no provider to
    say so, and one nobody could account for stays that way.

    `action_id` is the claim's own id, which a walk acting again under it marks
    its writes with - the same action, so the same mark.

    `planned` is the plan the claim was written with, which a walk acting again
    under it acts on - the same action, so the same plan: the write compares
    the estate with what the claim recorded. `None` for a claim that planned
    nothing.

    `undo_descriptor`, `performed_at` and `put_back_because` are what the row
    says of a change it was told was made - what puts it back, and when it was
    made - and, where it got that far, why it is owed back. A resumed walk
    watches or puts back the change from them, and `None` where the row says
    nothing of one.
    """

    action_id: str
    outcome: Verdict | UnreadVerdict | None
    claimed_at: datetime
    progress: ActionProgress = ActionProgress.CLAIMED
    planned: Planned[UndoDescriptor] | None = None
    undo_descriptor: UndoDescriptor | None = None
    performed_at: datetime | None = None
    put_back_because: str | None = None


class ActionAlreadyTaken(Protocol):
    """What an earlier attempt left on this candidate, if it left anything.

    `None` where no claim was ever written - which the resuming branch does not
    expect to see, since it is reached only by losing a claim to somebody.
    """

    def __call__(
        self,
        incident_id: str,
        hypothesis_id: str
    ) -> ClaimedAction | None: ...


class TransitionIncident(Protocol):
    """Moves the incident and records the account of the move, as one write.

    `narrating` is not optional: a status the incident entered for a reason
    nobody wrote down is a row a human cannot read the incident from, and the
    two being one argument is what stops them being two writes that can
    disagree.

    Answers whether the incident moved. It does not when a person withdrew it
    while the node was running, and the walk learns that from here rather than
    from a second read that could land on either side of the withdrawal.
    """

    def __call__(
        self,
        incident_id: str,
        to_status: IncidentStatus,
        narrating: IncidentEvent
    ) -> bool: ...


class DiscardTheInterruptedAttempt(Protocol):
    """Takes back what an interrupted attempt at one step of the walk wrote,
    says `saying` in the same write where it wrote anything, and answers whether
    it had.

    The step is the walk's count of steps taken before it
    (`IncidentState.steps`), which an attempt run again from its checkpoint
    reads as the interrupted attempt read it.
    """

    def __call__(self, incident_id: str, step: int, saying: IncidentEvent, /) -> bool: ...


class ProposeFix(Protocol):
    """A draft pull request proposing a permanent fix, or `None` where there is
    none to offer.

    Positional-only. The hypothesis is what Code-Fix works from - the conclusion
    the walk reached, rather than the incident itself, which an agent could
    investigate a second time and reach a different answer about. Whole rather
    than its summary, because the evidence is where a location lives: this
    service's error boundary records the innermost frame, so one of the log
    lines the investigation quoted names the file and the line. An agent handed
    only the sentence searches for what it was already holding. The
    incident id goes with it because the proposal is named after it: two
    incidents patching the same file must not write over each other's branch.

    What comes back is an address, not a sentence. This is the one step in the
    walk that ends with somebody else's turn, so what it hands on has to be
    something a person can open - and beside it what Code-Fix said of the code,
    which the write-up reads.

    No pull request is an answer - looked for, not found - and the node reports
    it as one. That is the difference between an incident a human is told
    nothing could be done about and an incident nobody looked at.

    `done` is what Argus did about the incident, each action with its verdict
    and whether its change still stands - the later word on what the leads
    were weighed as.

    `claimed` and `claim` are the incident's fix claim, read and written: a
    fix is claimed before any of it is written, and a step run again pushes
    the claim rather than asking the model again.
    """

    def __call__(self,
                 hypothesis: Hypothesis | None,
                 incident_id: str, /,
                 *,
                 still_wanted: StillWanted = ...,
                 leads: Leads = ...,
                 done: Sequence[WhatArgusDid] = ...,
                 deployed: str | None = ...,
                 claimed: FixClaimed = ...,
                 claim: ClaimFix = ...) -> ProposedFix: ...


class WritePostmortem(Protocol):
    # Positional-only: the incident is all this is called with, and the real
    # one carries a recorder behind it that a stand-in has no use for.
    def __call__(self, incident_id: str, /) -> PostmortemDocument: ...


class RecordPostmortem(Protocol):
    def __call__(self, incident_id: str, document: PostmortemDocument, /) -> None: ...


class WriteSynopsis(Protocol):
    # Positional-only, as the postmortem's writer is: the incident is all it is
    # called with, and the real one reads the stored postmortem itself.
    def __call__(self, incident_id: str, /) -> ExecutiveSynopsisDocument: ...


class RecordSynopsis(Protocol):
    def __call__(self, incident_id: str, synopsis: ExecutiveSynopsisDocument, /) -> None: ...


class ActionsTaken(Protocol):
    """Every action stored against an incident, with what each one reached.

    Read back rather than carried in the graph's state: the state holds the
    attempt in progress and the verdict of the last one, where what is filed
    for a later incident is all of them - and the rows are already the record
    of exactly that.
    """

    def __call__(self, incident_id: str, /) -> list[TakenAction]: ...


class FixClaimedIn(Protocol):
    """The fix an earlier attempt at Code-Fix claimed for an incident, where
    one did. Takes the incident where the agent's own `FixClaimed` takes
    nothing, for `LeadsOf`'s reason."""

    # Positional-only: the incident is the whole question.
    def __call__(self, incident_id: str, /) -> ClaimedFix | None: ...


class ClaimFixFor(Protocol):
    """Claims the fix Code-Fix is about to write for an incident, and answers
    the claim that stands - this one, or one an earlier attempt wrote first."""

    def __call__(self, incident_id: str, fix: ClaimedFix, /, *,
                 at: datetime) -> ClaimedFix: ...


class WhatArgusDidIn(Protocol):
    """Every action an incident judged, in the order taken, with its verdict
    and whether its change still stands.

    Read back rather than carried in the graph's state, for `ActionsTaken`'s
    reason and one more: whether a change was put back is on the row, and
    nowhere in the state.
    """

    # Positional-only: the incident is the whole question.
    def __call__(self, incident_id: str, /) -> list[WhatArgusDid]: ...


class RecallSimilar(Protocol):
    """Past incidents that looked like this one, most alike first.

    Answers with an empty list where there is nothing to recall, where nothing
    is alike enough, and where the store could not be reached at all - the three
    are deliberately indistinguishable here, because the walk's answer to all
    three is the same and an incident that stalled over a cache of old incidents
    would be worse than one with no memory.
    """

    def __call__(self, described_as: str, service: str, /) -> list[RememberedIncident]: ...


class RememberIncident(Protocol):
    """Files what this incident tried, for the store a later one will search.

    Takes the finished record rather than the incident, because what a record
    says is `incident_memory`'s to decide and where it is filed is a
    deployment's. Filed whether or not this deployment searches memory: what is
    switched off is the store, never the filing.
    """

    def __call__(self, record: RememberedIncident, /) -> None: ...
