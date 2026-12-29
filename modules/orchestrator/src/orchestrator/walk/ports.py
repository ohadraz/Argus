"""What a node asks of the world, said as a type rather than as an import.

Every collaborator a node takes as a parameter has its shape here. The node then
names a `Protocol`, not a function: the real thing goes in where the graph is
assembled, and a test puts in whatever answers the same call.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from conversation_contract import Leads, ThreadMessage
from core.models import Alert, IncidentStatus
from core.replay import Replay
from core.still_wanted import StillWanted
from evidence_contract import ChangeEvent, FlagHistory, ServiceDependency
from fix_contract import ClaimedFix, ClaimFix, FixAnswer, FixClaimed
from incident_events import IncidentEvent
from incident_memory import RememberedIncident
from investigation_contract import EstablishedOnset, Findings, Hypothesis, Reading
from mitigation import Action, AttemptAnswer, AttemptFor
from mitigation.autonomy import Admitted
from mitigation_contract import (
    Attempt,
    Refusal,
    TakenAction,
    WhatArgusDid,
)
from postmortem_contract import ExecutiveSynopsisDocument, PostmortemDocument


class Investigate(Protocol):
    """One round of investigating an incident, answered with what it found.

    All but the alert and the incident are keyword-only, and none is defaulted:
    what a port defaults is what a caller can leave out with nothing saying so.
    `still_wanted` and `leads` are the walk's own questions, bound to the
    incident.

    `already_read`, `already_refuted`, `established_onset` and
    `earlier_candidates` are what earlier rounds left: nothing read, nothing
    refuted, `None` and none formed on a first.
    """

    def __call__(self,
                 alert: Alert,
                 incident_id: str,
                 *,
                 already_read: Sequence[Reading],
                 already_refuted: Sequence[Attempt],
                 still_wanted: StillWanted,
                 leads: Leads,
                 established_onset: EstablishedOnset | None,
                 earlier_candidates: int) -> Findings: ...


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



class MitigationAttempts(Protocol):
    """The Mitigator's attempt at the action the gate admitted, for one incident
    (`mitigation.Attempts`): planned, claimed, taken and watched, or an earlier
    worker's attempt picked up where its claim says it stopped - and what came
    of it, a verdict reached or the incident handed over.

    Handed the autonomy policy's answer rather than asking it: the walk is what
    admits. `still_wanted` is the walk's question already bound to the
    incident, and `replay` the incident's receipts, which every call the
    attempt makes keeps one in.
    """

    def attempt(self,
                attempt: AttemptFor,
                admission: Admitted[Action] | Refusal,
                /,
                *,
                still_wanted: StillWanted,
                replay: Replay) -> AttemptAnswer: ...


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


class DiscardTheInterruptedStep(Protocol):
    """Takes back what an interrupted step of the walk will write again, says
    `saying` in the same write where it wrote anything, kept or not, and answers
    whether it had.

    The step is the walk's count of steps taken before it
    (`IncidentState.steps`), which a step run again from its checkpoint reads
    as the interrupted step read it.
    """

    def __call__(self, incident_id: str, step: int, saying: IncidentEvent, /) -> bool: ...


class ProposeFix(Protocol):
    """A permanent fix asked for, and what asking came to: a fix proposed as a
    draft pull request, a verdict that there is none to offer, or why neither
    was reached.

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

    Every other answer names its own reason (`FixAnswer`), and the node says each
    apart. What is raised is a failure that came before anything was said of the
    code.

    The rest are keyword-only, and none is defaulted: what a port defaults is
    what a caller can leave out with nothing saying so. `still_wanted` and
    `leads` are the walk's own questions, bound to the incident.

    `service` is the one that alerted. The fix belongs in the repository that
    holds it, and which one that is the walk neither knows nor asks.

    `done` is what Argus did about the incident, each action with its verdict
    and whether its change still stands - the later word on what the leads
    were weighed as.

    `deployed` is the revision running when the alert fired, `None` where none
    is known.

    `claimed` and `claim` are the incident's fix claim, read and written: a
    fix is claimed before any of it is written, and a step run again pushes
    the claim rather than asking the model again.
    """

    def __call__(self,
                 hypothesis: Hypothesis | None,
                 incident_id: str, /,
                 *,
                 service: str,
                 still_wanted: StillWanted,
                 leads: Leads,
                 done: Sequence[WhatArgusDid],
                 deployed: str | None,
                 claimed: FixClaimed,
                 claim: ClaimFix) -> FixAnswer: ...


class WritePostmortem(Protocol):
    # Positional-only: the incident is all this is called with, whatever a writer
    # calls it.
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
    """The fix an interrupted Code-Fix step claimed for an incident, where
    one did. Takes the incident where the agent's own `FixClaimed` takes
    nothing, for `LeadsOf`'s reason."""

    # Positional-only: the incident is the whole question.
    def __call__(self, incident_id: str, /) -> ClaimedFix | None: ...


class ClaimFixFor(Protocol):
    """Claims the fix Code-Fix is about to write for an incident, and answers
    the claim that stands - this one, or one the interrupted step wrote first."""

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
